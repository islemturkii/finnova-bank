"""Tests for QR payments. Run with:  pytest -v"""

import io
import uuid

import pytest

import app as finnova
import database as db
import gateway
import qr

AUTH = {"Authorization": "Bearer finnova-demo-token"}
ALEX, MAYA = "WAL-DEMO0001", "WAL-DEMO0002"


@pytest.fixture
def client(tmp_path):
    db.DB_PATH = str(tmp_path / "test.db")
    finnova.setup_database()
    finnova.GATEWAY = gateway.MockGateway()
    finnova.app.config["TESTING"] = True
    return finnova.app.test_client()


@pytest.fixture
def clock(monkeypatch):
    """Lets a test move the QR clock forward."""
    state = {"now": qr.unix_now()}
    monkeypatch.setattr(qr, "unix_now", lambda: state["now"])
    return state


def create(client, wallet_id=MAYA, amount="12.50", currency="EUR", note="Concert ticket"):
    body = {"walletId": wallet_id, "amount": {"amount": amount, "currency": currency}}
    if note is not None:
        body["note"] = note
    return client.post("/api/v1/qr-payments", headers=AUTH, json=body)


def pay(client, code, payer=ALEX, qr_id=None, key=None):
    qr_id = qr_id or code.split("|")[2]
    return client.post(f"/api/v1/qr-payments/{qr_id}/pay",
                       headers={**AUTH, "Idempotency-Key": key or uuid.uuid4().hex},
                       json={"payerWalletId": payer, "qrContent": code})


def balance(client, wallet_id):
    return client.get(f"/api/v1/wallets/{wallet_id}", headers=AUTH).get_json()["balance"]["amount"]


def lines(wallet_id):
    conn = db.get_connection()
    rows = conn.execute("""SELECT type, direction, amount_cents, counterparty, reference, status
                           FROM wallet_transactions WHERE wallet_id = ? AND type LIKE 'QR%' ORDER BY rowid""",
                        (wallet_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def change_field(code, position, value):
    parts = code.split("|")
    parts[position] = value
    return "|".join(parts)


# ---------- creating a QR request ----------

def test_create_qr_request(client, clock):
    r = create(client)
    assert r.status_code == 201
    q = r.get_json()
    assert q["qrId"].startswith("QR-")
    assert r.headers["Location"] == f"/api/v1/qr-payments/{q['qrId']}"
    assert q["receiver"] == {"walletId": MAYA, "name": "Maya Kovacs"}
    assert q["amount"] == {"amount": "12.50", "currency": "EUR"}
    assert q["note"] == "Concert ticket"
    assert q["status"] == "PENDING"
    assert q["secondsLeft"] == 600
    assert q["paidBy"] is None and q["paidAt"] is None
    assert q["qrImage"].startswith("data:image/png;base64,")

    # the content follows Wallet/docs/qr-format.md
    parts = q["qrContent"].split("|")
    assert parts[:6] == ["FNQR", "1", q["qrId"], MAYA, "12.50", "EUR"]
    assert int(parts[6]) == clock["now"] + 600
    assert len(parts[7]) == 32


def test_create_qr_rules(client):
    assert create(client, note=None).get_json()["note"] == "QR payment"
    r = create(client, wallet_id="WAL-NOPE0000")
    assert r.status_code == 404 and r.get_json()["error"] == "WALLET_NOT_FOUND"
    r = create(client, currency="HUF")
    assert r.status_code == 422 and r.get_json()["error"] == "CURRENCY_MISMATCH"
    assert create(client, amount="0.00").status_code == 400
    assert client.post("/api/v1/qr-payments", headers=AUTH, json={}).status_code == 400
    assert client.post("/api/v1/qr-payments", json={}).status_code == 401


def test_qr_png_can_be_scanned(client):
    q = create(client).get_json()
    r = client.get(f"/api/v1/qr-payments/{q['qrId']}/qr.png", headers=AUTH)
    assert r.status_code == 200 and r.mimetype == "image/png"
    assert r.data[:8] == b"\x89PNG\r\n\x1a\n"
    # a real picture, big enough to scan from a laptop screen
    from PIL import Image
    image = Image.open(io.BytesIO(r.data))
    assert image.size[0] > 200


def test_get_unknown_qr(client):
    r = client.get("/api/v1/qr-payments/QR-NOPE", headers=AUTH)
    assert r.status_code == 404 and r.get_json()["error"] == "QR_NOT_FOUND"


# ---------- paying ----------

def test_pay_qr_moves_the_money_and_closes_the_code(client):
    q = create(client).get_json()
    r = pay(client, q["qrContent"])
    assert r.status_code == 201
    p = r.get_json()
    assert p["status"] == "COMPLETED" and p["rejectionReason"] is None
    assert p["qrId"] == q["qrId"]
    assert p["from"] == {"walletId": ALEX, "name": "Alex Demo"}
    assert p["to"] == {"walletId": MAYA, "name": "Maya Kovacs"}
    assert p["amount"] == {"amount": "12.50", "currency": "EUR"}

    assert balance(client, ALEX) == "237.50" and balance(client, MAYA) == "52.50"
    assert lines(ALEX) == [{"type": "QR_PAY", "direction": "DEBIT", "amount_cents": 1250,
                            "counterparty": "Maya Kovacs", "reference": "Concert ticket", "status": "COMPLETED"}]
    assert lines(MAYA) == [{"type": "QR_RECEIVE", "direction": "CREDIT", "amount_cents": 1250,
                            "counterparty": "Alex Demo", "reference": "Concert ticket", "status": "COMPLETED"}]

    # the receiver's page sees PAID, and the code is not shown any more
    s = client.get(f"/api/v1/qr-payments/{q['qrId']}", headers=AUTH).get_json()
    assert s["status"] == "PAID"
    assert s["paidBy"] == {"walletId": ALEX, "name": "Alex Demo"} and s["paidAt"]
    assert s["qrContent"] is None and s["qrImage"] is None


def test_qr_can_only_be_paid_once(client):
    q = create(client).get_json()
    assert pay(client, q["qrContent"]).status_code == 201
    r = pay(client, q["qrContent"])
    assert r.status_code == 409 and r.get_json()["error"] == "QR_ALREADY_PAID"
    # also not by somebody else
    ben = client.post("/api/v1/wallets", headers=AUTH, json={"customerId": "CUS-DEMO0003", "currency": "EUR"})
    r = pay(client, q["qrContent"], payer=ben.get_json()["walletId"])
    assert r.status_code == 409 and r.get_json()["error"] == "QR_ALREADY_PAID"
    assert balance(client, ALEX) == "237.50" and balance(client, MAYA) == "52.50"


def test_expired_qr_is_refused(client, clock):
    q = create(client).get_json()
    clock["now"] += 599
    assert client.get(f"/api/v1/qr-payments/{q['qrId']}", headers=AUTH).get_json()["secondsLeft"] == 1
    clock["now"] += 1
    r = pay(client, q["qrContent"])
    assert r.status_code == 409 and r.get_json()["error"] == "QR_EXPIRED"
    s = client.get(f"/api/v1/qr-payments/{q['qrId']}", headers=AUTH).get_json()
    assert s["status"] == "EXPIRED" and s["secondsLeft"] == 0 and s["qrContent"] is None
    assert balance(client, ALEX) == "250.00"
    # the expiry is written to the database too
    conn = db.get_connection()
    assert conn.execute("SELECT status FROM qr_requests WHERE qr_id = ?", (q["qrId"],)).fetchone()[0] == "EXPIRED"
    conn.close()


@pytest.mark.parametrize("position, value", [(4, "1.00"), (3, "WAL-DEMO0001"), (6, "9999999999"), (5, "HUF")])
def test_changed_qr_code_is_refused(client, position, value):
    q = create(client).get_json()
    tampered = change_field(q["qrContent"], position, value)
    r = pay(client, tampered)
    assert r.status_code == 422 and r.get_json()["error"] == "INVALID_QR_SIGNATURE"
    assert balance(client, ALEX) == "250.00"


def test_made_up_signature_is_refused(client):
    q = create(client).get_json()
    r = pay(client, change_field(q["qrContent"], 7, "0" * 32))
    assert r.status_code == 422 and r.get_json()["error"] == "INVALID_QR_SIGNATURE"


@pytest.mark.parametrize("text", ["hello", "BCD|002|1|SCT", "FNQR|2|QR-1|WAL-1|1.00|EUR|1|abc", ""])
def test_not_our_qr_code(client, text):
    r = pay(client, text, qr_id="QR-ANY")
    assert r.status_code == 422 and r.get_json()["error"] == "INVALID_QR"


def test_code_for_another_request_is_refused(client):
    first = create(client).get_json()
    second = create(client).get_json()
    r = pay(client, first["qrContent"], qr_id=second["qrId"])
    assert r.status_code == 422 and r.get_json()["error"] == "INVALID_QR"


def test_cannot_pay_own_qr(client):
    q = create(client).get_json()
    r = pay(client, q["qrContent"], payer=MAYA)
    assert r.status_code == 422 and r.get_json()["error"] == "SAME_WALLET"


def test_not_enough_money_is_rejected_and_code_stays_open(client):
    q = create(client, wallet_id=ALEX, amount="45.00").get_json()
    r = pay(client, q["qrContent"], payer=MAYA)
    assert r.status_code == 201
    p = r.get_json()
    assert p["status"] == "REJECTED" and p["rejectionReason"] == "INSUFFICIENT_FUNDS"
    assert balance(client, MAYA) == "40.00" and balance(client, ALEX) == "250.00"
    assert [l["status"] for l in lines(MAYA)] == ["REJECTED"] and lines(ALEX) == []
    # still PENDING: after Maya gets money she can pay it
    assert client.get(f"/api/v1/qr-payments/{q['qrId']}", headers=AUTH).get_json()["status"] == "PENDING"
    client.post("/api/v1/transfers", headers={**AUTH, "Idempotency-Key": uuid.uuid4().hex},
                json={"fromWalletId": ALEX, "to": MAYA, "amount": {"amount": "10.00", "currency": "EUR"}})
    assert pay(client, q["qrContent"], payer=MAYA).get_json()["status"] == "COMPLETED"
    assert balance(client, MAYA) == "5.00"


def test_qr_payment_counts_for_daily_limit(client):
    conn = db.get_connection()
    conn.execute("UPDATE wallets SET daily_limit_cents = 2000 WHERE wallet_id = ?", (ALEX,))
    conn.close()
    assert pay(client, create(client).get_json()["qrContent"]).get_json()["status"] == "COMPLETED"
    p = pay(client, create(client).get_json()["qrContent"]).get_json()
    assert p["status"] == "REJECTED" and p["rejectionReason"] == "DAILY_LIMIT_EXCEEDED"


def test_frozen_payer(client):
    q = create(client).get_json()
    conn = db.get_connection()
    conn.execute("UPDATE wallets SET status = 'FROZEN' WHERE wallet_id = ?", (ALEX,))
    conn.close()
    r = pay(client, q["qrContent"])
    assert r.status_code == 409 and r.get_json()["error"] == "WALLET_FROZEN"


def test_pay_validation(client):
    q = create(client).get_json()
    url = f"/api/v1/qr-payments/{q['qrId']}/pay"
    assert client.post(url, headers=AUTH, json={"payerWalletId": ALEX, "qrContent": q["qrContent"]}).status_code == 400
    headers = {**AUTH, "Idempotency-Key": uuid.uuid4().hex}
    assert client.post(url, headers=headers, json={"qrContent": q["qrContent"]}).status_code == 400
    assert client.post(url, headers=headers, json={"payerWalletId": ALEX}).status_code == 400
    r = pay(client, q["qrContent"], payer="WAL-NOPE0000")
    assert r.status_code == 404 and r.get_json()["error"] == "WALLET_NOT_FOUND"


# ---------- idempotency ----------

def test_retry_with_same_key_gets_the_first_result(client):
    q = create(client).get_json()
    first = pay(client, q["qrContent"], key="key-qr-pay-0001")
    again = pay(client, q["qrContent"], key="key-qr-pay-0001")
    assert first.status_code == 201 and again.status_code == 200
    assert again.get_json() == first.get_json()
    assert balance(client, ALEX) == "237.50"


def test_same_key_for_another_qr_is_refused(client):
    a = create(client).get_json()
    b = create(client).get_json()
    pay(client, a["qrContent"], key="key-qr-pay-0002")
    r = pay(client, b["qrContent"], key="key-qr-pay-0002")
    assert r.status_code == 409 and r.get_json()["error"] == "IDEMPOTENCY_KEY_REUSED"


# ---------- verify (payer's page) and cancel (receiver's page) ----------

def test_verify_shows_who_gets_the_money(client):
    q = create(client).get_json()
    r = client.post("/api/v1/qr-payments/verify", headers=AUTH, json={"qrContent": q["qrContent"]})
    assert r.status_code == 200
    v = r.get_json()
    assert v["receiver"]["name"] == "Maya Kovacs" and v["amount"]["amount"] == "12.50" and v["note"] == "Concert ticket"
    # spaces or a new line from copy and paste do not matter
    assert client.post("/api/v1/qr-payments/verify", headers=AUTH,
                       json={"qrContent": "  " + q["qrContent"] + "\n"}).status_code == 200


def test_verify_refuses_bad_codes(client, clock):
    q = create(client).get_json()
    r = client.post("/api/v1/qr-payments/verify", headers=AUTH,
                    json={"qrContent": change_field(q["qrContent"], 4, "0.01")})
    assert r.status_code == 422 and r.get_json()["error"] == "INVALID_QR_SIGNATURE"
    assert client.post("/api/v1/qr-payments/verify", headers=AUTH, json={}).status_code == 400
    clock["now"] += 600
    r = client.post("/api/v1/qr-payments/verify", headers=AUTH, json={"qrContent": q["qrContent"]})
    assert r.status_code == 409 and r.get_json()["error"] == "QR_EXPIRED"


def test_cancel_qr(client):
    q = create(client).get_json()
    r = client.post(f"/api/v1/qr-payments/{q['qrId']}/cancel", headers=AUTH)
    assert r.status_code == 200 and r.get_json()["status"] == "CANCELLED"
    r = pay(client, q["qrContent"])
    assert r.status_code == 409 and r.get_json()["error"] == "QR_CANCELLED"
    assert client.post(f"/api/v1/qr-payments/{q['qrId']}/cancel", headers=AUTH).status_code == 409
    assert client.get(f"/api/v1/qr-payments/{q['qrId']}/qr.png", headers=AUTH).status_code == 409


def test_paid_qr_cannot_be_cancelled(client):
    q = create(client).get_json()
    pay(client, q["qrContent"])
    r = client.post(f"/api/v1/qr-payments/{q['qrId']}/cancel", headers=AUTH)
    assert r.status_code == 409 and r.get_json()["error"] == "QR_ALREADY_PAID"


# ---------- the signature itself ----------

def test_signature_depends_on_the_secret(monkeypatch):
    code = qr.build("QR-TEST0001", MAYA, "1.00", "EUR", 1792405860)
    assert qr.parse(code)["amount"] == "1.00"
    monkeypatch.setattr(qr, "QR_SECRET", "another-secret")
    with pytest.raises(qr.InvalidQR):
        qr.parse(code)
