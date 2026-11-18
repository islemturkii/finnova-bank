"""Tests for P2P transfers between wallets. Run with:  pytest -v"""

import uuid

import pytest

import app as finnova
import database as db
import gateway

AUTH = {"Authorization": "Bearer finnova-demo-token"}
ALEX, MAYA = "WAL-DEMO0001", "WAL-DEMO0002"


@pytest.fixture
def client(tmp_path):
    # every test gets a new, empty database with the demo data
    db.DB_PATH = str(tmp_path / "test.db")
    finnova.setup_database()
    finnova.GATEWAY = gateway.MockGateway()
    finnova.app.config["TESTING"] = True
    return finnova.app.test_client()


def send(client, to=MAYA, amount="10.00", currency="EUR", note="Pizza", from_wallet=ALEX, key=None):
    headers = {**AUTH, "Idempotency-Key": key or uuid.uuid4().hex}
    body = {"fromWalletId": from_wallet, "to": to, "amount": {"amount": amount, "currency": currency}}
    if note is not None:
        body["note"] = note
    return client.post("/api/v1/transfers", headers=headers, json=body)


def balance(client, wallet_id):
    return client.get(f"/api/v1/wallets/{wallet_id}", headers=AUTH).get_json()["balance"]["amount"]


def lines(wallet_id):
    conn = db.get_connection()
    rows = conn.execute("""SELECT type, direction, amount_cents, counterparty, reference, status, related_id
                           FROM wallet_transactions WHERE wallet_id = ? AND type != 'TOPUP' ORDER BY rowid""",
                        (wallet_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def set_wallet(wallet_id, **fields):
    conn = db.get_connection()
    for column, value in fields.items():
        conn.execute(f"UPDATE wallets SET {column} = ? WHERE wallet_id = ?", (value, wallet_id))
    conn.close()


def total_money():
    conn = db.get_connection()
    total = conn.execute("SELECT SUM(balance_cents) FROM wallets").fetchone()[0]
    conn.close()
    return total


# ---------- the happy path ----------

def test_transfer_moves_the_money(client):
    r = send(client)
    assert r.status_code == 201
    t = r.get_json()
    assert t["status"] == "COMPLETED" and t["rejectionReason"] is None
    assert t["from"] == {"walletId": ALEX, "name": "Alex Demo"}
    assert t["to"] == {"walletId": MAYA, "name": "Maya Kovacs"}
    assert t["amount"] == {"amount": "10.00", "currency": "EUR"}
    assert t["note"] == "Pizza"
    assert t["riskCheck"] == {"enoughBalance": True, "withinLimit": True, "fraudScore": 10, "approved": True}
    assert r.headers["Location"] == f"/api/v1/transfers/{t['transferId']}"

    assert balance(client, ALEX) == "240.00"
    assert balance(client, MAYA) == "50.00"
    # one line in each history, both point to the transfer
    assert lines(ALEX) == [{"type": "P2P_OUT", "direction": "DEBIT", "amount_cents": 1000, "counterparty": "Maya Kovacs",
                            "reference": "Pizza", "status": "COMPLETED", "related_id": t["transferId"]}]
    assert lines(MAYA) == [{"type": "P2P_IN", "direction": "CREDIT", "amount_cents": 1000, "counterparty": "Alex Demo",
                            "reference": "Pizza", "status": "COMPLETED", "related_id": t["transferId"]}]


def test_get_transfer(client):
    t = send(client).get_json()
    r = client.get(f"/api/v1/transfers/{t['transferId']}", headers=AUTH)
    assert r.status_code == 200 and r.get_json() == t
    r = client.get("/api/v1/transfers/TRF-NOPE", headers=AUTH)
    assert r.status_code == 404 and r.get_json()["error"] == "TRANSFER_NOT_FOUND"


def test_note_is_optional(client):
    assert send(client, note=None).get_json()["note"] == "P2P transfer"
    assert send(client, note="   ").get_json()["note"] == "P2P transfer"


def test_money_is_never_lost_or_created(client):
    before = total_money()
    send(client, amount="12.34")
    send(client, from_wallet=MAYA, to=ALEX, amount="5.00")
    send(client, from_wallet=MAYA, amount="999.00", to=ALEX)   # rejected
    assert total_money() == before


# ---------- finding the receiver ----------

@pytest.mark.parametrize("to", [
    "WAL-DEMO0002", "wal-demo0002",
    "maya.kovacs@finnova.example", "Maya.Kovacs@FinNova.example",
    "+36301234567", "+36 30 123 4567", "+36-30-123-4567",
])
def test_receiver_by_wallet_id_phone_or_email(client, to):
    r = send(client, to=to)
    assert r.status_code == 201
    assert r.get_json()["to"]["walletId"] == MAYA


def test_unknown_receiver(client):
    for to in ["WAL-NOPE0000", "nobody@finnova.example", "+36000000000"]:
        r = send(client, to=to)
        assert r.status_code == 404 and r.get_json()["error"] == "RECEIVER_NOT_FOUND", to
    # Ben is a customer, but has no wallet
    r = send(client, to="ben.nagy@finnova.example")
    assert r.status_code == 404
    assert "no EUR wallet" in r.get_json()["message"]
    assert balance(client, ALEX) == "250.00"


@pytest.mark.parametrize("to", ["", "   ", "maya", "not@an-email", "12345", None, 42])
def test_receiver_with_wrong_format(client, to):
    r = send(client, to=to)
    assert r.status_code == 400 and r.get_json()["error"] == "VALIDATION_ERROR"


def test_same_phone_for_two_customers(client):
    # phone numbers are not unique, so we ask for the e-mail or the wallet ID instead
    conn = db.get_connection()
    conn.execute("UPDATE customers SET phone_number = '+36301234567' WHERE customer_id = 'CUS-DEMO0003'")
    conn.close()
    client.post("/api/v1/wallets", headers=AUTH, json={"customerId": "CUS-DEMO0003", "currency": "EUR"})
    r = send(client, to="+36301234567")
    assert r.status_code == 409 and r.get_json()["error"] == "RECEIVER_AMBIGUOUS"


def test_lookup_for_the_confirm_screen(client):
    r = client.get("/api/v1/wallets/lookup?to=maya.kovacs@finnova.example", headers=AUTH)
    assert r.status_code == 200
    assert r.get_json() == {"walletId": MAYA, "ownerName": "Maya Kovacs", "currency": "EUR", "status": "ACTIVE"}
    r = client.get("/api/v1/wallets/lookup?to=%2B36301234567", headers=AUTH)
    assert r.get_json()["walletId"] == MAYA
    assert client.get("/api/v1/wallets/lookup?to=x@y.com", headers=AUTH).status_code == 404
    assert client.get("/api/v1/wallets/lookup", headers=AUTH).status_code == 400
    assert client.get("/api/v1/wallets/lookup?to=WAL-DEMO0002&currency=USD", headers=AUTH).status_code == 400


# ---------- rules ----------

def test_cannot_send_to_own_wallet(client):
    for to in [ALEX, "alex.demo@finnova.example"]:
        r = send(client, to=to)
        assert r.status_code == 422 and r.get_json()["error"] == "SAME_WALLET"
    assert balance(client, ALEX) == "250.00"


def test_currency_must_match(client):
    r = send(client, currency="HUF")
    assert r.status_code == 422 and r.get_json()["error"] == "CURRENCY_MISMATCH"
    # Ben gets a HUF wallet: Alex cannot send EUR to it by wallet ID
    huf = client.post("/api/v1/wallets", headers=AUTH, json={"customerId": "CUS-DEMO0003", "currency": "HUF"})
    r = send(client, to=huf.get_json()["walletId"])
    assert r.status_code == 422 and r.get_json()["error"] == "CURRENCY_MISMATCH"
    # and by e-mail we only look for his EUR wallet
    assert send(client, to="ben.nagy@finnova.example").status_code == 404


def test_frozen_wallets(client):
    set_wallet(MAYA, status="FROZEN")
    r = send(client)
    assert r.status_code == 409 and r.get_json()["error"] == "RECEIVER_WALLET_FROZEN"
    r = send(client, from_wallet=MAYA, to=ALEX)
    assert r.status_code == 409 and r.get_json()["error"] == "WALLET_FROZEN"


def test_unknown_sender_wallet(client):
    r = send(client, from_wallet="WAL-NOPE0000")
    assert r.status_code == 404 and r.get_json()["error"] == "WALLET_NOT_FOUND"


@pytest.mark.parametrize("body, field", [
    ({"to": MAYA, "amount": {"amount": "1.00", "currency": "EUR"}}, "fromWalletId"),
    ({"fromWalletId": ALEX, "to": MAYA}, "amount"),
    ({"fromWalletId": ALEX, "to": MAYA, "amount": {"amount": "1", "currency": "EUR"}}, "amount.amount"),
    ({"fromWalletId": ALEX, "to": MAYA, "amount": {"amount": "0.00", "currency": "EUR"}}, "amount.amount"),
    ({"fromWalletId": ALEX, "to": MAYA, "amount": {"amount": "1.00", "currency": "EUR"}, "note": "x" * 141}, "note"),
])
def test_validation(client, body, field):
    r = client.post("/api/v1/transfers", headers={**AUTH, "Idempotency-Key": uuid.uuid4().hex}, json=body)
    assert r.status_code == 400
    assert r.get_json()["message"].startswith(field)


def test_token_is_required(client):
    r = client.post("/api/v1/transfers", headers={"Idempotency-Key": uuid.uuid4().hex}, json={})
    assert r.status_code == 401


# ---------- risk check: rejected transfers are saved with the reason ----------

def test_not_enough_money_is_rejected_and_saved(client):
    r = send(client, from_wallet=MAYA, to=ALEX, amount="40.01")
    assert r.status_code == 201
    t = r.get_json()
    assert t["status"] == "REJECTED" and t["rejectionReason"] == "INSUFFICIENT_FUNDS"
    assert t["riskCheck"]["enoughBalance"] is False and t["riskCheck"]["approved"] is False
    assert balance(client, MAYA) == "40.00" and balance(client, ALEX) == "250.00"
    # the sender sees the rejected try, the receiver sees nothing
    assert [(l["type"], l["status"]) for l in lines(MAYA)] == [("P2P_OUT", "REJECTED")]
    assert lines(ALEX) == []
    # the whole balance can be sent, down to exactly 0.00
    assert send(client, from_wallet=MAYA, to=ALEX, amount="40.00").get_json()["status"] == "COMPLETED"
    assert balance(client, MAYA) == "0.00"


def test_daily_limit(client):
    set_wallet(ALEX, daily_limit_cents=1500)
    assert send(client, amount="10.00").get_json()["status"] == "COMPLETED"
    t = send(client, amount="10.00").get_json()
    assert t["status"] == "REJECTED" and t["rejectionReason"] == "DAILY_LIMIT_EXCEEDED"
    assert t["riskCheck"]["withinLimit"] is False
    # a rejected transfer does not use up the limit, 5.00 still fits
    assert send(client, amount="5.00").get_json()["status"] == "COMPLETED"
    assert balance(client, ALEX) == "235.00"


def test_received_money_does_not_count_for_the_daily_limit(client):
    set_wallet(MAYA, daily_limit_cents=1000)
    send(client, amount="50.00")                       # Alex -> Maya
    assert send(client, from_wallet=MAYA, to=ALEX, amount="10.00").get_json()["status"] == "COMPLETED"


def test_fraud_rule_after_five_payments_in_ten_minutes(client):
    for _ in range(5):
        assert send(client, amount="1.00").get_json()["status"] == "COMPLETED"
    t = send(client, amount="1.00").get_json()
    assert t["status"] == "REJECTED" and t["rejectionReason"] == "FRAUD_SUSPECTED"
    assert t["riskCheck"]["fraudScore"] == 80
    assert balance(client, ALEX) == "245.00"


def test_balance_can_never_go_below_zero_in_the_database(client):
    # even if the code had a bug, the CHECK constraint stops a negative balance
    conn = db.get_connection()
    with pytest.raises(Exception):
        conn.execute("UPDATE wallets SET balance_cents = -1 WHERE wallet_id = ?", (ALEX,))
    conn.close()


# ---------- idempotency ----------

def test_same_key_twice_sends_the_money_once(client):
    first = send(client, key="key-transfer-0001")
    again = send(client, key="key-transfer-0001")
    assert first.status_code == 201 and again.status_code == 200
    assert again.get_json() == first.get_json()
    assert balance(client, ALEX) == "240.00"
    assert len(lines(ALEX)) == 1


def test_same_key_with_other_body_is_refused(client):
    send(client, key="key-transfer-0002")
    r = send(client, key="key-transfer-0002", amount="99.00")
    assert r.status_code == 409 and r.get_json()["error"] == "IDEMPOTENCY_KEY_REUSED"
    assert balance(client, ALEX) == "240.00"


def test_rejected_transfer_is_idempotent_too(client):
    first = send(client, from_wallet=MAYA, to=ALEX, amount="100.00", key="key-transfer-0003")
    again = send(client, from_wallet=MAYA, to=ALEX, amount="100.00", key="key-transfer-0003")
    assert again.status_code == 200 and again.get_json()["transferId"] == first.get_json()["transferId"]
    assert len(lines(MAYA)) == 1


@pytest.mark.parametrize("key", [None, "short", "x" * 65])
def test_idempotency_key_is_required(client, key):
    headers = dict(AUTH)
    if key is not None:
        headers["Idempotency-Key"] = key
    r = client.post("/api/v1/transfers", headers=headers,
                    json={"fromWalletId": ALEX, "to": MAYA, "amount": {"amount": "1.00", "currency": "EUR"}})
    assert r.status_code == 400 and "Idempotency-Key" in r.get_json()["message"]
