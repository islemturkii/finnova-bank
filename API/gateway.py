"""Card payment gateways for the wallet top-up.

There are two gateways with the same interface:

- StripeGateway: Stripe in test mode (Stripe Checkout and a webhook). It is
  used when the environment variable STRIPE_SECRET_KEY is set.
- MockGateway: our own small gateway that works the same way, so the app, the
  demo and the tests also work without a Stripe account or internet.

The interface that app.py uses:

    create_checkout(payment_id, wallet_id, amount_cents, currency, success_url, cancel_url)
        -> {"ref": <ID at the gateway>, "checkoutUrl": <page where the customer pays>}

    parse_webhook(body, headers)
        -> a gateway event (dict, see below), or None for events we do not need.
           Raises InvalidSignature if the call did not really come from the gateway.

A gateway event is the same for both gateways:

    {"eventId", "kind", "paymentId", "walletId", "amountCents", "currency",
     "cardLast4", "failureCode"}

    kind "succeeded":      the card was charged, so we credit the wallet
    kind "attempt_failed": one card was declined, the customer can try another card
    kind "failed":         the checkout ended without a payment (cancelled or expired)
"""

import hashlib
import hmac
import json
import os
import time
import uuid
from datetime import date

from flask import Blueprint, current_app, jsonify, request, send_from_directory

import database as db
import domain
from domain import BusinessRuleError, ValidationError

WEBHOOK_PATH = "/gateway/webhook"
HERE = os.path.dirname(os.path.abspath(__file__))


class InvalidSignature(Exception):
    """The webhook signature is missing, wrong or too old."""


class GatewayError(Exception):
    """The gateway could not be reached or refused the request."""


def from_env():
    """Stripe if a test key is configured, otherwise the mock gateway."""
    secret_key = os.environ.get("STRIPE_SECRET_KEY")
    if not secret_key:
        return MockGateway()
    if not secret_key.startswith("sk_test_"):
        raise RuntimeError("Only Stripe test mode keys (sk_test_...) may be used in this project")
    webhook_secret = os.environ.get("STRIPE_WEBHOOK_SECRET")
    if not webhook_secret:
        raise RuntimeError("STRIPE_WEBHOOK_SECRET is missing (run: stripe listen --forward-to "
                           "localhost:8000/gateway/webhook, it prints the whsec_... secret)")
    return StripeGateway(secret_key, webhook_secret)


# ---------------------------------------------------------------------------
# Stripe (test mode)
# ---------------------------------------------------------------------------

class StripeGateway:
    name = "stripe"

    def __init__(self, secret_key, webhook_secret):
        import stripe   # only needed when Stripe is used
        self.stripe = stripe
        self.secret_key = secret_key
        self.webhook_secret = webhook_secret

    def create_checkout(self, payment_id, wallet_id, amount_cents, currency, success_url, cancel_url):
        # our IDs go into the metadata, so the webhook can find the top-up again
        metadata = {"paymentId": payment_id, "walletId": wallet_id}
        try:
            session = self.stripe.checkout.Session.create(
                api_key=self.secret_key,
                mode="payment",
                payment_method_types=["card"],
                line_items=[{
                    "quantity": 1,
                    "price_data": {
                        "currency": currency.lower(),
                        "unit_amount": amount_cents,
                        "product_data": {"name": "FinNova wallet top-up"},
                    },
                }],
                client_reference_id=payment_id,
                metadata=metadata,
                payment_intent_data={"metadata": metadata},
                success_url=success_url,
                cancel_url=cancel_url,
                # Stripe allows 30 minutes to 24 hours, we stay a bit above the minimum
                expires_at=int(time.time()) + 35 * 60,
            )
        except self.stripe.StripeError as e:
            raise GatewayError(f"Stripe: {e.user_message or e}")
        return {"ref": session.id, "checkoutUrl": session.url}

    def parse_webhook(self, body, headers):
        try:
            self.stripe.Webhook.construct_event(body, headers.get("Stripe-Signature", ""), self.webhook_secret)
        except (ValueError, self.stripe.SignatureVerificationError):
            raise InvalidSignature()

        event = json.loads(body)
        obj = event["data"]["object"]
        metadata = obj.get("metadata") or {}
        if "paymentId" not in metadata:
            return None   # not one of our top-ups
        result = {
            "eventId": event["id"],
            "paymentId": metadata["paymentId"],
            "walletId": metadata.get("walletId"),
            "currency": obj["currency"].upper(),
            "cardLast4": None,
            "failureCode": None,
        }

        if event["type"] == "checkout.session.completed" and obj.get("payment_status") == "paid":
            return {**result, "kind": "succeeded", "amountCents": obj["amount_total"]}
        if event["type"] == "checkout.session.expired":
            return {**result, "kind": "failed", "amountCents": obj["amount_total"],
                    "failureCode": "checkout_expired"}
        if event["type"] == "payment_intent.payment_failed":
            error = obj.get("last_payment_error") or {}
            card = (error.get("payment_method") or {}).get("card") or {}
            return {**result, "kind": "attempt_failed", "amountCents": obj["amount"],
                    "cardLast4": card.get("last4"),
                    "failureCode": error.get("decline_code") or error.get("code") or "payment_failed"}
        return None


# ---------------------------------------------------------------------------
# Mock gateway (works like Stripe Checkout, but runs inside our app)
# ---------------------------------------------------------------------------
# 1. create_checkout() saves an intent and returns the link to our fake
#    checkout page (/mock-gateway/checkout/<id>).
# 2. The customer types a test card there. A declined card can be tried again
#    with another card, like on Stripe.
# 3. The mock gateway calls our webhook with a body signed with HMAC-SHA256.

MOCK_WEBHOOK_SECRET = os.environ.get("MOCK_GATEWAY_SECRET", "whsec_finnova_mock_secret")
MOCK_SIGNATURE_HEADER = "Mock-Gateway-Signature"
SIGNATURE_TOLERANCE_SECONDS = 300      # older signed calls are refused (replay protection)

# The same test cards as in the Stripe sandbox.
# None means the payment succeeds, otherwise it is the failure code.
TEST_CARDS = {
    "4242424242424242": None,
    "4000000000000002": "card_declined",
    "4000000000009995": "insufficient_funds",
}

MOCK_SCHEMA = """
CREATE TABLE IF NOT EXISTS mock_gateway_intents (
    intent_id       TEXT PRIMARY KEY,
    amount_cents    BIGINT NOT NULL CHECK (amount_cents > 0),
    currency        TEXT NOT NULL,
    metadata        TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('open', 'succeeded', 'canceled')),
    success_url     TEXT NOT NULL,
    cancel_url      TEXT NOT NULL,
    card_last4      TEXT,
    failure_code    TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
"""

mock_bp = Blueprint("mock_gateway", __name__, url_prefix="/mock-gateway")


def init_db():
    conn = db.get_connection()
    conn.executescript(MOCK_SCHEMA)
    conn.close()


# Header:  Mock-Gateway-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "<t>.<body>">
# This is the same scheme as the Stripe-Signature header. The time is part of
# the signed text, so an old call cannot be sent again later.

def _hmac(timestamp, body):
    message = f"{timestamp}.".encode() + body
    return hmac.new(MOCK_WEBHOOK_SECRET.encode(), message, hashlib.sha256).hexdigest()


def sign(body, timestamp=None):
    timestamp = int(time.time()) if timestamp is None else timestamp
    return f"t={timestamp},v1={_hmac(timestamp, body)}"


def verify_signature(body, header, now=None):
    """Return True if the header is a valid, recent signature of the body."""
    if not header:
        return False
    try:
        parts = dict(item.split("=", 1) for item in header.split(","))
        timestamp = int(parts["t"])
        received = parts["v1"]
    except (KeyError, ValueError):
        return False
    now = int(time.time()) if now is None else now
    if abs(now - timestamp) > SIGNATURE_TOLERANCE_SECONDS:
        return False
    # compare_digest takes the same time for every input, so the signature
    # cannot be guessed character by character
    return hmac.compare_digest(_hmac(timestamp, body), received)


class MockGateway:
    name = "mock"

    def create_checkout(self, payment_id, wallet_id, amount_cents, currency, success_url, cancel_url):
        intent_id = "mock_" + uuid.uuid4().hex[:16]
        ts = db.now()
        conn = db.get_connection()
        try:
            conn.execute(
                """INSERT INTO mock_gateway_intents (intent_id, amount_cents, currency, metadata, status,
                       success_url, cancel_url, created_at, updated_at)
                   VALUES (?,?,?,?,'open',?,?,?,?)""",
                (intent_id, amount_cents, currency,
                 json.dumps({"paymentId": payment_id, "walletId": wallet_id}),
                 success_url, cancel_url, ts, ts))
        finally:
            conn.close()
        # Stripe gives a full URL, so we do the same
        return {"ref": intent_id, "checkoutUrl": f"{request.host_url}mock-gateway/checkout/{intent_id}"}

    def parse_webhook(self, body, headers):
        if not verify_signature(body, headers.get(MOCK_SIGNATURE_HEADER)):
            raise InvalidSignature()
        event = json.loads(body)
        kind = {"payment.succeeded": "succeeded",
                "payment.attempt_failed": "attempt_failed",
                "payment.canceled": "failed"}.get(event["type"])
        if kind is None:
            return None
        data = event["data"]
        cents, currency = domain.parse_money(data["amount"], "data.amount")
        return {
            "eventId": event["id"],
            "kind": kind,
            "paymentId": data["metadata"]["paymentId"],
            "walletId": data["metadata"].get("walletId"),
            "amountCents": cents,
            "currency": currency,
            "cardLast4": data.get("cardLast4"),
            "failureCode": data.get("failureCode"),
        }


def _luhn_ok(number):
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def validate_card(data, today=None):
    """Check the card form and return the card number without spaces."""
    today = today or date.today()
    number = str(data.get("cardNumber", "")).replace(" ", "")
    expiry = str(data.get("expiry", ""))
    cvc = str(data.get("cvc", ""))

    if not number.isdigit() or not 13 <= len(number) <= 19 or not _luhn_ok(number):
        raise ValidationError("cardNumber: not a valid card number")
    try:
        month, year = expiry.split("/")
        month, year = int(month), 2000 + int(year)
        if not 1 <= month <= 12:
            raise ValueError
    except ValueError:
        raise ValidationError("expiry: must look like MM/YY, for example 12/29")
    if (year, month) < (today.year, today.month):
        raise ValidationError("expiry: the card is expired")
    if not cvc.isdigit() or len(cvc) not in (3, 4):
        raise ValidationError("cvc: must be 3 or 4 digits")
    if number not in TEST_CARDS:
        raise ValidationError("cardNumber: this is a test gateway, use one of the test cards "
                              "(4242 4242 4242 4242, 4000 0000 0000 0002, 4000 0000 0000 9995)")
    return number


def deliver_webhook(event_type, intent, card_last4=None, failure_code=None):
    """Send a signed event to our webhook and return the HTTP status code."""
    event = {
        "id": "evt_" + uuid.uuid4().hex[:16],
        "type": event_type,
        "created": db.now(),
        "data": {
            "intentId": intent["intent_id"],
            "amount": domain.money_to_json(intent["amount_cents"], intent["currency"]),
            "metadata": json.loads(intent["metadata"]),
            "cardLast4": card_last4,
            "failureCode": failure_code,
        },
    }
    body = json.dumps(event).encode()
    # Stripe sends this over the internet to the webhook URL we registered.
    # The mock gateway runs in the same Flask app, so it uses Flask's internal
    # client. It still goes through the real webhook route and signature check.
    client = current_app.test_client()
    response = client.post(WEBHOOK_PATH, data=body, content_type="application/json",
                           headers={MOCK_SIGNATURE_HEADER: sign(body)})
    return response.status_code


def _open_intent(conn, intent_id):
    intent = conn.execute("SELECT * FROM mock_gateway_intents WHERE intent_id = ?", (intent_id,)).fetchone()
    if intent is None:
        raise BusinessRuleError(404, "INTENT_NOT_FOUND", f"Checkout {intent_id} does not exist")
    if intent["status"] != "open":
        raise BusinessRuleError(409, "INTENT_ALREADY_PROCESSED", f"This checkout is already {intent['status']}")
    return intent


@mock_bp.get("/checkout/<intent_id>")
def checkout_page(intent_id):
    return send_from_directory(HERE, "mock_checkout.html")


@mock_bp.get("/intents/<intent_id>")
def get_intent(intent_id):
    """Used by the checkout page to show the amount."""
    conn = db.get_connection()
    intent = conn.execute("SELECT * FROM mock_gateway_intents WHERE intent_id = ?", (intent_id,)).fetchone()
    conn.close()
    if intent is None:
        raise BusinessRuleError(404, "INTENT_NOT_FOUND", f"Checkout {intent_id} does not exist")
    return jsonify({
        "intentId": intent["intent_id"],
        "amount": domain.money_to_json(intent["amount_cents"], intent["currency"]),
        "status": intent["status"],
        "cancelUrl": intent["cancel_url"],
    }), 200


@mock_bp.post("/checkout/<intent_id>/pay")
def pay_intent(intent_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("the body must be a JSON object")
    number = validate_card(data)
    failure_code = TEST_CARDS[number]

    conn = db.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        intent = _open_intent(conn, intent_id)
        # a declined card leaves the checkout open, so another card can be tried
        conn.execute(
            """UPDATE mock_gateway_intents SET status = ?, card_last4 = ?, failure_code = ?, updated_at = ?
               WHERE intent_id = ?""",
            ("open" if failure_code else "succeeded", number[-4:], failure_code, db.now(), intent_id))
        # commit before the webhook, so the webhook can write to the database
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    event_type = "payment.attempt_failed" if failure_code else "payment.succeeded"
    deliver_webhook(event_type, intent, number[-4:], failure_code)

    return jsonify({
        "intentId": intent_id,
        "status": "failed" if failure_code else "succeeded",
        "cardLast4": number[-4:],
        "failureCode": failure_code,
        # like Stripe: after a successful payment the customer goes back to our app
        "redirectUrl": None if failure_code else intent["success_url"],
    }), 200


@mock_bp.post("/checkout/<intent_id>/cancel")
def cancel_intent(intent_id):
    conn = db.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        intent = _open_intent(conn, intent_id)
        conn.execute("UPDATE mock_gateway_intents SET status = 'canceled', updated_at = ? WHERE intent_id = ?",
                     (db.now(), intent_id))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    deliver_webhook("payment.canceled", intent, failure_code="canceled")
    return jsonify({"intentId": intent_id, "status": "canceled", "redirectUrl": intent["cancel_url"]}), 200
