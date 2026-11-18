"""Tests for the link between the wallet and the blockchain. Run with:  pytest -v test_chain.py

The tests use chain.FakeChain, so no Ganache is needed. The last test runs
against a real Ganache node if one is running on 127.0.0.1:8545 with the
FinNova Bank contract deployed (cd Blockchain/dapp && npm run chain, npm run deploy),
otherwise it is skipped.
"""

import uuid

import pytest
from eth_account import Account
from eth_account.messages import encode_defunct

import app as finnova
import chain
import database as db
import gateway

AUTH = {"Authorization": "Bearer finnova-demo-token"}
WALLET = "WAL-DEMO0001"
# Ganache accounts 0 and 1 (public test keys)
ALEX = Account.from_key("0x4f3edf983ac636a65a842ce7c78d9aa706d3b113bce9c46f30d7d21715b23b1d")
MAYA = Account.from_key("0x6cbed15c793ce57650b9877cf6fa156fbef513c4e6134f022a85b1ffdd59b2a1")
ETH = 10 ** 18


@pytest.fixture
def fake():
    return chain.FakeChain()


@pytest.fixture
def client(tmp_path, fake, monkeypatch):
    db.DB_PATH = str(tmp_path / "test.db")
    finnova.setup_database()
    finnova.GATEWAY = gateway.MockGateway()
    monkeypatch.setattr(finnova, "CHAIN", fake)
    finnova.app.config["TESTING"] = True
    return finnova.app.test_client()


def sign(account, message):
    return account.sign_message(encode_defunct(text=message)).signature.to_0x_hex()


def link(client, account=ALEX, wallet_id=WALLET):
    challenge = client.post(f"/api/v1/wallets/{wallet_id}/chain-link/challenge", headers=AUTH,
                            json={"address": account.address})
    assert challenge.status_code == 201, challenge.get_json()
    message = challenge.get_json()["message"]
    return client.post(f"/api/v1/wallets/{wallet_id}/chain-link", headers=AUTH,
                       json={"address": account.address, "signature": sign(account, message)})


def balance(client, wallet_id=WALLET):
    return client.get(f"/api/v1/wallets/{wallet_id}", headers=AUTH).get_json()["balance"]["amount"]


def withdraw(client, amount="20.00", key=None, wallet_id=WALLET):
    headers = {**AUTH, "Idempotency-Key": key or str(uuid.uuid4())}
    return client.post(f"/api/v1/wallets/{wallet_id}/chain/withdraw", headers=headers,
                       json={"amount": {"amount": amount, "currency": "EUR"}})


def deposit(client, tx_hash, wallet_id=WALLET):
    return client.post(f"/api/v1/wallets/{wallet_id}/chain/deposit", headers=AUTH, json={"txHash": tx_hash})


def history_types(client, wallet_id=WALLET):
    items = client.get(f"/api/v1/wallets/{wallet_id}/transactions", headers=AUTH).get_json()["items"]
    return [(i["type"], i["status"], i["amount"]["amount"]) for i in items]


# --- amounts -----------------------------------------------------------------

def test_conversion_at_the_demo_rate():
    rate = chain.rate_from_env()   # 2000 EUR per ETH
    assert chain.cents_to_wei(2000, rate) == ETH // 100            # 20.00 EUR = 0.01 ETH
    assert chain.wei_to_cents(ETH // 100, rate) == 2000
    assert chain.wei_to_cents(12345678901234567, rate) == 2469     # 24.69..., rounded down
    assert chain.format_eth(ETH // 100) == "0.01"
    assert chain.format_eth(5 * ETH) == "5.0"
    assert chain.parse_eth("0.0015") == 1_500_000_000_000_000
    for bad in ("0", "-1", "abc", "1e-30"):
        with pytest.raises(ValueError):
            chain.parse_eth(bad)


# --- linking -----------------------------------------------------------------

def test_config_shows_the_contract_and_the_operator(client, fake):
    body = client.get("/api/v1/chain/config", headers=AUTH).get_json()
    assert body["enabled"] and body["available"]
    assert body["contract"] == fake.contract and body["operator"] == fake.operator
    assert body["rate"] == {"currency": "EUR", "perEth": "2000.00"}


def test_link_with_a_signature(client):
    response = link(client)
    assert response.status_code == 200
    assert response.get_json()["address"] == ALEX.address
    state = client.get(f"/api/v1/wallets/{WALLET}/chain", headers=AUTH).get_json()
    assert state["linked"] and state["address"] == ALEX.address
    assert state["onChainBalance"]["eth"] == "0.0"


def test_link_signed_by_another_key_is_refused(client):
    challenge = client.post(f"/api/v1/wallets/{WALLET}/chain-link/challenge", headers=AUTH,
                            json={"address": ALEX.address}).get_json()
    response = client.post(f"/api/v1/wallets/{WALLET}/chain-link", headers=AUTH,
                           json={"address": ALEX.address, "signature": sign(MAYA, challenge["message"])})
    assert response.status_code == 422
    assert response.get_json()["error"] == "INVALID_SIGNATURE"
    assert not client.get(f"/api/v1/wallets/{WALLET}/chain", headers=AUTH).get_json()["linked"]


def test_a_challenge_can_only_be_used_once(client):
    challenge = client.post(f"/api/v1/wallets/{WALLET}/chain-link/challenge", headers=AUTH,
                            json={"address": ALEX.address}).get_json()
    body = {"address": ALEX.address, "signature": sign(ALEX, challenge["message"])}
    assert client.post(f"/api/v1/wallets/{WALLET}/chain-link", headers=AUTH, json=body).status_code == 200
    again = client.post(f"/api/v1/wallets/{WALLET}/chain-link", headers=AUTH, json=body)
    assert again.status_code == 409 and again.get_json()["error"] == "NO_CHALLENGE"


def test_an_address_can_only_be_linked_to_one_wallet(client):
    assert link(client).status_code == 200
    response = client.post("/api/v1/wallets/WAL-DEMO0002/chain-link/challenge", headers=AUTH,
                           json={"address": ALEX.address})
    assert response.status_code == 409 and response.get_json()["error"] == "ADDRESS_ALREADY_LINKED"


def test_bad_address_and_unlink(client):
    response = client.post(f"/api/v1/wallets/{WALLET}/chain-link/challenge", headers=AUTH, json={"address": "0x12"})
    assert response.status_code == 400
    assert link(client).status_code == 200
    assert client.delete(f"/api/v1/wallets/{WALLET}/chain-link", headers=AUTH).status_code == 204
    assert client.delete(f"/api/v1/wallets/{WALLET}/chain-link", headers=AUTH).status_code == 404


# --- wallet -> blockchain ----------------------------------------------------

def test_withdraw_needs_a_link(client):
    response = withdraw(client)
    assert response.status_code == 409 and response.get_json()["error"] == "NOT_LINKED"
    assert balance(client) == "250.00"


def test_withdraw_sends_eth_and_debits_the_wallet(client, fake):
    link(client)
    response = withdraw(client, "20.00")
    assert response.status_code == 201
    move = response.get_json()
    assert move["status"] == "COMPLETED" and move["eth"] == "0.01" and move["txHash"]
    assert balance(client) == "230.00"
    assert fake.balance_of(ALEX.address) == ETH // 100
    assert history_types(client)[0] == ("CHAIN_OUT", "COMPLETED", "20.00")


def test_withdraw_is_idempotent(client, fake):
    link(client)
    first = withdraw(client, "20.00", key="same-key-123")
    second = withdraw(client, "20.00", key="same-key-123")
    assert second.status_code == 200 and second.get_json()["moveId"] == first.get_json()["moveId"]
    assert balance(client) == "230.00" and len(fake.transfers) == 1
    other = withdraw(client, "30.00", key="same-key-123")
    assert other.status_code == 409


def test_withdraw_over_the_balance_is_rejected(client, fake):
    link(client)
    response = withdraw(client, "300.00")
    assert response.status_code == 201
    assert response.get_json()["status"] == "REJECTED"
    assert response.get_json()["failureReason"] == "INSUFFICIENT_FUNDS"
    assert balance(client) == "250.00" and fake.transfers == []
    assert history_types(client)[0] == ("CHAIN_OUT", "REJECTED", "300.00")


def test_failed_chain_transaction_gives_the_money_back(client, fake):
    link(client)
    fake.fail_next_send = True
    response = withdraw(client, "20.00")
    assert response.status_code == 502 and response.get_json()["error"] == "OPERATOR_TX_FAILED"
    assert balance(client) == "250.00"
    assert history_types(client)[0] == ("CHAIN_OUT", "FAILED", "20.00")


def test_chain_down_nothing_is_booked(client, fake):
    link(client)
    fake.available = False
    response = withdraw(client, "20.00")
    assert response.status_code == 503 and response.get_json()["error"] == "CHAIN_UNAVAILABLE"
    assert balance(client) == "250.00"
    state = client.get(f"/api/v1/wallets/{WALLET}/chain", headers=AUTH).get_json()
    assert state["linked"] and not state["chainAvailable"] and state["moves"] == []


def test_switched_off(client, monkeypatch):
    monkeypatch.setattr(finnova, "CHAIN", None)
    link(client)
    response = withdraw(client)
    assert response.status_code == 503 and response.get_json()["error"] == "CHAIN_DISABLED"
    assert client.get("/api/v1/chain/config", headers=AUTH).get_json()["enabled"] is False


# --- blockchain -> wallet ----------------------------------------------------

def test_deposit_credits_the_wallet_once(client, fake):
    link(client)
    tx = fake.pay(ALEX.address, ETH // 100)            # the customer sends 0.01 ETH with MetaMask
    state = client.get(f"/api/v1/wallets/{WALLET}/chain", headers=AUTH).get_json()
    assert [u["txHash"] for u in state["uncredited"]] == [tx]

    response = deposit(client, tx)
    assert response.status_code == 201
    assert response.get_json()["amount"] == {"amount": "20.00", "currency": "EUR"}
    assert balance(client) == "270.00"
    assert history_types(client)[0] == ("CHAIN_IN", "COMPLETED", "20.00")

    again = deposit(client, tx)                         # the same hash again changes nothing
    assert again.status_code == 200 and balance(client) == "270.00"
    assert client.get(f"/api/v1/wallets/{WALLET}/chain", headers=AUTH).get_json()["uncredited"] == []


def test_deposit_from_another_address_is_refused(client, fake):
    link(client)
    tx = fake.pay(MAYA.address, ETH // 100)
    response = deposit(client, tx)
    assert response.status_code == 422 and response.get_json()["error"] == "NOT_YOUR_TRANSFER"
    assert balance(client) == "250.00"


def test_transfer_from_before_the_link_is_not_credited(client, fake):
    tx = fake.pay(ALEX.address, ETH // 100)
    fake.transfers[-1]["timestamp"] -= 3600             # mined an hour before the link
    link(client)
    state = client.get(f"/api/v1/wallets/{WALLET}/chain", headers=AUTH).get_json()
    assert state["uncredited"] == []
    response = deposit(client, tx)
    assert response.status_code == 422 and response.get_json()["error"] == "TRANSFER_BEFORE_LINK"
    assert balance(client) == "250.00"


def test_deposit_must_go_to_the_operator(client, fake):
    link(client)
    tx = fake.pay(ALEX.address, ETH // 100, to=MAYA.address)
    response = deposit(client, tx)
    assert response.status_code == 422 and response.get_json()["error"] == "NOT_A_BANK_TRANSFER"


def test_deposit_of_an_unknown_hash(client):
    link(client)
    assert deposit(client, "0x123").status_code == 400
    response = deposit(client, "0x" + "ab" * 32)
    assert response.status_code == 422 and response.get_json()["error"] == "CHAIN_TX_NOT_FOUND"


def test_one_hash_cannot_be_credited_to_two_wallets(client, fake):
    link(client)
    tx = fake.pay(ALEX.address, ETH // 100)
    assert deposit(client, tx).status_code == 201
    link(client, MAYA, "WAL-DEMO0002")
    response = deposit(client, tx, "WAL-DEMO0002")
    assert response.status_code == 409


@pytest.mark.skipif(db.using_postgres(), reason="SQLite table rebuild (PostgreSQL changes the constraint)")
def test_old_database_gets_the_new_history_types(tmp_path, monkeypatch):
    """A wallet_transactions table from before the blockchain link is changed on start."""
    db.DB_PATH = str(tmp_path / "old.db")
    old_schema = db.SCHEMA.replace(",\n                                         'CHAIN_OUT', 'CHAIN_IN'", "")
    assert old_schema != db.SCHEMA
    # 1. a database as it was before: old CHECK, demo data in it
    with monkeypatch.context() as m:
        m.setattr(db, "SCHEMA", old_schema)
        m.setattr(db, "allow_chain_tx_types", lambda conn: None)
        finnova.setup_database()
    conn = db.get_connection()
    assert "CHAIN_OUT" not in conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'wallet_transactions'").fetchone()[0]
    conn.close()

    # 2. the new version starts: the CHECK is changed and the rows are kept, in order
    finnova.setup_database()
    conn = db.get_connection()
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'wallet_transactions'").fetchone()[0]
    ids = [r[0] for r in conn.execute("SELECT tx_id FROM wallet_transactions ORDER BY rowid")]
    conn.close()
    assert "CHAIN_OUT" in sql
    assert ids == ["WTX-OPEN-0001", "WTX-OPEN-0002"]


# --- a real Ganache node -----------------------------------------------------

def ganache():
    real = chain.LocalChain(chain.DEFAULT_RPC, chain.DEFAULT_CHAIN_ID)
    try:
        real.info()
    except chain.ChainUnavailable:
        return None
    return real


def test_round_trip_on_ganache(client, monkeypatch):
    real = ganache()
    if real is None:
        pytest.skip("Ganache with the FinNova Bank contract is not running")
    monkeypatch.setattr(finnova, "CHAIN", real)
    from web3 import Web3
    w3 = Web3(Web3.HTTPProvider(chain.DEFAULT_RPC))
    # a new customer address for every run, with 1 ETH for gas from Ganache account 8,
    # so the demo accounts A, B and C are not touched
    customer = Account.create()
    funding = w3.eth.send_transaction({"from": w3.eth.accounts[8], "to": customer.address, "value": ETH})
    w3.eth.wait_for_transaction_receipt(funding)

    link(client, customer)
    move = withdraw(client, "20.00").get_json()
    assert move["status"] == "COMPLETED"
    assert real.balance_of(customer.address) == ETH // 100

    # the customer sends 0.005 ETH back to the operator (what MetaMask does in the app)
    bank = w3.eth.contract(address=real.contract_address(), abi=chain.BANK_ABI)
    tx = bank.functions.transfer(real.operator, ETH // 200).build_transaction(
        {"from": customer.address, "nonce": w3.eth.get_transaction_count(customer.address), "chainId": 1337})
    tx_hash = w3.eth.send_raw_transaction(customer.sign_transaction(tx).raw_transaction)
    w3.eth.wait_for_transaction_receipt(tx_hash)

    response = deposit(client, tx_hash.to_0x_hex())
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["amount"]["amount"] == "10.00"
    assert balance(client) == "240.00"
    assert real.balance_of(customer.address) == ETH // 200
