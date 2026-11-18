"""Regression tests for Issue #6."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import app as finnova
import database as db
from test_api import AUTH, new_customer


@pytest.fixture
def client(tmp_path):
    db.DB_PATH = str(tmp_path / "account_concurrency.db")
    db.init_db()
    finnova.app.config["TESTING"] = True
    return finnova.app.test_client()


def test_concurrent_account_creation(client):
    customer_id = db.DEMO_CUSTOMER_ID
    count = 12
    barrier = Barrier(count)

    conn = db.get_connection()
    try:
        before = conn.execute(
            "SELECT COUNT(*) FROM accounts "
            "WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()[0]
    finally:
        conn.close()

    def create_account(number):
        with finnova.app.test_client() as c:
            barrier.wait(timeout=30)
            response = c.post(
                "/api/v1/accounts",
                headers=AUTH,
                json={
                    "customerId": customer_id,
                    "accountType": "CURRENT",
                    "currency": "EUR",
                },
            )
            return response.status_code, response.get_json()

    with ThreadPoolExecutor(max_workers=count) as executor:
        results = list(executor.map(create_account, range(count)))

    assert all(status == 201 for status, _ in results), results

    account_ids = [body["accountId"] for _, body in results]
    ibans = [body["iban"] for _, body in results]

    assert len(set(account_ids)) == count
    assert len(set(ibans)) == count

    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT account_id, iban FROM accounts "
            "WHERE customer_id = ?",
            (customer_id,),
        ).fetchall()

        assert len(rows) == before + count
        assert len({row["account_id"] for row in rows}) == len(rows)
        assert len({row["iban"] for row in rows}) == len(rows)

        status = conn.execute(
            "SELECT status FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()[0]
        assert status == "ACTIVE"
    finally:
        conn.close()


def test_failed_account_creation_rolls_back(client, monkeypatch):
    response = client.post(
        "/api/v1/customers",
        json=new_customer(),
        headers=AUTH,
    )
    assert response.status_code == 201
    customer_id = response.get_json()["customerId"]

    # Force a primary-key collision after the transaction begins.
    original_new_id = finnova.new_id

    def colliding_id(prefix):
        if prefix == "ACC":
            return "ACC-DEMO0001"
        return original_new_id(prefix)

    monkeypatch.setattr(finnova, "new_id", colliding_id)
    monkeypatch.setitem(
        finnova.app.config, "PROPAGATE_EXCEPTIONS", False
    )

    response = client.post(
        "/api/v1/accounts",
        headers=AUTH,
        json={
            "customerId": customer_id,
            "accountType": "CURRENT",
            "currency": "EUR",
        },
    )

    assert response.status_code == 500

    conn = db.get_connection()
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM accounts WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()[0]

        status = conn.execute(
            "SELECT status FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()[0]

        assert count == 0
        assert status == "VERIFIED"
    finally:
        conn.close()
