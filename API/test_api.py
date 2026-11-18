"""Tests for the five endpoints. Run with:  pytest -v"""

import uuid

import pytest

import app as finnova
import database as db

AUTH = {"Authorization": "Bearer finnova-demo-token"}


@pytest.fixture
def client(tmp_path):
    # every test gets a new, empty database with the demo data
    db.DB_PATH = str(tmp_path / "test.db")
    db.init_db()
    finnova.app.config["TESTING"] = True
    return finnova.app.test_client()


def new_customer(email=None, **changes):
    body = {
        "personalDetails": {"firstName": "Maya", "lastName": "Kovacs",
                            "dateOfBirth": "1998-04-17", "nationality": "HU"},
        "contactInfo": {"email": email or f"maya.{uuid.uuid4().hex[:6]}@example.com",
                        "phoneNumber": "+36301234567"},
        "address": {"street": "Pazmany Peter setany 1/A", "city": "Budapest",
                    "postalCode": "1117", "country": "HU"},
        "identityDocument": {"documentType": "ID_CARD", "documentNumber": "123456AB",
                             "expiryDate": "2031-06-30"},
    }
    body.update(changes)
    return body


def payment(amount="25.00", source="ACC-DEMO0001", iban="HU67999000100000000000000002", currency="EUR"):
    return {
        "sourceAccountId": source,
        "beneficiary": {"name": "Alex Demo", "iban": iban},
        "amount": {"amount": amount, "currency": currency},
        "reference": "Test payment",
    }


def pay(client, body, key=None):
    headers = {**AUTH, "Idempotency-Key": key or str(uuid.uuid4())}
    return client.post("/api/v1/payments", json=body, headers=headers)


# ---------- security ----------

def test_token_is_required(client):
    r = client.get("/api/v1/accounts/ACC-DEMO0001")
    assert r.status_code == 401
    assert r.get_json()["error"] == "UNAUTHORIZED"


def test_docs_are_public(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.yaml").status_code == 200


# ---------- POST /customers ----------

def test_create_customer(client):
    r = client.post("/api/v1/customers", json=new_customer(), headers=AUTH)
    assert r.status_code == 201
    body = r.get_json()
    assert body["customerId"].startswith("CUS-")
    assert body["status"] == "VERIFIED"
    assert body["identityDocument"]["documentNumber"] == "****56AB"


def test_duplicate_email(client):
    client.post("/api/v1/customers", json=new_customer("same@example.com"), headers=AUTH)
    r = client.post("/api/v1/customers", json=new_customer("same@example.com"), headers=AUTH)
    assert r.status_code == 409
    assert r.get_json()["error"] == "EMAIL_ALREADY_REGISTERED"


def test_customer_must_be_adult(client):
    body = new_customer(personalDetails={"firstName": "Tom", "lastName": "Young",
                                         "dateOfBirth": "2015-01-01", "nationality": "HU"})
    r = client.post("/api/v1/customers", json=body, headers=AUTH)
    assert r.status_code == 400


def test_body_must_be_json(client):
    r = client.post("/api/v1/customers", data="hello", headers=AUTH)
    assert r.status_code == 415


# ---------- POST /accounts and GET /accounts/{id} ----------

def test_open_account_and_get_it(client):
    customer = client.post("/api/v1/customers", json=new_customer(), headers=AUTH).get_json()
    r = client.post("/api/v1/accounts", headers=AUTH,
                    json={"customerId": customer["customerId"], "accountType": "CURRENT", "currency": "HUF"})
    assert r.status_code == 201
    account = r.get_json()
    assert account["balance"] == {"amount": "0.00", "currency": "HUF"}
    assert account["iban"].startswith("HU") and len(account["iban"]) == 28
    assert r.headers["Location"] == f"/api/v1/accounts/{account['accountId']}"

    r = client.get(f"/api/v1/accounts/{account['accountId']}", headers=AUTH)
    assert r.status_code == 200
    assert r.get_json() == account


def test_open_account_unknown_customer(client):
    r = client.post("/api/v1/accounts", headers=AUTH,
                    json={"customerId": "CUS-NOPE", "accountType": "CURRENT", "currency": "EUR"})
    assert r.status_code == 404


def test_open_account_needs_verified_customer(client):
    finnova.AUTO_APPROVE_KYC = False
    try:
        customer = client.post("/api/v1/customers", json=new_customer(), headers=AUTH).get_json()
        assert customer["status"] == "REGISTERED"
        r = client.post("/api/v1/accounts", headers=AUTH,
                        json={"customerId": customer["customerId"], "accountType": "SAVINGS", "currency": "EUR"})
        assert r.status_code == 409
        assert r.get_json()["error"] == "CUSTOMER_NOT_VERIFIED"
    finally:
        finnova.AUTO_APPROVE_KYC = True


def test_unknown_account(client):
    r = client.get("/api/v1/accounts/ACC-NOPE", headers=AUTH)
    assert r.status_code == 404


# ---------- POST /payments ----------

def test_internal_payment_moves_money(client):
    r = pay(client, payment("25.00"))
    assert r.status_code == 201
    body = r.get_json()
    assert body["status"] == "SETTLED"
    assert body["receipt"]["settlementRef"].startswith("INTERNAL-")

    a = client.get("/api/v1/accounts/ACC-DEMO0001", headers=AUTH).get_json()
    b = client.get("/api/v1/accounts/ACC-DEMO0002", headers=AUTH).get_json()
    assert a["balance"]["amount"] == "4975.00"
    assert b["balance"]["amount"] == "75.00"


def test_external_payment(client):
    r = pay(client, payment("120.50", iban="DE89 3704 0044 0532 0130 00"))
    body = r.get_json()
    assert r.status_code == 201
    assert body["status"] == "SETTLED"
    assert body["receipt"]["settlementRef"].startswith("NPN-")


def test_insufficient_funds_is_rejected(client):
    r = pay(client, payment("300.00", source="ACC-DEMO0002", iban="DE89370400440532013000"))
    body = r.get_json()
    assert r.status_code == 201
    assert body["status"] == "REJECTED"
    assert body["rejectionReason"] == "INSUFFICIENT_FUNDS"
    assert body["receipt"] is None
    b = client.get("/api/v1/accounts/ACC-DEMO0002", headers=AUTH).get_json()
    assert b["balance"]["amount"] == "50.00"     # nothing moved


def test_daily_limit(client):
    r = pay(client, payment("2500.00", iban="DE89370400440532013000"))
    assert r.get_json()["rejectionReason"] == "DAILY_LIMIT_EXCEEDED"


def test_fraud_rule(client):
    for _ in range(5):
        assert pay(client, payment("1.00")).get_json()["status"] == "SETTLED"
    sixth = pay(client, payment("1.00")).get_json()
    assert sixth["status"] == "REJECTED"
    assert sixth["rejectionReason"] == "FRAUD_SUSPECTED"


def test_idempotency(client):
    key = str(uuid.uuid4())
    first = pay(client, payment("10.00"), key)
    again = pay(client, payment("10.00"), key)
    assert first.status_code == 201
    assert again.status_code == 200
    assert again.get_json() == first.get_json()
    a = client.get("/api/v1/accounts/ACC-DEMO0001", headers=AUTH).get_json()
    assert a["balance"]["amount"] == "4990.00"    # only booked once

    different = pay(client, payment("11.00"), key)
    assert different.status_code == 409


def test_invalid_payments(client):
    assert pay(client, payment(iban="HU00999000100000000000000002")).status_code == 400   # bad checksum
    assert pay(client, payment(amount="25")).status_code == 400                           # no decimals
    assert pay(client, payment(amount="0.00")).status_code == 400
    assert pay(client, payment(currency="HUF")).status_code == 422                        # account is EUR
    assert pay(client, payment(iban="HU94999000100000000000000001")).status_code == 422   # same account
    assert pay(client, payment(source="ACC-NOPE")).status_code == 404
    r = client.post("/api/v1/payments", json=payment(), headers=AUTH)                    # no key
    assert r.status_code == 400


# ---------- GET /transactions ----------

def test_transaction_history(client):
    p = pay(client, payment("25.00")).get_json()

    r = client.get("/api/v1/transactions?accountId=ACC-DEMO0001", headers=AUTH)
    assert r.status_code == 200
    history = r.get_json()
    assert history["totalItems"] == 2                     # opening deposit + payment
    assert history["items"][0]["paymentId"] == p["paymentId"]
    assert history["items"][0]["direction"] == "DEBIT"

    r = client.get("/api/v1/transactions?accountId=ACC-DEMO0002&direction=CREDIT", headers=AUTH)
    assert [e["direction"] for e in r.get_json()["items"]] == ["CREDIT", "CREDIT"]


def test_rejected_payment_has_no_ledger_entry(client):
    pay(client, payment("300.00", source="ACC-DEMO0002", iban="DE89370400440532013000"))
    history = client.get("/api/v1/transactions?accountId=ACC-DEMO0002", headers=AUTH).get_json()
    assert history["totalItems"] == 1                     # only the opening deposit


def test_transactions_validation(client):
    assert client.get("/api/v1/transactions", headers=AUTH).status_code == 400
    assert client.get("/api/v1/transactions?accountId=ACC-DEMO0001&size=500", headers=AUTH).status_code == 400
    assert client.get("/api/v1/transactions?accountId=ACC-NOPE", headers=AUTH).status_code == 404


def test_pagination(client):
    for _ in range(3):
        pay(client, payment("1.00"))
    r = client.get("/api/v1/transactions?accountId=ACC-DEMO0001&page=2&size=2", headers=AUTH).get_json()
    assert r["totalItems"] == 4
    assert len(r["items"]) == 2
