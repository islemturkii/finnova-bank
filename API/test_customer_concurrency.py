"""Concurrent customer registration regression tests."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import app as finnova
import database as db
from test_api import AUTH, new_customer


@pytest.fixture
def client(tmp_path):
    db.DB_PATH = str(tmp_path / "concurrent.db")
    db.init_db()
    finnova.app.config["TESTING"] = True
    return finnova.app.test_client()


def run_concurrent_registrations(emails):
    barrier = Barrier(len(emails))

    def register(email):
        with finnova.app.test_client() as client:
            barrier.wait(timeout=30)
            response = client.post(
                "/api/v1/customers",
                json=new_customer(email),
                headers=AUTH,
            )
            return response.status_code, response.get_json()

    with ThreadPoolExecutor(max_workers=len(emails)) as executor:
        futures = [
            executor.submit(register, email)
            for email in emails
        ]
        return [f.result(timeout=60) for f in futures]


def test_same_email_concurrent_registration(client):
    email = "concurrent-test@example.com"
    results = run_concurrent_registrations([email] * 12)

    assert sum(status == 201 for status, _ in results) == 1

    duplicates = [
        body for status, body in results if status == 409
    ]
    assert len(duplicates) == 11
    assert all(
        body["error"] == "EMAIL_ALREADY_REGISTERED"
        for body in duplicates
    )

    assert all(status in (201, 409) for status, _ in results)

    conn = db.get_connection()
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM customers WHERE email = ?",
            (email,),
        ).fetchone()[0]
        assert count == 1
    finally:
        conn.close()


def test_different_emails_concurrent_registration(client):
    emails = [
        f"concurrent-{i}@example.com" for i in range(12)
    ]
    results = run_concurrent_registrations(emails)

    assert all(status == 201 for status, _ in results)
    ids = [body["customerId"] for _, body in results]
    assert len(set(ids)) == 12


def test_unrelated_unique_constraint_is_not_email_conflict(
    client, monkeypatch
):
    """A customer ID collision must not be reported as an email conflict."""
    email = "unrelated-constraint@example.com"

    # Force a primary-key collision with an existing demo customer.
    monkeypatch.setattr(
        finnova, "new_id", lambda prefix: db.DEMO_CUSTOMER_ID
    )
    monkeypatch.setitem(
        finnova.app.config, "PROPAGATE_EXCEPTIONS", False
    )

    response = client.post(
        "/api/v1/customers",
        json=new_customer(email),
        headers=AUTH,
    )

    assert response.status_code == 500
    assert response.get_json()["error"] == "INTERNAL_ERROR"

    # The rejected registration must not leave a customer behind.
    conn = db.get_connection()
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM customers WHERE email = ?",
            (email,),
        ).fetchone()[0]
        assert count == 0
    finally:
        conn.close()
