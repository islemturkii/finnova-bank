"""FinNova Bank REST API (Flask).

Run:   python app.py
Docs:  http://localhost:8000/docs

The routes are grouped by bounded context, the same as in our DDD context map:
Customer Onboarding, Accounts (with the transaction history), Payments and,
since the wallet project, Wallet (with the card top-up through the gateway).
The FinNova assistant (questions about the bank's policies) is a blueprint from
../Assistant.

The React wallet app is in Wallet/frontend. In development it runs on its own
dev server (npm run dev). After npm run build this server also serves it at /app/.
"""

import json
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from flask import Flask, jsonify, request, send_from_directory

import chain
import database as db
import domain
import gateway
import qr
from domain import BusinessRuleError, ValidationError

# development (default, the demo values below) or production (the cloud, see
# check_production_config and ../DEPLOYMENT.md)
ENVIRONMENT = os.environ.get("FINNOVA_ENV", "development")
API_TOKEN = os.environ.get("FINNOVA_TOKEN", "finnova-demo-token")
BASE = "/api/v1"
HERE = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIST = os.path.join(HERE, "..", "Wallet", "frontend", "dist")

# KYC is done by the KYC and Compliance context, which is not part of this task.
# For the demo we pretend the eKYC provider approved the customer straight away.
AUTO_APPROVE_KYC = True

app = Flask(__name__)
app.json.sort_keys = False   # keep the field order from the OpenAPI spec
app.register_blueprint(gateway.mock_bp)

# FinNova assistant: RAG over the bank's policy documents (see ../Assistant/README.md).
# Its endpoints are under /api/v1/assistant, so they need the same token. LangChain
# is only loaded on the first question, so the API also runs without it installed.
sys.path.insert(0, os.path.join(HERE, "..", "Assistant"))
from finnova_assistant.routes import assistant_bp  # noqa: E402
app.register_blueprint(assistant_bp, url_prefix=BASE)

# Stripe test mode if STRIPE_SECRET_KEY is set, otherwise the mock gateway
GATEWAY = gateway.from_env()

# The FinNova Bank smart contract on the local Ganache chain (see chain.py).
# None when the link is switched off (FINNOVA_CHAIN=off, and in production).
CHAIN = chain.from_env()
ETH_EUR_RATE = chain.rate_from_env()


def setup_database():
    db.init_db()
    gateway.init_db()


def check_production_config():
    """In production the demo secrets and the local SQLite file are not allowed."""
    if ENVIRONMENT != "production":
        return
    problems = []
    if not db.using_postgres():
        problems.append("DATABASE_URL is not set (production uses PostgreSQL)")
    if API_TOKEN == "finnova-demo-token":
        problems.append("FINNOVA_TOKEN is the demo token")
    if qr.QR_SECRET == "finnova-qr-demo-secret":
        problems.append("FINNOVA_QR_SECRET is the demo secret")
    if gateway.MOCK_WEBHOOK_SECRET == "whsec_finnova_mock_secret":
        problems.append("MOCK_GATEWAY_SECRET is the demo secret")
    if CHAIN is not None and chain.uses_demo_key():
        problems.append("FINNOVA_CHAIN_OPERATOR_KEY is the public Ganache test key")
    if problems:
        raise RuntimeError("Production configuration is not complete: " + "; ".join(problems))


def new_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


# ---------------------------------------------------------------------------
# Errors and security
# ---------------------------------------------------------------------------

def error(status, code, message):
    body = {"status": status, "error": code, "message": message, "timestamp": db.now()}
    return jsonify(body), status


@app.errorhandler(ValidationError)
def handle_validation(e):
    return error(400, "VALIDATION_ERROR", str(e))


@app.errorhandler(BusinessRuleError)
def handle_business_rule(e):
    return error(e.status, e.code, e.message)


@app.errorhandler(gateway.GatewayError)
def handle_gateway_error(e):
    return error(502, "GATEWAY_UNAVAILABLE", str(e))


@app.errorhandler(chain.ChainUnavailable)
def handle_chain_unavailable(e):
    return error(503, "CHAIN_UNAVAILABLE", str(e))


@app.errorhandler(chain.ChainError)
def handle_chain_error(e):
    # the operator's own transaction failed: our side; anything else: the customer's transaction
    status = 502 if e.code in ("OPERATOR_FUNDS_LOW", "OPERATOR_TX_FAILED") else 422
    return error(status, e.code, e.message)


@app.errorhandler(404)
def handle_404(e):
    return error(404, "NOT_FOUND", "This endpoint does not exist")


@app.errorhandler(405)
def handle_405(e):
    return error(405, "METHOD_NOT_ALLOWED", "This method is not allowed on this endpoint")


@app.errorhandler(500)
def handle_500(e):
    return error(500, "INTERNAL_ERROR", "Something went wrong on the server")


@app.before_request
def check_token():
    # the docs, the spec, the web app and the gateway pages are public, everything
    # under /api/v1 needs the token. The webhook is checked with its signature.
    if not request.path.startswith(BASE):
        return None
    if request.headers.get("Authorization") != f"Bearer {API_TOKEN}":
        response, status = error(401, "UNAUTHORIZED", "Missing or invalid bearer token")
        response.headers["WWW-Authenticate"] = "Bearer"
        return response, status
    return None


def read_json():
    if not request.is_json:
        raise BusinessRuleError(415, "UNSUPPORTED_MEDIA_TYPE", "Content-Type must be application/json")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("the body must be a JSON object")
    return data


# ---------------------------------------------------------------------------
# Turning database rows into API objects
# ---------------------------------------------------------------------------

def customer_json(row):
    return {
        "customerId": row["customer_id"],
        "status": row["status"],
        "personalDetails": {
            "firstName": row["first_name"],
            "lastName": row["last_name"],
            "dateOfBirth": row["date_of_birth"],
            "nationality": row["nationality"],
        },
        "contactInfo": {"email": row["email"], "phoneNumber": row["phone_number"]},
        "address": {
            "street": row["street"],
            "city": row["city"],
            "postalCode": row["postal_code"],
            "country": row["country"],
        },
        "identityDocument": {
            "documentType": row["document_type"],
            "documentNumber": domain.mask(row["document_number"]),
            "expiryDate": row["document_expiry"],
        },
        "registeredAt": row["registered_at"],
    }


def account_json(row):
    return {
        "accountId": row["account_id"],
        "customerId": row["customer_id"],
        "iban": row["iban"],
        "accountType": row["account_type"],
        "balance": domain.money_to_json(row["balance_cents"], row["currency"]),
        "dailyLimit": domain.money_to_json(row["daily_limit_cents"], row["currency"]),
        "openedAt": row["opened_at"],
    }


def payment_json(row):
    receipt = None
    if row["receipt_id"]:
        receipt = {
            "receiptId": row["receipt_id"],
            "settlementRef": row["settlement_ref"],
            "issuedAt": row["receipt_issued_at"],
        }
    return {
        "paymentId": row["payment_id"],
        "sourceAccountId": row["source_account_id"],
        "beneficiary": {"name": row["beneficiary_name"], "iban": row["beneficiary_iban"]},
        "amount": domain.money_to_json(row["amount_cents"], row["currency"]),
        "reference": row["reference"],
        "status": row["status"],
        "riskCheck": {
            "enoughBalance": bool(row["enough_balance"]),
            "withinLimit": bool(row["within_limit"]),
            "fraudScore": row["fraud_score"],
            "approved": row["rejection_reason"] is None,
        },
        "rejectionReason": row["rejection_reason"],
        "receipt": receipt,
        "createdAt": row["created_at"],
    }


def ledger_json(row):
    return {
        "entryId": row["entry_id"],
        "accountId": row["account_id"],
        "paymentId": row["payment_id"],
        "direction": row["direction"],
        "amount": domain.money_to_json(row["amount_cents"], row["currency"]),
        "reference": row["reference"],
        "bookedAt": row["booked_at"],
    }


# ---------------------------------------------------------------------------
# Customer Onboarding context
# ---------------------------------------------------------------------------

@app.post(f"{BASE}/customers")
def create_customer():
    data = read_json()
    fields = domain.validate_new_customer(data)

    customer_id = new_id("CUS")
    status = "VERIFIED" if AUTO_APPROVE_KYC else "REGISTERED"

    conn = db.get_connection()
    try:
        # Let the database resolve concurrent registrations atomically.
        inserted = conn.execute(
            """INSERT INTO customers (customer_id, status, first_name, last_name, date_of_birth,
                   nationality, email, phone_number, street, city, postal_code, country,
                   document_type, document_number, document_expiry, registered_at)
               VALUES (:customer_id, :status, :first_name, :last_name, :date_of_birth,
                   :nationality, :email, :phone_number, :street, :city, :postal_code, :country,
                   :document_type, :document_number, :document_expiry, :registered_at)
               ON CONFLICT(email) DO NOTHING""",
            {**fields, "customer_id": customer_id, "status": status, "registered_at": db.now()})
        if inserted.rowcount == 0:
            raise BusinessRuleError(
                409, "EMAIL_ALREADY_REGISTERED",
                "A customer with this e-mail already exists"
            )
        row = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
    finally:
        conn.close()

    return jsonify(customer_json(row)), 201


@app.get(f"{BASE}/customers/<customer_id>")
def get_customer(customer_id):
    # used by the wallet dashboard to show the owner's details
    conn = db.get_connection()
    row = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
    conn.close()
    if row is None:
        raise BusinessRuleError(404, "CUSTOMER_NOT_FOUND", f"Customer {customer_id} does not exist")
    return jsonify(customer_json(row)), 200


# ---------------------------------------------------------------------------
# Accounts context
# ---------------------------------------------------------------------------

@app.post(f"{BASE}/accounts")
def open_account():
    data = read_json()
    customer_id = data.get("customerId")
    account_type = data.get("accountType")
    currency = data.get("currency")

    if not isinstance(customer_id, str) or not customer_id:
        raise ValidationError("customerId: is required")
    if account_type not in domain.ACCOUNT_TYPES:
        raise ValidationError("accountType: must be CURRENT or SAVINGS")
    if currency not in domain.CURRENCIES:
        raise ValidationError("currency: must be EUR or HUF")

    conn = db.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        customer = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
        if customer is None:
            raise BusinessRuleError(404, "CUSTOMER_NOT_FOUND", f"Customer {customer_id} does not exist")
        if not domain.can_open_account(customer["status"]):
            raise BusinessRuleError(409, "CUSTOMER_NOT_VERIFIED",
                                    "The customer must be VERIFIED before an account can be opened")

        account_id = new_id("ACC")
        # pick an account number that is not used yet
        while True:
            iban = domain.make_iban(domain.new_account_number())
            if not conn.execute("SELECT 1 FROM accounts WHERE iban = ?", (iban,)).fetchone():
                break
        daily_limit = int(domain.DAILY_LIMITS[currency] * 100)

        conn.execute("INSERT INTO accounts VALUES (?,?,?,?,?,?,?,?)",
                     (account_id, customer_id, iban, account_type, currency, 0, daily_limit, db.now()))
        # first account: the customer becomes ACTIVE
        conn.execute("UPDATE customers SET status = 'ACTIVE' WHERE customer_id = ?", (customer_id,))
        conn.execute("COMMIT")
        row = conn.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    response = jsonify(account_json(row))
    response.headers["Location"] = f"{BASE}/accounts/{account_id}"
    return response, 201


@app.get(f"{BASE}/accounts/<account_id>")
def get_account(account_id):
    conn = db.get_connection()
    row = conn.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
    conn.close()
    if row is None:
        raise BusinessRuleError(404, "ACCOUNT_NOT_FOUND", f"Account {account_id} does not exist")
    return jsonify(account_json(row)), 200


@app.get(f"{BASE}/transactions")
def list_transactions():
    account_id = request.args.get("accountId")
    direction = request.args.get("direction")
    if not account_id:
        raise ValidationError("accountId: query parameter is required")
    if direction not in (None, "DEBIT", "CREDIT"):
        raise ValidationError("direction: must be DEBIT or CREDIT")
    try:
        page = int(request.args.get("page", 1))
        size = int(request.args.get("size", 20))
    except ValueError:
        raise ValidationError("page and size: must be whole numbers")
    if page < 1 or not 1 <= size <= 100:
        raise ValidationError("page must be 1 or more, size must be between 1 and 100")

    where = "account_id = ?"
    params = [account_id]
    if direction:
        where += " AND direction = ?"
        params.append(direction)

    conn = db.get_connection()
    try:
        if not conn.execute("SELECT 1 FROM accounts WHERE account_id = ?", (account_id,)).fetchone():
            raise BusinessRuleError(404, "ACCOUNT_NOT_FOUND", f"Account {account_id} does not exist")
        total = conn.execute(f"SELECT COUNT(*) FROM ledger_entries WHERE {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM ledger_entries WHERE {where} ORDER BY booked_at DESC, rowid DESC LIMIT ? OFFSET ?",
            params + [size, (page - 1) * size]).fetchall()
    finally:
        conn.close()

    return jsonify({
        "accountId": account_id,
        "page": page,
        "size": size,
        "totalItems": total,
        "items": [ledger_json(r) for r in rows],
    }), 200


# ---------------------------------------------------------------------------
# Payments context
# ---------------------------------------------------------------------------

def validate_payment(data):
    source_id = data.get("sourceAccountId")
    beneficiary = data.get("beneficiary")
    reference = data.get("reference")

    if not isinstance(source_id, str) or not source_id:
        raise ValidationError("sourceAccountId: is required")
    if not isinstance(beneficiary, dict):
        raise ValidationError("beneficiary: is required")
    name = beneficiary.get("name")
    iban = beneficiary.get("iban")
    if not isinstance(name, str) or not name.strip() or len(name) > 70:
        raise ValidationError("beneficiary.name: is required (max 70 characters)")
    if not isinstance(iban, str) or not domain.is_valid_iban(iban):
        raise ValidationError("beneficiary.iban: invalid IBAN checksum")
    cents, currency = domain.parse_money(data.get("amount"), "amount")
    if not isinstance(reference, str) or not reference.strip() or len(reference) > 140:
        raise ValidationError("reference: is required (max 140 characters)")

    return {
        "source_id": source_id,
        "name": name.strip(),
        "iban": domain.normalise_iban(iban),
        "cents": cents,
        "currency": currency,
        "reference": reference.strip(),
    }


@app.post(f"{BASE}/payments")
def create_payment():
    key = request.headers.get("Idempotency-Key", "")
    if not 8 <= len(key) <= 64:
        raise ValidationError("Idempotency-Key: header is required (8 to 64 characters)")
    data = read_json()
    p = validate_payment(data)
    body_text = json.dumps(data, sort_keys=True)

    conn = db.get_connection()
    try:
        # BEGIN IMMEDIATE locks the database for writing, so two payments
        # cannot spend the same money at the same time
        conn.execute("BEGIN IMMEDIATE")

        # 0. idempotency: was this payment already sent?
        old = conn.execute("SELECT * FROM payments WHERE idempotency_key = ?", (key,)).fetchone()
        if old is not None:
            conn.execute("ROLLBACK")
            if old["request_body"] != body_text:
                raise BusinessRuleError(409, "IDEMPOTENCY_KEY_REUSED",
                                        "This Idempotency-Key was already used with a different request body")
            return jsonify(payment_json(old)), 200

        # 1. validate the details (BPMN gateway "Details valid?")
        source = conn.execute("SELECT * FROM accounts WHERE account_id = ?", (p["source_id"],)).fetchone()
        if source is None:
            raise BusinessRuleError(404, "ACCOUNT_NOT_FOUND", f"Account {p['source_id']} does not exist")
        if p["currency"] != source["currency"]:
            raise BusinessRuleError(422, "CURRENCY_MISMATCH",
                                    "The payment currency must be the same as the source account "
                                    f"currency ({source['currency']})")
        if p["iban"] == source["iban"]:
            raise BusinessRuleError(422, "SAME_ACCOUNT", "The beneficiary cannot be the source account")
        target = conn.execute("SELECT * FROM accounts WHERE iban = ?", (p["iban"],)).fetchone()
        if target is not None and target["currency"] != source["currency"]:
            raise BusinessRuleError(422, "CURRENCY_MISMATCH",
                                    "The beneficiary account uses a different currency")

        # 2. risk check: balance, daily limit and fraud rule
        now_dt = datetime.now(timezone.utc)
        today = now_dt.strftime("%Y-%m-%d")
        spent_today = conn.execute(
            """SELECT COALESCE(SUM(amount_cents), 0) FROM ledger_entries
               WHERE account_id = ? AND direction = 'DEBIT' AND booked_at LIKE ?""",
            (source["account_id"], today + "%")).fetchone()[0]
        window_start = (now_dt - timedelta(minutes=domain.FRAUD_WINDOW_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
        recent = conn.execute(
            "SELECT COUNT(*) FROM payments WHERE source_account_id = ? AND created_at >= ?",
            (source["account_id"], window_start)).fetchone()[0]

        check, reason = domain.risk_check(p["cents"], source["balance_cents"], spent_today,
                                          source["daily_limit_cents"], recent)

        # the payment is saved as SUBMITTED together with the risk check result
        payment_id = new_id("PAY")
        ts = db.now()
        conn.execute(
            """INSERT INTO payments (payment_id, idempotency_key, request_body, source_account_id,
                   beneficiary_name, beneficiary_iban, amount_cents, currency, reference, status,
                   enough_balance, within_limit, fraud_score, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,'SUBMITTED',?,?,?,?)""",
            (payment_id, key, body_text, source["account_id"], p["name"], p["iban"],
             p["cents"], p["currency"], p["reference"],
             int(check["enoughBalance"]), int(check["withinLimit"]), check["fraudScore"], ts))

        if reason is not None:
            # 3a. SUBMITTED -> REJECTED: no money moves
            conn.execute("UPDATE payments SET status = 'REJECTED', rejection_reason = ? WHERE payment_id = ?",
                         (reason, payment_id))
        else:
            # 3b. SUBMITTED -> APPROVED: debit the source account
            conn.execute("UPDATE payments SET status = 'APPROVED' WHERE payment_id = ?", (payment_id,))
            conn.execute("UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ?",
                         (p["cents"], source["account_id"]))
            conn.execute("INSERT INTO ledger_entries VALUES (?,?,?,?,?,?,?,?)",
                         (new_id("TRX"), source["account_id"], payment_id, "DEBIT",
                          p["cents"], p["currency"], p["reference"], ts))
            if target is not None:
                # internal transfer: credit the FinNova account
                conn.execute("UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?",
                             (p["cents"], target["account_id"]))
                conn.execute("INSERT INTO ledger_entries VALUES (?,?,?,?,?,?,?,?)",
                             (new_id("TRX"), target["account_id"], payment_id, "CREDIT",
                              p["cents"], p["currency"], p["reference"], ts))
                settlement_ref = new_id("INTERNAL")
            else:
                # other bank: in real life an ISO 20022 message goes to the
                # National Payment Network. Here we simulate that it settled.
                settlement_ref = new_id("NPN")

            # APPROVED -> SETTLED: issue the receipt
            conn.execute(
                """UPDATE payments SET status = 'SETTLED', receipt_id = ?, settlement_ref = ?,
                       receipt_issued_at = ? WHERE payment_id = ?""",
                (new_id("RCP"), settlement_ref, ts, payment_id))

        conn.execute("COMMIT")
        row = conn.execute("SELECT * FROM payments WHERE payment_id = ?", (payment_id,)).fetchone()
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    return jsonify(payment_json(row)), 201


# ---------------------------------------------------------------------------
# Wallet context
# ---------------------------------------------------------------------------

WALLET_QUERY = """SELECT w.*, c.first_name, c.last_name FROM wallets w
                  JOIN customers c ON c.customer_id = w.customer_id WHERE w.wallet_id = ?"""


def wallet_json(row):
    return {
        "walletId": row["wallet_id"],
        "customerId": row["customer_id"],
        "ownerName": f"{row['first_name']} {row['last_name']}",
        "balance": domain.money_to_json(row["balance_cents"], row["currency"]),
        "dailyLimit": domain.money_to_json(row["daily_limit_cents"], row["currency"]),
        "status": row["status"],
        "createdAt": row["created_at"],
    }


def topup_json(row):
    return {
        "topupId": row["payment_id"],
        "walletId": row["wallet_id"],
        "amount": domain.money_to_json(row["amount_cents"], row["currency"]),
        "status": row["status"],
        "gateway": row["gateway"],
        # the checkout link is only useful while the top-up is not paid yet
        "checkoutUrl": row["checkout_url"] if row["status"] == "CREATED" else None,
        "cardLast4": row["card_last4"],
        "failureReason": row["failure_reason"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def load_wallet(conn, wallet_id):
    row = conn.execute(WALLET_QUERY, (wallet_id,)).fetchone()
    if row is None:
        raise BusinessRuleError(404, "WALLET_NOT_FOUND", f"Wallet {wallet_id} does not exist")
    return row


@app.post(f"{BASE}/wallets")
def create_wallet():
    data = read_json()
    customer_id = data.get("customerId")
    currency = data.get("currency")
    if not isinstance(customer_id, str) or not customer_id:
        raise ValidationError("customerId: is required")
    if currency not in domain.CURRENCIES:
        raise ValidationError("currency: must be EUR or HUF")

    conn = db.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        customer = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
        if customer is None:
            raise BusinessRuleError(404, "CUSTOMER_NOT_FOUND", f"Customer {customer_id} does not exist")
        if not domain.can_open_wallet(customer["status"]):
            raise BusinessRuleError(409, "CUSTOMER_NOT_VERIFIED",
                                    "The customer must be VERIFIED before a wallet can be opened")
        if conn.execute("SELECT 1 FROM wallets WHERE customer_id = ? AND currency = ?",
                        (customer_id, currency)).fetchone():
            raise BusinessRuleError(409, "WALLET_ALREADY_EXISTS", f"The customer already has a {currency} wallet")

        wallet_id = new_id("WAL")
        daily_limit = domain.to_cents(domain.WALLET_DAILY_LIMITS[currency])
        conn.execute("INSERT INTO wallets VALUES (?,?,?,?,?,?,?)",
                     (wallet_id, customer_id, currency, 0, daily_limit, "ACTIVE", db.now()))
        # first product: the customer becomes ACTIVE, the same as with an account
        conn.execute("UPDATE customers SET status = 'ACTIVE' WHERE customer_id = ?", (customer_id,))
        conn.execute("COMMIT")
        row = load_wallet(conn, wallet_id)
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    response = jsonify(wallet_json(row))
    response.headers["Location"] = f"{BASE}/wallets/{wallet_id}"
    return response, 201


@app.get(f"{BASE}/wallets/<wallet_id>")
def get_wallet(wallet_id):
    conn = db.get_connection()
    try:
        row = load_wallet(conn, wallet_id)
    finally:
        conn.close()
    return jsonify(wallet_json(row)), 200


@app.post(f"{BASE}/wallets/<wallet_id>/topups")
def start_topup(wallet_id):
    data = read_json()
    cents, currency = domain.parse_money(data.get("amount"), "amount")

    conn = db.get_connection()
    try:
        wallet = load_wallet(conn, wallet_id)
        domain.check_topup(cents, currency, wallet)

        # Ask the gateway for a checkout page. The wallet is NOT credited here,
        # only when the gateway webhook says the card payment succeeded.
        topup_id = new_id("TOP")
        # after the checkout the customer comes back to the dashboard of the web app
        return_url = f"{request.host_url}app/dashboard?wallet={wallet_id}&topup={topup_id}"
        checkout = GATEWAY.create_checkout(topup_id, wallet_id, cents, currency, return_url, return_url)

        ts = db.now()
        conn.execute(
            """INSERT INTO gateway_payments (payment_id, wallet_id, gateway, gateway_ref, amount_cents,
                   currency, status, checkout_url, created_at, updated_at)
               VALUES (?,?,?,?,?,?,'CREATED',?,?,?)""",
            (topup_id, wallet_id, GATEWAY.name, checkout["ref"], cents, currency,
             checkout["checkoutUrl"], ts, ts))
        row = conn.execute("SELECT * FROM gateway_payments WHERE payment_id = ?", (topup_id,)).fetchone()
    finally:
        conn.close()

    response = jsonify(topup_json(row))
    response.headers["Location"] = f"{BASE}/wallets/{wallet_id}/topups/{topup_id}"
    return response, 201


@app.get(f"{BASE}/wallets/<wallet_id>/topups/<topup_id>")
def get_topup(wallet_id, topup_id):
    conn = db.get_connection()
    row = conn.execute("SELECT * FROM gateway_payments WHERE payment_id = ? AND wallet_id = ?",
                       (topup_id, wallet_id)).fetchone()
    conn.close()
    if row is None:
        raise BusinessRuleError(404, "TOPUP_NOT_FOUND", f"Top-up {topup_id} does not exist for this wallet")
    return jsonify(topup_json(row)), 200


@app.post(gateway.WEBHOOK_PATH)
def gateway_webhook():
    # 1. check the signature on the raw body, before we trust anything in it
    try:
        event = GATEWAY.parse_webhook(request.get_data(), request.headers)
    except gateway.InvalidSignature:
        raise BusinessRuleError(400, "INVALID_SIGNATURE", "The webhook signature is missing or wrong")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValidationError("the body is not a valid gateway event")
    if event is None:
        # event types we do not need are acknowledged, so the gateway does not send them again
        return jsonify({"received": True}), 200

    conn = db.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        # 2. a gateway can send the same event more than once: only book it once
        if conn.execute("SELECT 1 FROM gateway_events WHERE event_id = ?", (event["eventId"],)).fetchone():
            conn.execute("ROLLBACK")
            return jsonify({"received": True, "duplicate": True}), 200

        payment = conn.execute("SELECT * FROM gateway_payments WHERE payment_id = ?",
                               (event["paymentId"],)).fetchone()
        if payment is None:
            raise BusinessRuleError(404, "TOPUP_NOT_FOUND", f"Top-up {event['paymentId']} does not exist")
        if (event["amountCents"], event["currency"], event["walletId"]) != \
                (payment["amount_cents"], payment["currency"], payment["wallet_id"]):
            raise BusinessRuleError(422, "EVENT_MISMATCH",
                                    "The amount or wallet in the event does not match the top-up")

        ts = db.now()
        conn.execute("INSERT INTO gateway_events VALUES (?,?,?)", (event["eventId"], payment["payment_id"], ts))
        card = event["cardLast4"] or payment["card_last4"]

        if payment["status"] != "CREATED":
            pass   # the top-up is already finished, a late event changes nothing
        elif event["kind"] == "succeeded":
            # 3a. the card was charged: credit the wallet, all in one DB transaction
            conn.execute("""UPDATE gateway_payments SET status = 'SUCCEEDED', card_last4 = ?, updated_at = ?
                            WHERE payment_id = ?""", (card, ts, payment["payment_id"]))
            conn.execute("UPDATE wallets SET balance_cents = balance_cents + ? WHERE wallet_id = ?",
                         (payment["amount_cents"], payment["wallet_id"]))
            add_topup_line(conn, payment, card, "COMPLETED", ts)
        elif event["kind"] == "attempt_failed":
            # 3b. one card was declined: keep the top-up open, show the failed try in the history
            conn.execute("""UPDATE gateway_payments SET card_last4 = ?, failure_reason = ?, updated_at = ?
                            WHERE payment_id = ?""", (card, event["failureCode"], ts, payment["payment_id"]))
            add_topup_line(conn, payment, card, "FAILED", ts)
        else:
            # 3c. cancelled or expired: the top-up is over, no money moved
            conn.execute("""UPDATE gateway_payments SET status = 'FAILED', failure_reason = ?, updated_at = ?
                            WHERE payment_id = ?""", (event["failureCode"], ts, payment["payment_id"]))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    return jsonify({"received": True}), 200


def add_topup_line(conn, payment, card_last4, status, ts):
    counterparty = f"Card **** {card_last4}" if card_last4 else "Card"
    conn.execute("INSERT INTO wallet_transactions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (new_id("WTX"), payment["wallet_id"], "TOPUP", "CREDIT", payment["amount_cents"],
                  payment["currency"], counterparty, "Wallet top-up", status, payment["payment_id"], ts))


# ---------------------------------------------------------------------------
# Wallet context: payment history
# ---------------------------------------------------------------------------

def wallet_tx_json(row):
    return {
        "txId": row["tx_id"],
        "type": row["type"],
        "direction": row["direction"],
        "amount": domain.money_to_json(row["amount_cents"], row["currency"]),
        "counterparty": row["counterparty"],
        "reference": row["reference"],
        "status": row["status"],
        # the top-up, transfer or QR payment this line belongs to
        "relatedId": row["related_id"],
        "createdAt": row["created_at"],
    }


@app.get(f"{BASE}/wallets/<wallet_id>/transactions")
def wallet_history(wallet_id):
    f = domain.parse_history_filters(request.args)

    where = ["wallet_id = ?"]
    params = [wallet_id]
    if f["types"]:
        where.append(f"type IN ({','.join('?' * len(f['types']))})")
        params += f["types"]
    if f["status"]:
        where.append("status = ?")
        params.append(f["status"])
    # the timestamps are text like 2026-10-28T09:03:12Z, so they sort and compare as dates
    if f["from"]:
        where.append("created_at >= ?")
        params.append(f["from"].isoformat())
    if f["to"]:
        where.append("created_at < ?")   # "to" is included: everything before the next day
        params.append((f["to"] + timedelta(days=1)).isoformat())
    where = " AND ".join(where)

    conn = db.get_connection()
    try:
        load_wallet(conn, wallet_id)
        total = conn.execute(f"SELECT COUNT(*) FROM wallet_transactions WHERE {where}", params).fetchone()[0]
        rows = conn.execute(
            f"""SELECT * FROM wallet_transactions WHERE {where}
                ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?""",
            params + [f["size"], (f["page"] - 1) * f["size"]]).fetchall()
    finally:
        conn.close()

    return jsonify({
        "walletId": wallet_id,
        "page": f["page"],
        "size": f["size"],
        "totalItems": total,
        "totalPages": (total + f["size"] - 1) // f["size"],
        "items": [wallet_tx_json(r) for r in rows],
    }), 200


# ---------------------------------------------------------------------------
# Wallet context: moving money between wallets (used by P2P and QR payments)
# ---------------------------------------------------------------------------

def owner_name(wallet):
    return f"{wallet['first_name']} {wallet['last_name']}"


def find_receiver(conn, to, currency):
    """Find the receiver's wallet by wallet ID, phone or e-mail."""
    kind, value = domain.parse_receiver(to)
    if kind == "walletId":
        row = conn.execute(WALLET_QUERY, (value,)).fetchone()
        if row is None:
            raise BusinessRuleError(404, "RECEIVER_NOT_FOUND", f"There is no wallet {value}")
        return row

    column = "c.email" if kind == "email" else "c.phone_number"
    customers = conn.execute(f"SELECT customer_id FROM customers c WHERE {column} = ?", (value,)).fetchall()
    if not customers:
        raise BusinessRuleError(404, "RECEIVER_NOT_FOUND", f"No FinNova customer has the {kind} {value}")
    rows = conn.execute(
        f"""SELECT w.*, c.first_name, c.last_name FROM wallets w
            JOIN customers c ON c.customer_id = w.customer_id
            WHERE {column} = ? AND w.currency = ?""", (value, currency)).fetchall()
    if not rows:
        raise BusinessRuleError(404, "RECEIVER_NOT_FOUND", f"The customer with the {kind} {value} has no {currency} wallet")
    if len(rows) > 1:
        # e-mails are unique, but two customers can have the same phone number
        raise BusinessRuleError(409, "RECEIVER_AMBIGUOUS",
                                "More than one customer has this phone number, use the e-mail or the wallet ID")
    return rows[0]


def wallet_risk_check(conn, wallet, cents):
    """The Week 5 risk check, with the numbers taken from the wallet history:
    money sent today (daily limit) and payments in the last 10 minutes (fraud rule)."""
    now_dt = datetime.now(timezone.utc)
    today = now_dt.strftime("%Y-%m-%d")
    spent_today = conn.execute(
        """SELECT COALESCE(SUM(amount_cents), 0) FROM wallet_transactions
           WHERE wallet_id = ? AND direction = 'DEBIT' AND status = 'COMPLETED' AND created_at LIKE ?""",
        (wallet["wallet_id"], today + "%")).fetchone()[0]
    # rejected tries count for the fraud rule too, the same as in Week 5
    window_start = (now_dt - timedelta(minutes=domain.FRAUD_WINDOW_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    recent = conn.execute(
        """SELECT COUNT(*) FROM wallet_transactions
           WHERE wallet_id = ? AND direction = 'DEBIT' AND created_at >= ?""",
        (wallet["wallet_id"], window_start)).fetchone()[0]
    return domain.risk_check(cents, wallet["balance_cents"], spent_today, wallet["daily_limit_cents"], recent)


def book_wallet_payment(conn, sender, receiver, cents, note, types, related_id, reason, ts):
    """Write the ledger lines of a P2P or QR payment. Must run inside the caller's
    DB transaction, so the debit and the credit are saved together or not at all.
    types is (out_type, in_type), for example ("P2P_OUT", "P2P_IN")."""
    out_type, in_type = types
    line = "INSERT INTO wallet_transactions VALUES (?,?,?,?,?,?,?,?,?,?,?)"
    if reason is not None:
        # rejected: no money moves, the sender sees the try in the history
        conn.execute(line, (new_id("WTX"), sender["wallet_id"], out_type, "DEBIT", cents, sender["currency"],
                            owner_name(receiver), note, "REJECTED", related_id, ts))
        return
    conn.execute("UPDATE wallets SET balance_cents = balance_cents - ? WHERE wallet_id = ?",
                 (cents, sender["wallet_id"]))
    conn.execute("UPDATE wallets SET balance_cents = balance_cents + ? WHERE wallet_id = ?",
                 (cents, receiver["wallet_id"]))
    conn.execute(line, (new_id("WTX"), sender["wallet_id"], out_type, "DEBIT", cents, sender["currency"],
                        owner_name(receiver), note, "COMPLETED", related_id, ts))
    conn.execute(line, (new_id("WTX"), receiver["wallet_id"], in_type, "CREDIT", cents, sender["currency"],
                        owner_name(sender), note, "COMPLETED", related_id, ts))


def read_idempotency_key():
    key = request.headers.get("Idempotency-Key", "")
    if not 8 <= len(key) <= 64:
        raise ValidationError("Idempotency-Key: header is required (8 to 64 characters)")
    return key


# ---------------------------------------------------------------------------
# Wallet context: P2P transfers
# ---------------------------------------------------------------------------

TRANSFER_QUERY = """SELECT t.*, cf.first_name || ' ' || cf.last_name AS from_name,
                           ct.first_name || ' ' || ct.last_name AS to_name
                    FROM transfers t
                    JOIN wallets wf ON wf.wallet_id = t.from_wallet JOIN customers cf ON cf.customer_id = wf.customer_id
                    JOIN wallets wt ON wt.wallet_id = t.to_wallet JOIN customers ct ON ct.customer_id = wt.customer_id
                    WHERE t.transfer_id = ?"""


def transfer_json(row):
    return {
        "transferId": row["transfer_id"],
        "from": {"walletId": row["from_wallet"], "name": row["from_name"]},
        "to": {"walletId": row["to_wallet"], "name": row["to_name"]},
        "amount": domain.money_to_json(row["amount_cents"], row["currency"]),
        "note": row["note"],
        "status": row["status"],
        "riskCheck": {
            "enoughBalance": bool(row["enough_balance"]),
            "withinLimit": bool(row["within_limit"]),
            "fraudScore": row["fraud_score"],
            "approved": row["rejection_reason"] is None,
        },
        "rejectionReason": row["rejection_reason"],
        "createdAt": row["created_at"],
    }


@app.get(f"{BASE}/wallets/lookup")
def lookup_receiver():
    # for the confirm screen: "Send 10.00 EUR to Maya Kovacs?"
    currency = request.args.get("currency", "EUR")
    if currency not in domain.CURRENCIES:
        raise ValidationError("currency: must be EUR or HUF")
    conn = db.get_connection()
    try:
        row = find_receiver(conn, request.args.get("to"), currency)
    finally:
        conn.close()
    return jsonify({"walletId": row["wallet_id"], "ownerName": owner_name(row),
                    "currency": row["currency"], "status": row["status"]}), 200


@app.post(f"{BASE}/transfers")
def create_transfer():
    key = read_idempotency_key()
    data = read_json()
    from_id = data.get("fromWalletId")
    if not isinstance(from_id, str) or not from_id:
        raise ValidationError("fromWalletId: is required")
    cents, currency = domain.parse_money(data.get("amount"), "amount")
    note = domain.parse_note(data.get("note"))
    domain.parse_receiver(data.get("to"))   # check the format before we touch the database
    body_text = json.dumps(data, sort_keys=True)

    conn = db.get_connection()
    try:
        # BEGIN IMMEDIATE locks the database for writing, so two transfers
        # cannot spend the same money at the same time
        conn.execute("BEGIN IMMEDIATE")

        # 0. idempotency: was this transfer already sent?
        old = conn.execute("SELECT transfer_id, request_body FROM transfers WHERE idempotency_key = ?",
                           (key,)).fetchone()
        if old is not None:
            conn.execute("ROLLBACK")
            if old["request_body"] != body_text:
                raise BusinessRuleError(409, "IDEMPOTENCY_KEY_REUSED",
                                        "This Idempotency-Key was already used with a different request body")
            return jsonify(transfer_json(conn.execute(TRANSFER_QUERY, (old["transfer_id"],)).fetchone())), 200

        # 1. find both wallets and check the rules
        sender = load_wallet(conn, from_id)
        receiver = find_receiver(conn, data["to"], sender["currency"])
        domain.check_wallet_payment(sender, receiver, currency)

        # 2. risk check: balance, daily limit and fraud rule (same as Week 5)
        check, reason = wallet_risk_check(conn, sender, cents)

        # 3. save the transfer and move the money, in the same DB transaction
        transfer_id = new_id("TRF")
        ts = db.now()
        conn.execute(
            "INSERT INTO transfers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (transfer_id, key, body_text, sender["wallet_id"], receiver["wallet_id"], cents, currency, note,
             "REJECTED" if reason else "COMPLETED", int(check["enoughBalance"]), int(check["withinLimit"]),
             check["fraudScore"], reason, ts))
        book_wallet_payment(conn, sender, receiver, cents, note, ("P2P_OUT", "P2P_IN"), transfer_id, reason, ts)
        conn.execute("COMMIT")
        row = conn.execute(TRANSFER_QUERY, (transfer_id,)).fetchone()
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    response = jsonify(transfer_json(row))
    response.headers["Location"] = f"{BASE}/transfers/{transfer_id}"
    return response, 201


@app.get(f"{BASE}/transfers/<transfer_id>")
def get_transfer(transfer_id):
    conn = db.get_connection()
    row = conn.execute(TRANSFER_QUERY, (transfer_id,)).fetchone()
    conn.close()
    if row is None:
        raise BusinessRuleError(404, "TRANSFER_NOT_FOUND", f"Transfer {transfer_id} does not exist")
    return jsonify(transfer_json(row)), 200


# ---------------------------------------------------------------------------
# Wallet context: QR payments
# ---------------------------------------------------------------------------

QR_QUERY = """SELECT q.*, cr.first_name || ' ' || cr.last_name AS receiver_name,
                     cp.first_name || ' ' || cp.last_name AS payer_name
              FROM qr_requests q
              JOIN wallets wr ON wr.wallet_id = q.receiver_wallet JOIN customers cr ON cr.customer_id = wr.customer_id
              LEFT JOIN wallets wp ON wp.wallet_id = q.paid_by LEFT JOIN customers cp ON cp.customer_id = wp.customer_id
              WHERE q.qr_id = ?"""

QR_PAYMENT_QUERY = """SELECT p.*, q.receiver_wallet, q.note,
                             cp.first_name || ' ' || cp.last_name AS payer_name,
                             cr.first_name || ' ' || cr.last_name AS receiver_name
                      FROM qr_payments p JOIN qr_requests q ON q.qr_id = p.qr_id
                      JOIN wallets wp ON wp.wallet_id = p.payer_wallet JOIN customers cp ON cp.customer_id = wp.customer_id
                      JOIN wallets wr ON wr.wallet_id = q.receiver_wallet JOIN customers cr ON cr.customer_id = wr.customer_id
                      WHERE p.payment_id = ?"""


def qr_status(row):
    return domain.qr_status(row["status"], row["expires_unix"], qr.unix_now())


def qr_json(row):
    status = qr_status(row)
    pending = status == "PENDING"
    return {
        "qrId": row["qr_id"],
        "receiver": {"walletId": row["receiver_wallet"], "name": row["receiver_name"]},
        "amount": domain.money_to_json(row["amount_cents"], row["currency"]),
        "note": row["note"],
        "status": status,
        # the code is only shown while it can still be paid
        "qrContent": row["payload"] if pending else None,
        "qrImage": qr.png_data_url(row["payload"]) if pending else None,
        "expiresAt": row["expires_at"],
        # counted by the server, so a wrong clock on the laptop does not matter
        "secondsLeft": max(0, row["expires_unix"] - qr.unix_now()) if pending else 0,
        "paidBy": {"walletId": row["paid_by"], "name": row["payer_name"]} if row["paid_by"] else None,
        "paidAt": row["paid_at"],
        "createdAt": row["created_at"],
    }


def qr_payment_json(row):
    return {
        "paymentId": row["payment_id"],
        "qrId": row["qr_id"],
        "from": {"walletId": row["payer_wallet"], "name": row["payer_name"]},
        "to": {"walletId": row["receiver_wallet"], "name": row["receiver_name"]},
        "amount": domain.money_to_json(row["amount_cents"], row["currency"]),
        "note": row["note"],
        "status": row["status"],
        "riskCheck": {
            "enoughBalance": bool(row["enough_balance"]),
            "withinLimit": bool(row["within_limit"]),
            "fraudScore": row["fraud_score"],
            "approved": row["rejection_reason"] is None,
        },
        "rejectionReason": row["rejection_reason"],
        "createdAt": row["created_at"],
    }


def load_qr(conn, qr_id):
    row = conn.execute(QR_QUERY, (qr_id,)).fetchone()
    if row is None:
        raise BusinessRuleError(404, "QR_NOT_FOUND", f"QR payment request {qr_id} does not exist")
    if row["status"] == "PENDING" and qr_status(row) == "EXPIRED":
        # write the expiry down, so the database shows it too
        conn.execute("UPDATE qr_requests SET status = 'EXPIRED' WHERE qr_id = ? AND status = 'PENDING'", (qr_id,))
        row = conn.execute(QR_QUERY, (qr_id,)).fetchone()
    return row


def load_scanned_qr(conn, content, qr_id=None):
    """Check a scanned QR text: format, signature, and that it is the same as
    the request in the database (the database is the source of truth)."""
    try:
        fields = qr.parse(content)
    except qr.InvalidQR as e:
        raise BusinessRuleError(422, e.code, e.message)
    if qr_id is not None and fields["qrId"] != qr_id:
        raise BusinessRuleError(422, "INVALID_QR", "This QR code belongs to another payment request")
    row = load_qr(conn, fields["qrId"])
    if row["payload"] != content.strip():
        raise BusinessRuleError(422, "INVALID_QR", "The QR code does not match the payment request")
    return row


@app.post(f"{BASE}/qr-payments")
def create_qr_payment():
    data = read_json()
    wallet_id = data.get("walletId")
    if not isinstance(wallet_id, str) or not wallet_id:
        raise ValidationError("walletId: is required (the wallet that receives the money)")
    cents, currency = domain.parse_money(data.get("amount"), "amount")
    note = domain.parse_note(data.get("note"), domain.DEFAULT_QR_NOTE)

    conn = db.get_connection()
    try:
        wallet = load_wallet(conn, wallet_id)
        domain.check_qr_request(wallet, currency)

        qr_id = new_id("QR")
        expires = qr.unix_now() + qr.VALID_SECONDS
        expires_at = datetime.fromtimestamp(expires, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        payload = qr.build(qr_id, wallet_id, domain.money_to_json(cents, currency)["amount"], currency, expires)
        conn.execute(
            """INSERT INTO qr_requests (qr_id, receiver_wallet, amount_cents, currency, note, status, payload,
                   signature, expires_unix, expires_at, created_at)
               VALUES (?,?,?,?,?,'PENDING',?,?,?,?,?)""",
            (qr_id, wallet_id, cents, currency, note, payload, payload.rsplit("|", 1)[1],
             expires, expires_at, db.now()))
        row = load_qr(conn, qr_id)
    finally:
        conn.close()

    response = jsonify(qr_json(row))
    response.headers["Location"] = f"{BASE}/qr-payments/{qr_id}"
    return response, 201


@app.get(f"{BASE}/qr-payments/<qr_id>")
def get_qr_payment(qr_id):
    # the receiver's page asks every few seconds until the status is PAID
    conn = db.get_connection()
    try:
        row = load_qr(conn, qr_id)
    finally:
        conn.close()
    return jsonify(qr_json(row)), 200


@app.get(f"{BASE}/qr-payments/<qr_id>/qr.png")
def get_qr_image(qr_id):
    conn = db.get_connection()
    try:
        row = load_qr(conn, qr_id)
    finally:
        conn.close()
    domain.check_qr_payable(qr_status(row))
    return app.response_class(qr.png(row["payload"]), mimetype="image/png")


@app.post(f"{BASE}/qr-payments/verify")
def verify_qr_payment():
    # the payer's page sends the scanned text here first and shows who gets the
    # money. Only the server knows the secret, so only the server can check it.
    data = read_json()
    if not isinstance(data.get("qrContent"), str):
        raise ValidationError("qrContent: is required (the text inside the QR code)")
    conn = db.get_connection()
    try:
        row = load_scanned_qr(conn, data["qrContent"])
    finally:
        conn.close()
    domain.check_qr_payable(qr_status(row))
    return jsonify(qr_json(row)), 200


@app.post(f"{BASE}/qr-payments/<qr_id>/pay")
def pay_qr_payment(qr_id):
    key = read_idempotency_key()
    data = read_json()
    payer_id = data.get("payerWalletId")
    if not isinstance(payer_id, str) or not payer_id:
        raise ValidationError("payerWalletId: is required")
    if not isinstance(data.get("qrContent"), str):
        raise ValidationError("qrContent: is required (the text inside the QR code)")
    body_text = json.dumps({**data, "qrId": qr_id}, sort_keys=True)

    conn = db.get_connection()
    try:
        # BEGIN IMMEDIATE: two payers cannot pay the same code at the same time
        conn.execute("BEGIN IMMEDIATE")

        # 0. idempotency: a retry gets the first result, not "already paid"
        old = conn.execute("SELECT payment_id, request_body FROM qr_payments WHERE idempotency_key = ?",
                           (key,)).fetchone()
        if old is not None:
            conn.execute("ROLLBACK")
            if old["request_body"] != body_text:
                raise BusinessRuleError(409, "IDEMPOTENCY_KEY_REUSED",
                                        "This Idempotency-Key was already used with a different request body")
            return jsonify(qr_payment_json(conn.execute(QR_PAYMENT_QUERY, (old["payment_id"],)).fetchone())), 200

        # 1. signature, same as in the database, still PENDING and not expired
        request_row = load_scanned_qr(conn, data["qrContent"], qr_id)
        domain.check_qr_payable(qr_status(request_row))

        # 2. the same wallet rules as for a P2P transfer
        payer = load_wallet(conn, payer_id)
        receiver = load_wallet(conn, request_row["receiver_wallet"])
        if payer["wallet_id"] == receiver["wallet_id"]:
            raise BusinessRuleError(422, "SAME_WALLET", "You cannot pay your own QR code")
        domain.check_wallet_payment(payer, receiver, request_row["currency"])

        # 3. risk check (balance, daily limit, fraud rule)
        cents = request_row["amount_cents"]
        check, reason = wallet_risk_check(conn, payer, cents)

        # 4. save the try, move the money and close the QR code, all in one DB transaction
        payment_id = new_id("QRP")
        ts = db.now()
        conn.execute(
            "INSERT INTO qr_payments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (payment_id, key, body_text, qr_id, payer["wallet_id"], cents, request_row["currency"],
             "REJECTED" if reason else "COMPLETED", int(check["enoughBalance"]), int(check["withinLimit"]),
             check["fraudScore"], reason, ts))
        book_wallet_payment(conn, payer, receiver, cents, request_row["note"], ("QR_PAY", "QR_RECEIVE"),
                            payment_id, reason, ts)
        if reason is None:
            conn.execute("UPDATE qr_requests SET status = 'PAID', paid_by = ?, paid_at = ? WHERE qr_id = ?",
                         (payer["wallet_id"], ts, qr_id))
        # a rejected try leaves the code PENDING: the payer can top up and try again
        conn.execute("COMMIT")
        row = conn.execute(QR_PAYMENT_QUERY, (payment_id,)).fetchone()
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    return jsonify(qr_payment_json(row)), 201


@app.post(f"{BASE}/qr-payments/<qr_id>/cancel")
def cancel_qr_payment(qr_id):
    conn = db.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = load_qr(conn, qr_id)
        domain.check_qr_payable(qr_status(row))
        conn.execute("UPDATE qr_requests SET status = 'CANCELLED' WHERE qr_id = ?", (qr_id,))
        conn.execute("COMMIT")
        row = load_qr(conn, qr_id)
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return jsonify(qr_json(row)), 200


# ---------------------------------------------------------------------------
# Wallet context: link to the blockchain (FinNova Bank smart contract, Lab 11)
# ---------------------------------------------------------------------------
# 1. The customer connects MetaMask and signs a message with a one-time nonce,
#    which proves that they own the address. We save the address on the wallet.
# 2. Wallet -> blockchain: we debit the wallet in EUR and the operator account
#    sends the same value in ETH to the customer inside the contract.
# 3. Blockchain -> wallet: the customer sends ETH to the operator inside the
#    contract (MetaMask) and gives us the transaction hash. We check the
#    Transferred event on the chain and credit the wallet in EUR, once per hash.

CHAIN_CURRENCY = "EUR"             # the rate is in EUR, so only EUR wallets are linked
LINK_CHALLENGE_MINUTES = 10
TX_HASH_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")


def require_chain():
    if CHAIN is None:
        raise BusinessRuleError(503, "CHAIN_DISABLED", "The blockchain link is switched off on this server")
    return CHAIN


def rate_text():
    return str(ETH_EUR_RATE.quantize(Decimal("0.01")))


def short_hex(value):
    return f"{value[:6]}…{value[-4:]}"


def load_chain_wallet(conn, wallet_id):
    wallet = load_wallet(conn, wallet_id)
    if wallet["currency"] != CHAIN_CURRENCY:
        raise BusinessRuleError(422, "CURRENCY_NOT_SUPPORTED",
                                f"Only {CHAIN_CURRENCY} wallets can be linked to the blockchain")
    return wallet


def load_chain_link(conn, wallet_id):
    return conn.execute("SELECT * FROM chain_links WHERE wallet_id = ?", (wallet_id,)).fetchone()


def require_link(conn, wallet):
    link = load_chain_link(conn, wallet["wallet_id"])
    if link is None:
        raise BusinessRuleError(409, "NOT_LINKED", "Link an Ethereum address to this wallet first")
    if wallet["status"] != "ACTIVE":
        raise BusinessRuleError(409, "WALLET_FROZEN", "This wallet is frozen")
    return link


def linked_since(link):
    """The link time as unix seconds. Only transfers made after it are credited, so a
    transfer from before the link (for example before a demo reset) cannot be claimed."""
    return int(datetime.strptime(link["linked_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())


def eth_json(wei):
    wei = int(wei)
    return {"wei": str(wei), "eth": chain.format_eth(wei),
            "value": domain.money_to_json(chain.wei_to_cents(wei, ETH_EUR_RATE), CHAIN_CURRENCY)}


def chain_move_json(row):
    return {
        "moveId": row["move_id"],
        "walletId": row["wallet_id"],
        "direction": row["direction"],
        "amount": domain.money_to_json(row["amount_cents"], row["currency"]),
        "eth": chain.format_eth(int(row["amount_wei"])),
        "amountWei": row["amount_wei"],
        "rate": {"currency": row["currency"], "perEth": row["rate"]},
        "address": row["address"],
        "txHash": row["tx_hash"],
        "status": row["status"],
        "failureReason": row["failure_reason"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def load_move(conn, move_id):
    return conn.execute("SELECT * FROM chain_moves WHERE move_id = ?", (move_id,)).fetchone()


def add_chain_line(conn, move, tx_type, direction, status, ts):
    eth = chain.format_eth(int(move["amount_wei"]))
    reference = f"{eth} ETH" + (f" · tx {short_hex(move['tx_hash'])}" if move["tx_hash"] else "")
    conn.execute("INSERT INTO wallet_transactions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (new_id("WTX"), move["wallet_id"], tx_type, direction, move["amount_cents"], move["currency"],
                  f"Blockchain {short_hex(move['address'])}", reference, status, move["move_id"], ts))


@app.get(f"{BASE}/chain/config")
def chain_config():
    """What the wallet app needs for MetaMask: the network, the contract and the operator."""
    body = {"enabled": CHAIN is not None, "available": False, "reason": None,
            "rate": {"currency": CHAIN_CURRENCY, "perEth": rate_text()},
            "network": None, "chainId": None, "contract": None, "operator": None, "rpcUrl": None}
    if CHAIN is None:
        body["reason"] = "The blockchain link is switched off on this server"
        return jsonify(body), 200
    try:
        body.update(CHAIN.info())
        body["available"] = True
    except chain.ChainUnavailable as e:
        body["reason"] = str(e)
        body["operator"] = CHAIN.operator
    return jsonify(body), 200


@app.get(f"{BASE}/wallets/<wallet_id>/chain")
def wallet_chain(wallet_id):
    """The link, the balance in the contract, transfers not credited yet and the last moves."""
    conn = db.get_connection()
    try:
        wallet = load_chain_wallet(conn, wallet_id)
        link = load_chain_link(conn, wallet_id)
        moves = conn.execute("SELECT * FROM chain_moves WHERE wallet_id = ? ORDER BY created_at DESC, rowid DESC "
                             "LIMIT 10", (wallet_id,)).fetchall()
        credited = {r["tx_hash"] for r in conn.execute(
            "SELECT tx_hash FROM chain_moves WHERE direction = 'FROM_CHAIN' AND tx_hash IS NOT NULL").fetchall()}
    finally:
        conn.close()

    body = {"walletId": wallet["wallet_id"], "linked": link is not None,
            "address": link["address"] if link else None, "linkedAt": link["linked_at"] if link else None,
            "chainAvailable": False, "chainError": None, "onChainBalance": None, "uncredited": [],
            "moves": [chain_move_json(m) for m in moves]}
    if CHAIN is None:
        body["chainError"] = "The blockchain link is switched off on this server"
    elif link is not None:
        try:
            body["onChainBalance"] = eth_json(CHAIN.balance_of(link["address"]))
            body["uncredited"] = [{"txHash": p["txHash"], "blockNumber": p["blockNumber"], **eth_json(p["amountWei"])}
                                  for p in CHAIN.incoming(link["address"])
                                  if p["txHash"] not in credited and p["timestamp"] >= linked_since(link)]
            body["chainAvailable"] = True
        except chain.ChainUnavailable as e:
            body["chainError"] = str(e)
    return jsonify(body), 200


@app.post(f"{BASE}/wallets/<wallet_id>/chain-link/challenge")
def chain_link_challenge(wallet_id):
    data = read_json()
    try:
        address = chain.checksum(data.get("address"))
    except ValueError:
        raise ValidationError("address: must be an Ethereum address (0x and 40 hex digits)")

    conn = db.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        load_chain_wallet(conn, wallet_id)
        other = conn.execute("SELECT wallet_id FROM chain_links WHERE address = ? AND wallet_id <> ?",
                             (address, wallet_id)).fetchone()
        if other is not None:
            raise BusinessRuleError(409, "ADDRESS_ALREADY_LINKED", "This address is linked to another wallet")
        expires_at = (datetime.now(timezone.utc) + timedelta(minutes=LINK_CHALLENGE_MINUTES)) \
            .strftime("%Y-%m-%dT%H:%M:%SZ")
        message = chain.link_message(wallet_id, address, chain.new_nonce(), expires_at)
        # a new challenge replaces the old one, so an old signature cannot be used
        conn.execute("DELETE FROM chain_challenges WHERE wallet_id = ?", (wallet_id,))
        conn.execute("INSERT INTO chain_challenges VALUES (?,?,?,?)", (wallet_id, address, message, expires_at))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return jsonify({"walletId": wallet_id, "address": address, "message": message, "expiresAt": expires_at}), 201


@app.post(f"{BASE}/wallets/<wallet_id>/chain-link")
def chain_link(wallet_id):
    data = read_json()
    try:
        address = chain.checksum(data.get("address"))
    except ValueError:
        raise ValidationError("address: must be an Ethereum address (0x and 40 hex digits)")
    signature = data.get("signature")
    if not isinstance(signature, str) or not signature:
        raise ValidationError("signature: is required (the personal_sign signature of the challenge message)")

    conn = db.get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        load_chain_wallet(conn, wallet_id)
        challenge = conn.execute("SELECT * FROM chain_challenges WHERE wallet_id = ?", (wallet_id,)).fetchone()
        if challenge is None or challenge["address"] != address:
            raise BusinessRuleError(409, "NO_CHALLENGE", "Ask for a challenge for this address first")
        if challenge["expires_at"] < db.now():
            raise BusinessRuleError(409, "CHALLENGE_EXPIRED", "The challenge has expired, ask for a new one")
        if chain.recover_signer(challenge["message"], signature) != address:
            raise BusinessRuleError(422, "INVALID_SIGNATURE", "The signature was not made by this address")
        if conn.execute("SELECT 1 FROM chain_links WHERE address = ? AND wallet_id <> ?",
                        (address, wallet_id)).fetchone():
            raise BusinessRuleError(409, "ADDRESS_ALREADY_LINKED", "This address is linked to another wallet")

        ts = db.now()
        conn.execute("DELETE FROM chain_challenges WHERE wallet_id = ?", (wallet_id,))   # one use only
        conn.execute("DELETE FROM chain_links WHERE wallet_id = ?", (wallet_id,))        # a new address replaces the old
        conn.execute("INSERT INTO chain_links VALUES (?,?,?)", (wallet_id, address, ts))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return jsonify({"walletId": wallet_id, "address": address, "linkedAt": ts}), 200


@app.delete(f"{BASE}/wallets/<wallet_id>/chain-link")
def chain_unlink(wallet_id):
    conn = db.get_connection()
    try:
        load_chain_wallet(conn, wallet_id)
        if load_chain_link(conn, wallet_id) is None:
            raise BusinessRuleError(404, "NOT_LINKED", "This wallet has no linked address")
        conn.execute("DELETE FROM chain_links WHERE wallet_id = ?", (wallet_id,))
    finally:
        conn.close()
    return "", 204


@app.post(f"{BASE}/wallets/<wallet_id>/chain/withdraw")
def chain_withdraw(wallet_id):
    """Wallet -> blockchain: debit EUR here, the operator sends ETH in the contract."""
    chain_backend = require_chain()
    key = read_idempotency_key()
    data = read_json()
    cents, currency = domain.parse_money(data.get("amount"), "amount")
    body_text = json.dumps(data, sort_keys=True)

    conn = db.get_connection()
    try:
        old = conn.execute("SELECT * FROM chain_moves WHERE idempotency_key = ?", (key,)).fetchone()
        if old is not None:
            if old["request_body"] != body_text or old["wallet_id"] != wallet_id:
                raise BusinessRuleError(409, "IDEMPOTENCY_KEY_REUSED",
                                        "This Idempotency-Key was already used with a different request")
            return jsonify(chain_move_json(old)), 200

        wallet = load_chain_wallet(conn, wallet_id)
        if currency != wallet["currency"]:
            raise BusinessRuleError(422, "CURRENCY_MISMATCH",
                                    f"The amount must be in the wallet currency ({wallet['currency']})")
        link = require_link(conn, wallet)
        wei = chain.cents_to_wei(cents, ETH_EUR_RATE)
        chain_backend.info()   # is the chain there? Better to know before we touch the money

        # 1. risk check and reserve the money, in one DB transaction
        conn.execute("BEGIN IMMEDIATE")
        wallet = load_wallet(conn, wallet_id)
        check, reason = wallet_risk_check(conn, wallet, cents)
        move_id = new_id("CHN")
        ts = db.now()
        conn.execute("INSERT INTO chain_moves VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (move_id, wallet_id, "TO_CHAIN", key, body_text, cents, currency, str(wei), rate_text(),
                      link["address"], None, "REJECTED" if reason else "PENDING", reason, ts, ts))
        if reason:
            add_chain_line(conn, load_move(conn, move_id), "CHAIN_OUT", "DEBIT", "REJECTED", ts)
        else:
            conn.execute("UPDATE wallets SET balance_cents = balance_cents - ? WHERE wallet_id = ?", (cents, wallet_id))
        conn.execute("COMMIT")
        if reason:
            row = load_move(conn, move_id)
            return jsonify(chain_move_json(row)), 201

        # 2. send the ETH. The DB is not locked while we wait for the chain.
        try:
            tx_hash = chain_backend.send_to(link["address"], wei)
        except (chain.ChainError, chain.ChainUnavailable) as e:
            # 3b. nothing was sent: give the money back, keep the failed try in the history
            conn.execute("BEGIN IMMEDIATE")
            ts = db.now()
            conn.execute("UPDATE wallets SET balance_cents = balance_cents + ? WHERE wallet_id = ?", (cents, wallet_id))
            conn.execute("UPDATE chain_moves SET status = 'FAILED', failure_reason = ?, updated_at = ? "
                         "WHERE move_id = ?", (getattr(e, "code", "CHAIN_UNAVAILABLE"), ts, move_id))
            add_chain_line(conn, load_move(conn, move_id), "CHAIN_OUT", "DEBIT", "FAILED", ts)
            conn.execute("COMMIT")
            if isinstance(e, chain.ChainError):
                raise chain.ChainError("OPERATOR_TX_FAILED", f"The ETH could not be sent ({e.message}). "
                                       "Your wallet was not charged.")
            raise

        # 3a. sent: the move is done, the debit shows up in the history
        conn.execute("BEGIN IMMEDIATE")
        ts = db.now()
        conn.execute("UPDATE chain_moves SET status = 'COMPLETED', tx_hash = ?, updated_at = ? WHERE move_id = ?",
                     (tx_hash, ts, move_id))
        row = load_move(conn, move_id)
        add_chain_line(conn, row, "CHAIN_OUT", "DEBIT", "COMPLETED", ts)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    response = jsonify(chain_move_json(row))
    response.headers["Location"] = f"{BASE}/wallets/{wallet_id}/chain/moves/{move_id}"
    return response, 201


@app.post(f"{BASE}/wallets/<wallet_id>/chain/deposit")
def chain_deposit(wallet_id):
    """Blockchain -> wallet: check the customer's transfer to the operator, credit EUR."""
    chain_backend = require_chain()
    data = read_json()
    tx_hash = data.get("txHash")
    if not isinstance(tx_hash, str) or not TX_HASH_RE.match(tx_hash):
        raise ValidationError("txHash: must be a transaction hash (0x and 64 hex digits)")
    tx_hash = tx_hash.lower()

    conn = db.get_connection()
    try:
        wallet = load_chain_wallet(conn, wallet_id)
        link = require_link(conn, wallet)
        old = conn.execute("SELECT * FROM chain_moves WHERE tx_hash = ?", (tx_hash,)).fetchone()
        if old is not None:
            if old["wallet_id"] == wallet_id and old["direction"] == "FROM_CHAIN":
                return jsonify(chain_move_json(old)), 200   # the same hash again: already credited
            raise BusinessRuleError(409, "TX_ALREADY_USED", "This transaction was already booked")

        # 1. read the transaction from the chain (raises if it is not a transfer to the operator)
        payment = chain_backend.find_payment(tx_hash)
        if payment["from"] != link["address"]:
            raise BusinessRuleError(422, "NOT_YOUR_TRANSFER",
                                    "This transfer was not sent from the address linked to this wallet")
        if payment["timestamp"] < linked_since(link):
            raise BusinessRuleError(422, "TRANSFER_BEFORE_LINK",
                                    "This transfer was made before the address was linked to this wallet")
        wei = payment["amountWei"]
        cents = chain.wei_to_cents(wei, ETH_EUR_RATE)
        if cents < 1:
            raise BusinessRuleError(422, "AMOUNT_TOO_SMALL", "The transfer is worth less than 0.01 EUR")

        # 2. credit the wallet, once per transaction hash
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM chain_moves WHERE tx_hash = ?", (tx_hash,)).fetchone():
            raise BusinessRuleError(409, "TX_ALREADY_USED", "This transaction was already booked")
        move_id = new_id("CHN")
        ts = db.now()
        conn.execute("INSERT INTO chain_moves VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (move_id, wallet_id, "FROM_CHAIN", None, None, cents, CHAIN_CURRENCY, str(wei), rate_text(),
                      link["address"], tx_hash, "COMPLETED", None, ts, ts))
        conn.execute("UPDATE wallets SET balance_cents = balance_cents + ? WHERE wallet_id = ?", (cents, wallet_id))
        row = load_move(conn, move_id)
        add_chain_line(conn, row, "CHAIN_IN", "CREDIT", "COMPLETED", ts)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    response = jsonify(chain_move_json(row))
    response.headers["Location"] = f"{BASE}/wallets/{wallet_id}/chain/moves/{move_id}"
    return response, 201


@app.get(f"{BASE}/wallets/<wallet_id>/chain/moves/<move_id>")
def get_chain_move(wallet_id, move_id):
    conn = db.get_connection()
    row = conn.execute("SELECT * FROM chain_moves WHERE move_id = ? AND wallet_id = ?", (move_id, wallet_id)).fetchone()
    conn.close()
    if row is None:
        raise BusinessRuleError(404, "MOVE_NOT_FOUND", f"Blockchain move {move_id} does not exist for this wallet")
    return jsonify(chain_move_json(row)), 200



# ---------------------------------------------------------------------------
# Health check (public, used by the CI/CD pipeline after a deployment)
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    try:
        conn = db.get_connection()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        database = "UP"
    except Exception:
        database = "DOWN"
    body = {"status": "UP" if database == "UP" else "DOWN", "environment": ENVIRONMENT,
            "database": {"status": database, "engine": "postgresql" if db.using_postgres() else "sqlite"},
            "version": os.environ.get("APP_VERSION", "local"), "timestamp": db.now()}
    return jsonify(body), 200 if database == "UP" else 503


# ---------------------------------------------------------------------------
# Swagger UI, the OpenAPI file and the React wallet app
# ---------------------------------------------------------------------------

@app.get("/")
@app.get("/docs")
def swagger_ui():
    return send_from_directory(HERE, "swagger.html")


@app.get("/openapi.yaml")
def openapi_file():
    return send_from_directory(HERE, "openapi.yaml", mimetype="application/yaml")


@app.get("/app/")
@app.get("/app/<path:path>")
def wallet_app(path=""):
    # files from the React build (npm run build), every other path gets
    # index.html so the React router can show the right page
    if path and os.path.isfile(os.path.join(FRONTEND_DIST, path)):
        return send_from_directory(FRONTEND_DIST, path)
    if not os.path.isfile(os.path.join(FRONTEND_DIST, "index.html")):
        return error(404, "FRONTEND_NOT_BUILT",
                     "Run npm run build in Wallet/frontend, or open the dev server http://localhost:5173/app/")
    return send_from_directory(FRONTEND_DIST, "index.html")


if __name__ == "__main__":
    setup_database()
    print(f"FinNova API running. Swagger UI: http://localhost:8000/docs  Card gateway: {GATEWAY.name}")
    app.run(host="127.0.0.1", port=8000, debug=False)
