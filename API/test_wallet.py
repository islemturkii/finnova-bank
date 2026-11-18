"""Tests for the wallet, the top-up and the card gateways. Run with:  pytest -v"""

import hashlib
import hmac
import json
import time
from datetime import date
from types import SimpleNamespace

import pytest

import app as finnova
import database as db
import gateway

AUTH = {"Authorization": "Bearer finnova-demo-token"}
OK_CARD = {"cardNumber": "4242 4242 4242 4242", "expiry": "12/30", "cvc": "123"}
DECLINED_CARD = {**OK_CARD, "cardNumber": "4000 0000 0000 0002"}
NO_FUNDS_CARD = {**OK_CARD, "cardNumber": "4000 0000 0000 9995"}
STRIPE_WEBHOOK_SECRET = "whsec_test_secret"


@pytest.fixture
def client(tmp_path):
    # every test gets a new, empty database with the demo data and the mock gateway
    db.DB_PATH = str(tmp_path / "test.db")
    finnova.setup_database()
    finnova.GATEWAY = gateway.MockGateway()
    finnova.app.config["TESTING"] = True
    return finnova.app.test_client()


def balance(client, wallet_id="WAL-DEMO0001"):
    return client.get(f"/api/v1/wallets/{wallet_id}", headers=AUTH).get_json()["balance"]["amount"]


def start_topup(client, amount="20.00", wallet_id="WAL-DEMO0001", currency="EUR"):
    return client.post(f"/api/v1/wallets/{wallet_id}/topups", headers=AUTH,
                       json={"amount": {"amount": amount, "currency": currency}})


def get_topup(client, topup, wallet_id="WAL-DEMO0001"):
    return client.get(f"/api/v1/wallets/{wallet_id}/topups/{topup['topupId']}", headers=AUTH).get_json()


def intent_id(topup):
    return topup["checkoutUrl"].rsplit("/", 1)[-1]


def pay(client, topup, card):
    return client.post(f"/mock-gateway/checkout/{intent_id(topup)}/pay", json=card)


def history(wallet_id="WAL-DEMO0001"):
    conn = db.get_connection()
    rows = conn.execute("SELECT * FROM wallet_transactions WHERE wallet_id = ? ORDER BY rowid",
                        (wallet_id,)).fetchall()
    conn.close()
    return rows


def mock_event(topup, event_type="payment.succeeded", amount="20.00", wallet_id="WAL-DEMO0001", event_id="evt_1"):
    return {
        "id": event_id, "type": event_type, "created": db.now(),
        "data": {"intentId": intent_id(topup), "amount": {"amount": amount, "currency": "EUR"},
                 "metadata": {"paymentId": topup["topupId"], "walletId": wallet_id},
                 "cardLast4": "4242", "failureCode": None},
    }


def send_mock_webhook(client, event, timestamp=None):
    body = json.dumps(event).encode()
    headers = {gateway.MOCK_SIGNATURE_HEADER: gateway.sign(body, timestamp)}
    return client.post("/gateway/webhook", data=body, headers=headers, content_type="application/json")


# ---------- security, pages and demo data ----------

def test_token_is_required(client):
    r = client.get("/api/v1/wallets/WAL-DEMO0001")
    assert r.status_code == 401
    assert r.get_json()["error"] == "UNAUTHORIZED"


def test_gateway_pages_are_public(client):
    assert client.get("/mock-gateway/checkout/anything").status_code == 200


def test_two_demo_wallets_with_money(client):
    a = client.get("/api/v1/wallets/WAL-DEMO0001", headers=AUTH).get_json()
    b = client.get("/api/v1/wallets/WAL-DEMO0002", headers=AUTH).get_json()
    assert a["ownerName"] == "Alex Demo" and a["balance"] == {"amount": "250.00", "currency": "EUR"}
    assert b["ownerName"] == "Maya Kovacs" and b["balance"] == {"amount": "40.00", "currency": "EUR"}
    # the opening balance is in the history
    assert [r["amount_cents"] for r in history()] == [25000]


def test_week5_database_gets_the_wallet_demo_data(client):
    # a finnova.db from Week 5 has the customers but no wallets yet
    conn = db.get_connection()
    conn.executescript("DELETE FROM wallet_transactions; DELETE FROM wallets;")
    conn.close()
    db.init_db()
    assert balance(client) == "250.00"
    assert balance(client, "WAL-DEMO0002") == "40.00"


def test_wallet_owner_is_a_week5_customer(client):
    # the wallet uses the same customers as the Week 5 endpoints
    r = client.post("/api/v1/customers", headers=AUTH, json={
        "personalDetails": {"firstName": "Lena", "lastName": "Toth", "dateOfBirth": "2000-02-02",
                            "nationality": "HU"},
        "contactInfo": {"email": "lena.toth@example.com", "phoneNumber": "+36305550000"},
        "address": {"street": "Fo utca 1", "city": "Budapest", "postalCode": "1011", "country": "HU"},
        "identityDocument": {"documentType": "PASSPORT", "documentNumber": "AB123456",
                             "expiryDate": "2032-01-01"},
    })
    customer_id = r.get_json()["customerId"]
    r = client.post("/api/v1/wallets", headers=AUTH, json={"customerId": customer_id, "currency": "HUF"})
    assert r.status_code == 201
    assert r.get_json()["ownerName"] == "Lena Toth"
    assert r.get_json()["dailyLimit"] == {"amount": "400000.00", "currency": "HUF"}


# ---------- POST /wallets and GET /wallets/{id} ----------

def test_create_wallet_and_get_it(client):
    r = client.post("/api/v1/wallets", headers=AUTH, json={"customerId": "CUS-DEMO0003", "currency": "EUR"})
    assert r.status_code == 201
    wallet = r.get_json()
    assert wallet["walletId"].startswith("WAL-")
    assert wallet["ownerName"] == "Ben Nagy"
    assert wallet["balance"] == {"amount": "0.00", "currency": "EUR"}
    assert wallet["dailyLimit"] == {"amount": "1000.00", "currency": "EUR"}
    assert wallet["status"] == "ACTIVE"
    assert r.headers["Location"] == f"/api/v1/wallets/{wallet['walletId']}"

    r = client.get(f"/api/v1/wallets/{wallet['walletId']}", headers=AUTH)
    assert r.status_code == 200
    assert r.get_json() == wallet


def test_one_wallet_per_currency(client):
    r = client.post("/api/v1/wallets", headers=AUTH, json={"customerId": "CUS-DEMO0001", "currency": "EUR"})
    assert r.status_code == 409
    assert r.get_json()["error"] == "WALLET_ALREADY_EXISTS"
    r = client.post("/api/v1/wallets", headers=AUTH, json={"customerId": "CUS-DEMO0001", "currency": "HUF"})
    assert r.status_code == 201


def test_create_wallet_errors(client):
    assert client.post("/api/v1/wallets", headers=AUTH,
                       json={"customerId": "CUS-NOPE", "currency": "EUR"}).status_code == 404
    assert client.post("/api/v1/wallets", headers=AUTH,
                       json={"customerId": "CUS-DEMO0003", "currency": "USD"}).status_code == 400
    assert client.post("/api/v1/wallets", headers=AUTH, json={"currency": "EUR"}).status_code == 400
    assert client.post("/api/v1/wallets", headers=AUTH, data="hello").status_code == 415


def test_create_wallet_needs_verified_customer(client):
    conn = db.get_connection()
    conn.execute("UPDATE customers SET status = 'REGISTERED' WHERE customer_id = 'CUS-DEMO0003'")
    conn.close()
    r = client.post("/api/v1/wallets", headers=AUTH, json={"customerId": "CUS-DEMO0003", "currency": "EUR"})
    assert r.status_code == 409
    assert r.get_json()["error"] == "CUSTOMER_NOT_VERIFIED"


def test_unknown_wallet(client):
    r = client.get("/api/v1/wallets/WAL-NOPE", headers=AUTH)
    assert r.status_code == 404
    assert r.get_json()["error"] == "WALLET_NOT_FOUND"


# ---------- top-up with the mock gateway ----------

def test_topup_with_good_card_credits_the_wallet(client):
    r = start_topup(client, "20.00")
    assert r.status_code == 201
    topup = r.get_json()
    assert topup["topupId"].startswith("TOP-")
    assert topup["status"] == "CREATED"
    assert topup["gateway"] == "mock"
    assert topup["checkoutUrl"].startswith("http://localhost/mock-gateway/checkout/mock_")
    assert balance(client) == "250.00"          # nothing yet, the card is not paid

    r = pay(client, topup, OK_CARD)
    assert r.status_code == 200
    assert r.get_json()["status"] == "succeeded"
    # back to the dashboard of the web app, with the top-up ID
    assert r.get_json()["redirectUrl"] == \
        f"http://localhost/app/dashboard?wallet=WAL-DEMO0001&topup={topup['topupId']}"

    assert balance(client) == "270.00"
    done = get_topup(client, topup)
    assert done["status"] == "SUCCEEDED"
    assert done["cardLast4"] == "4242"
    assert done["checkoutUrl"] is None
    last = history()[-1]
    assert (last["type"], last["status"], last["amount_cents"]) == ("TOPUP", "COMPLETED", 2000)


@pytest.mark.parametrize("card, reason", [(DECLINED_CARD, "card_declined"),
                                          (NO_FUNDS_CARD, "insufficient_funds")])
def test_declined_card_changes_nothing_and_can_be_retried(client, card, reason):
    topup = start_topup(client, "20.00").get_json()
    r = pay(client, topup, card)
    assert r.status_code == 200
    assert r.get_json()["status"] == "failed"
    assert r.get_json()["failureCode"] == reason
    assert r.get_json()["redirectUrl"] is None

    assert balance(client) == "250.00"
    still_open = get_topup(client, topup)
    assert still_open["status"] == "CREATED"         # like Stripe, another card can be tried
    assert still_open["failureReason"] == reason
    assert history()[-1]["status"] == "FAILED"       # the failed try is in the history

    assert pay(client, topup, OK_CARD).get_json()["status"] == "succeeded"
    assert balance(client) == "270.00"
    assert get_topup(client, topup)["status"] == "SUCCEEDED"


def test_cancelled_checkout(client):
    topup = start_topup(client, "20.00").get_json()
    r = client.post(f"/mock-gateway/checkout/{intent_id(topup)}/cancel")
    assert r.status_code == 200
    assert "topup=" in r.get_json()["redirectUrl"]
    cancelled = get_topup(client, topup)
    assert cancelled["status"] == "FAILED"
    assert cancelled["failureReason"] == "canceled"
    assert balance(client) == "250.00"
    assert pay(client, topup, OK_CARD).status_code == 409


def test_checkout_can_only_be_paid_once(client):
    topup = start_topup(client, "20.00").get_json()
    pay(client, topup, OK_CARD)
    r = pay(client, topup, OK_CARD)
    assert r.status_code == 409
    assert balance(client) == "270.00"


def test_topup_rules(client):
    assert start_topup(client, "20.00", currency="HUF").status_code == 422      # wallet is EUR
    assert start_topup(client, "1000.01").status_code == 422                    # over the top-up limit
    assert start_topup(client, "20").status_code == 400
    assert start_topup(client, "0.00").status_code == 400
    assert start_topup(client, "20.00", wallet_id="WAL-NOPE").status_code == 404

    conn = db.get_connection()
    conn.execute("UPDATE wallets SET status = 'FROZEN' WHERE wallet_id = 'WAL-DEMO0001'")
    conn.close()
    r = start_topup(client, "20.00")
    assert r.status_code == 409
    assert r.get_json()["error"] == "WALLET_FROZEN"


def test_card_form_validation(client):
    topup = start_topup(client, "20.00").get_json()
    bad_cards = [
        {**OK_CARD, "cardNumber": "4242 4242 4242 4241"},     # Luhn check fails
        {**OK_CARD, "cardNumber": "5555 5555 5555 4444"},     # valid number, but not a test card
        {**OK_CARD, "expiry": "13/30"},
        {**OK_CARD, "expiry": "01/20"},                       # expired
        {**OK_CARD, "cvc": "12"},
    ]
    for card in bad_cards:
        assert pay(client, topup, card).status_code == 400, card
    assert client.post("/mock-gateway/checkout/mock_nope/pay", json=OK_CARD).status_code == 404
    assert balance(client) == "250.00"


def test_card_expiry_this_month_is_still_valid():
    this_month = date.today().strftime("%m/%y")
    assert gateway.validate_card({**OK_CARD, "expiry": this_month}) == "4242424242424242"


# ---------- webhook security ----------

def test_webhook_without_signature_is_refused(client):
    topup = start_topup(client, "20.00").get_json()
    r = client.post("/gateway/webhook", data=json.dumps(mock_event(topup)), content_type="application/json")
    assert r.status_code == 400
    assert r.get_json()["error"] == "INVALID_SIGNATURE"
    assert balance(client) == "250.00"


def test_webhook_with_changed_body_is_refused(client):
    topup = start_topup(client, "20.00").get_json()
    body = json.dumps(mock_event(topup)).encode()
    signature = gateway.sign(body)
    changed = body.replace(b"20.00", b"900.00")       # someone changes the amount
    r = client.post("/gateway/webhook", data=changed, content_type="application/json",
                    headers={gateway.MOCK_SIGNATURE_HEADER: signature})
    assert r.status_code == 400
    assert balance(client) == "250.00"


def test_old_webhook_is_refused(client):
    topup = start_topup(client, "20.00").get_json()
    r = send_mock_webhook(client, mock_event(topup), timestamp=1_000_000_000)
    assert r.status_code == 400
    assert balance(client) == "250.00"


def test_same_event_is_only_booked_once(client):
    topup = start_topup(client, "20.00").get_json()
    assert send_mock_webhook(client, mock_event(topup)).status_code == 200
    r = send_mock_webhook(client, mock_event(topup))
    assert r.status_code == 200
    assert r.get_json()["duplicate"] is True
    assert balance(client) == "270.00"
    # a second, different success event for the same top-up does not pay twice either
    assert send_mock_webhook(client, mock_event(topup, event_id="evt_2")).status_code == 200
    assert balance(client) == "270.00"


def test_webhook_must_match_the_topup(client):
    topup = start_topup(client, "20.00").get_json()
    assert send_mock_webhook(client, mock_event(topup, amount="900.00")).status_code == 422
    assert send_mock_webhook(client, mock_event(topup, wallet_id="WAL-DEMO0002")).status_code == 422
    assert balance(client) == "250.00"
    assert balance(client, "WAL-DEMO0002") == "40.00"


def test_webhook_for_unknown_topup(client):
    topup = {"topupId": "TOP-NOPE", "checkoutUrl": "x/mock_nope"}
    assert send_mock_webhook(client, mock_event(topup)).status_code == 404


# ---------- Stripe (test mode), without calling the real Stripe servers ----------

def stripe_headers(payload, secret=STRIPE_WEBHOOK_SECRET, timestamp=None):
    # the same signature scheme that Stripe uses for the Stripe-Signature header
    timestamp = timestamp or int(time.time())
    signature = hmac.new(secret.encode(), f"{timestamp}.{payload}".encode(), hashlib.sha256).hexdigest()
    return {"Stripe-Signature": f"t={timestamp},v1={signature}"}


def stripe_event(event_type, obj, event_id="evt_stripe_1"):
    return json.dumps({"id": event_id, "object": "event", "type": event_type, "data": {"object": obj}})


@pytest.fixture
def stripe_client(client, monkeypatch):
    import stripe
    stripe_gateway = gateway.StripeGateway("sk_test_dummy", STRIPE_WEBHOOK_SECRET)
    created = {}

    def fake_create(**params):
        created.update(params)
        return SimpleNamespace(id="cs_test_123", url="https://checkout.stripe.com/c/pay/cs_test_123")

    monkeypatch.setattr(stripe.checkout.Session, "create", fake_create)
    finnova.GATEWAY = stripe_gateway
    client.created = created
    return client


def test_stripe_checkout_is_created_with_our_ids(stripe_client):
    topup = start_topup(stripe_client, "20.00").get_json()
    assert topup["gateway"] == "stripe"
    assert topup["checkoutUrl"] == "https://checkout.stripe.com/c/pay/cs_test_123"
    params = stripe_client.created
    assert params["line_items"][0]["price_data"]["unit_amount"] == 2000
    assert params["line_items"][0]["price_data"]["currency"] == "eur"
    assert params["metadata"] == {"paymentId": topup["topupId"], "walletId": "WAL-DEMO0001"}
    assert params["payment_intent_data"]["metadata"] == params["metadata"]


def test_stripe_webhook_credits_the_wallet(stripe_client):
    topup = start_topup(stripe_client, "20.00").get_json()
    metadata = {"paymentId": topup["topupId"], "walletId": "WAL-DEMO0001"}

    failed = stripe_event("payment_intent.payment_failed", {
        "object": "payment_intent", "amount": 2000, "currency": "eur", "metadata": metadata,
        "last_payment_error": {"code": "card_declined", "decline_code": "generic_decline",
                               "payment_method": {"card": {"last4": "0002"}}}}, "evt_a")
    r = stripe_client.post("/gateway/webhook", data=failed, headers=stripe_headers(failed),
                           content_type="application/json")
    assert r.status_code == 200
    assert get_topup(stripe_client, topup)["failureReason"] == "generic_decline"
    assert balance(stripe_client) == "250.00"

    paid = stripe_event("checkout.session.completed", {
        "object": "checkout.session", "id": "cs_test_123", "amount_total": 2000, "currency": "eur",
        "payment_status": "paid", "metadata": metadata}, "evt_b")
    r = stripe_client.post("/gateway/webhook", data=paid, headers=stripe_headers(paid),
                           content_type="application/json")
    assert r.status_code == 200
    assert balance(stripe_client) == "270.00"
    assert get_topup(stripe_client, topup)["status"] == "SUCCEEDED"


def test_stripe_webhook_signature_is_checked(stripe_client):
    topup = start_topup(stripe_client, "20.00").get_json()
    paid = stripe_event("checkout.session.completed", {
        "amount_total": 2000, "currency": "eur", "payment_status": "paid",
        "metadata": {"paymentId": topup["topupId"], "walletId": "WAL-DEMO0001"}})
    for headers in ({}, stripe_headers(paid, secret="whsec_wrong"), stripe_headers(paid, timestamp=1_000_000_000)):
        r = stripe_client.post("/gateway/webhook", data=paid, headers=headers, content_type="application/json")
        assert r.status_code == 400
    assert balance(stripe_client) == "250.00"


def test_stripe_events_we_do_not_need_are_acknowledged(stripe_client):
    other = stripe_event("customer.created", {"object": "customer", "metadata": {}})
    r = stripe_client.post("/gateway/webhook", data=other, headers=stripe_headers(other),
                           content_type="application/json")
    assert r.status_code == 200


def test_gateway_is_chosen_from_the_environment(monkeypatch):
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    assert isinstance(gateway.from_env(), gateway.MockGateway)

    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_123")
    with pytest.raises(RuntimeError):
        gateway.from_env()                       # never a live key

    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_123")
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        gateway.from_env()                       # webhook secret is required

    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_123")
    assert isinstance(gateway.from_env(), gateway.StripeGateway)


# ---------- owner details for the dashboard ----------

def test_get_customer_for_the_dashboard(client):
    wallet = client.get("/api/v1/wallets/WAL-DEMO0002", headers=AUTH).get_json()
    r = client.get(f"/api/v1/customers/{wallet['customerId']}", headers=AUTH)
    assert r.status_code == 200
    c = r.get_json()
    assert c["personalDetails"]["firstName"] == "Maya"
    assert c["contactInfo"] == {"email": "maya.kovacs@finnova.example", "phoneNumber": "+36301234567"}
    assert c["status"] == "ACTIVE"
    # the ID document number is never shown in full
    assert c["identityDocument"]["documentNumber"].startswith("*")
    r = client.get("/api/v1/customers/CUS-NOPE", headers=AUTH)
    assert r.status_code == 404 and r.get_json()["error"] == "CUSTOMER_NOT_FOUND"
    assert client.get("/api/v1/customers/CUS-DEMO0001").status_code == 401


def test_huf_topups_cross_32bit_boundary(client):
    """54 valid HUF top-ups must remain consistent beyond INTEGER max."""
    response = client.post(
        "/api/v1/wallets",
        headers=AUTH,
        json={"customerId": "CUS-DEMO0003", "currency": "HUF"},
    )
    assert response.status_code == 201, response.get_json()
    wallet_id = response.get_json()["walletId"]

    for number in range(54):
        created = start_topup(
            client, "400000.00", wallet_id, "HUF"
        )
        assert created.status_code == 201, (
            number + 1, created.get_json()
        )

        topup = created.get_json()
        paid = pay(client, topup, OK_CARD)

        assert paid.status_code == 200, (
            number + 1, paid.get_json()
        )
        assert paid.get_json()["status"] == "succeeded"

        completed = get_topup(client, topup, wallet_id)
        assert completed["status"] == "SUCCEEDED"

        expected = f"{(number + 1) * 400000:.2f}"
        assert balance(client, wallet_id) == expected

    rows = history(wallet_id)
    completed_topups = [
        row for row in rows
        if row["type"] == "TOPUP"
        and row["status"] == "COMPLETED"
    ]

    assert len(completed_topups) == 54
    assert sum(
        row["amount_cents"] for row in completed_topups
    ) == 2160000000

    assert balance(client, wallet_id) == "21600000.00"
