"""Tests for the wallet payment history. Run with:  pytest -v"""

import uuid

import pytest

import app as finnova
import database as db
import gateway

AUTH = {"Authorization": "Bearer finnova-demo-token"}
ALEX, MAYA = "WAL-DEMO0001", "WAL-DEMO0002"
OK_CARD = {"cardNumber": "4242 4242 4242 4242", "expiry": "12/30", "cvc": "123"}
DECLINED_CARD = {**OK_CARD, "cardNumber": "4000 0000 0000 0002"}


@pytest.fixture
def client(tmp_path):
    db.DB_PATH = str(tmp_path / "test.db")
    finnova.setup_database()
    finnova.GATEWAY = gateway.MockGateway()
    finnova.app.config["TESTING"] = True
    return finnova.app.test_client()


def history(client, wallet_id=ALEX, **params):
    return client.get(f"/api/v1/wallets/{wallet_id}/transactions", headers=AUTH, query_string=params)


def transfer(client, amount="10.00", from_wallet=ALEX, to=MAYA):
    return client.post("/api/v1/transfers", headers={**AUTH, "Idempotency-Key": uuid.uuid4().hex},
                       json={"fromWalletId": from_wallet, "to": to, "amount": {"amount": amount, "currency": "EUR"},
                             "note": "Lunch"}).get_json()


def topup(client, card, amount="20.00"):
    t = client.post(f"/api/v1/wallets/{ALEX}/topups", headers=AUTH,
                    json={"amount": {"amount": amount, "currency": "EUR"}}).get_json()
    client.post(f"/mock-gateway/checkout/{t['checkoutUrl'].rsplit('/', 1)[-1]}/pay", json=card)
    return t


def qr_pay(client, amount="7.00"):
    q = client.post("/api/v1/qr-payments", headers=AUTH,
                    json={"walletId": MAYA, "amount": {"amount": amount, "currency": "EUR"}, "note": "Book"}).get_json()
    return client.post(f"/api/v1/qr-payments/{q['qrId']}/pay", headers={**AUTH, "Idempotency-Key": uuid.uuid4().hex},
                       json={"payerWalletId": ALEX, "qrContent": q["qrContent"]}).get_json()


def set_dates(wallet_id, dates):
    """Give the lines of a wallet fixed dates, oldest line first."""
    conn = db.get_connection()
    ids = [r[0] for r in conn.execute("SELECT tx_id FROM wallet_transactions WHERE wallet_id = ? ORDER BY rowid",
                                      (wallet_id,))]
    for tx_id, ts in zip(ids, dates):
        conn.execute("UPDATE wallet_transactions SET created_at = ? WHERE tx_id = ?", (ts, tx_id))
    conn.close()


@pytest.fixture
def busy_alex(client):
    """Alex with every kind of line: opening balance, top-up, declined card, P2P out and in, QR pay."""
    topup(client, OK_CARD)                          # TOPUP COMPLETED  +20
    topup(client, DECLINED_CARD)                    # TOPUP FAILED
    transfer(client, "10.00")                       # P2P_OUT          -10
    transfer(client, "3.00", from_wallet=MAYA, to=ALEX)   # P2P_IN     +3
    qr_pay(client)                                  # QR_PAY           -7
    transfer(client, "9999.00")                     # P2P_OUT REJECTED
    return client


def test_history_has_every_type_newest_first(busy_alex):
    r = history(busy_alex)
    assert r.status_code == 200
    page = r.get_json()
    assert page["walletId"] == ALEX and page["totalItems"] == 7 and page["totalPages"] == 1
    assert [(i["type"], i["status"]) for i in page["items"]] == [
        ("P2P_OUT", "REJECTED"), ("QR_PAY", "COMPLETED"), ("P2P_IN", "COMPLETED"), ("P2P_OUT", "COMPLETED"),
        ("TOPUP", "FAILED"), ("TOPUP", "COMPLETED"), ("TOPUP", "COMPLETED"),
    ]
    qr_line = page["items"][1]
    assert qr_line["direction"] == "DEBIT" and qr_line["amount"] == {"amount": "7.00", "currency": "EUR"}
    assert qr_line["counterparty"] == "Maya Kovacs" and qr_line["reference"] == "Book"
    assert qr_line["relatedId"].startswith("QRP-") and qr_line["txId"].startswith("WTX-")
    assert page["items"][2]["counterparty"] == "Maya Kovacs"
    assert page["items"][5]["counterparty"] == "Card **** 4242"


def test_completed_lines_add_up_to_the_balance(busy_alex):
    items = history(busy_alex, size=100).get_json()["items"]
    total = sum((1 if i["direction"] == "CREDIT" else -1) * round(float(i["amount"]["amount"]) * 100)
                for i in items if i["status"] == "COMPLETED")
    wallet = busy_alex.get(f"/api/v1/wallets/{ALEX}", headers=AUTH).get_json()
    assert wallet["balance"]["amount"] == "256.00" and total == 25600


def test_filter_by_type(busy_alex):
    assert [i["type"] for i in history(busy_alex, type="QR_PAY").get_json()["items"]] == ["QR_PAY"]
    items = history(busy_alex, type="P2P_OUT,P2P_IN").get_json()["items"]
    assert [i["type"] for i in items] == ["P2P_OUT", "P2P_IN", "P2P_OUT"]
    # the same with the parameter twice, and in small letters
    r = busy_alex.get(f"/api/v1/wallets/{ALEX}/transactions?type=p2p_out&type=p2p_in", headers=AUTH)
    assert r.get_json()["totalItems"] == 3


def test_filter_by_status(busy_alex):
    assert history(busy_alex, status="REJECTED").get_json()["totalItems"] == 1
    assert history(busy_alex, status="FAILED", type="TOPUP").get_json()["totalItems"] == 1
    assert history(busy_alex, status="COMPLETED").get_json()["totalItems"] == 5


def test_filter_by_date(client):
    transfer(client)
    transfer(client)
    # opening balance, two transfers
    set_dates(ALEX, ["2026-10-01T08:00:00Z", "2026-10-15T23:59:59Z", "2026-10-16T00:00:00Z"])
    assert history(client, **{"from": "2026-10-15", "to": "2026-10-15"}).get_json()["totalItems"] == 1
    assert history(client, **{"from": "2026-10-15"}).get_json()["totalItems"] == 2
    assert history(client, to="2026-10-15").get_json()["totalItems"] == 2
    assert history(client, **{"from": "2026-11-01"}).get_json()["totalItems"] == 0


def test_pages(busy_alex):
    first = history(busy_alex, size=3).get_json()
    second = history(busy_alex, size=3, page=2).get_json()
    third = history(busy_alex, size=3, page=3).get_json()
    assert first["totalPages"] == 3 and first["totalItems"] == 7
    assert [len(p["items"]) for p in (first, second, third)] == [3, 3, 1]
    ids = [i["txId"] for p in (first, second, third) for i in p["items"]]
    assert len(set(ids)) == 7
    assert history(busy_alex, page=9).get_json()["items"] == []


def test_wallet_only_sees_its_own_lines(busy_alex):
    items = history(busy_alex, MAYA).get_json()["items"]
    assert {i["type"] for i in items} == {"TOPUP", "P2P_IN", "P2P_OUT", "QR_RECEIVE"}
    # Alex's rejected transfer is not in Maya's history
    assert all(i["status"] == "COMPLETED" for i in items)


@pytest.mark.parametrize("params", [
    {"type": "PAYMENT"}, {"type": "TOPUP,NOPE"}, {"status": "DONE"},
    {"from": "28.10.2026"}, {"to": "2026-13-01"}, {"from": "2026-10-02", "to": "2026-10-01"},
    {"page": 0}, {"size": 101}, {"page": "x"},
])
def test_wrong_filters(client, params):
    r = history(client, **params)
    assert r.status_code == 400 and r.get_json()["error"] == "VALIDATION_ERROR"


def test_unknown_wallet_and_token(client):
    r = history(client, "WAL-NOPE0000")
    assert r.status_code == 404 and r.get_json()["error"] == "WALLET_NOT_FOUND"
    assert client.get(f"/api/v1/wallets/{ALEX}/transactions").status_code == 401


# ---------- reset script for the demo ----------

def test_reset_demo_gives_fresh_balances(busy_alex):
    import reset_demo
    busy_alex.post("/api/v1/wallets", headers=AUTH, json={"customerId": "CUS-DEMO0003", "currency": "EUR"})
    reset_demo.reset()
    assert busy_alex.get(f"/api/v1/wallets/{ALEX}", headers=AUTH).get_json()["balance"]["amount"] == "250.00"
    assert busy_alex.get(f"/api/v1/wallets/{MAYA}", headers=AUTH).get_json()["balance"]["amount"] == "40.00"
    assert history(busy_alex).get_json()["totalItems"] == 1
    # Ben has no wallet again, and the Week 5 accounts are back too
    conn = db.get_connection()
    assert conn.execute("SELECT COUNT(*) FROM wallets").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0] == 0
    conn.close()
    assert busy_alex.get("/api/v1/accounts/ACC-DEMO0001", headers=AUTH).get_json()["balance"]["amount"] == "5000.00"
    assert "WAL-DEMO0001" in reset_demo.summary()
