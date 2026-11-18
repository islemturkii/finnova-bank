"""Tests for the cloud setup: health check and the production configuration."""

import pytest

import app as finnova
import chain
import database as db
import gateway
import qr


@pytest.fixture
def client(tmp_path):
    db.DB_PATH = str(tmp_path / "test.db")
    finnova.setup_database()
    finnova.app.config["TESTING"] = True
    return finnova.app.test_client()


def test_health_is_public_and_checks_the_database(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "UP"
    assert body["database"]["status"] == "UP"
    assert body["database"]["engine"] == ("postgresql" if db.using_postgres() else "sqlite")


def test_development_allows_the_demo_values(monkeypatch):
    monkeypatch.setattr(finnova, "ENVIRONMENT", "development")
    finnova.check_production_config()


def test_production_refuses_the_demo_secrets(monkeypatch):
    monkeypatch.setattr(finnova, "ENVIRONMENT", "production")
    monkeypatch.setattr(db, "DATABASE_URL", None)
    with pytest.raises(RuntimeError) as e:
        finnova.check_production_config()
    for name in ("DATABASE_URL", "FINNOVA_TOKEN", "FINNOVA_QR_SECRET", "MOCK_GATEWAY_SECRET"):
        assert name in str(e.value)


def test_production_starts_with_its_own_secrets(monkeypatch):
    monkeypatch.setattr(finnova, "ENVIRONMENT", "production")
    monkeypatch.setattr(db, "DATABASE_URL", "postgresql://user:pw@db.example/finnova")
    monkeypatch.setattr(finnova, "API_TOKEN", "prod-token")
    monkeypatch.setattr(qr, "QR_SECRET", "prod-qr")
    monkeypatch.setattr(gateway, "MOCK_WEBHOOK_SECRET", "prod-mock")
    monkeypatch.setattr(finnova, "CHAIN", None)   # the blockchain link is off in production
    finnova.check_production_config()


def test_production_refuses_the_ganache_operator_key(monkeypatch):
    monkeypatch.setattr(finnova, "ENVIRONMENT", "production")
    monkeypatch.setattr(db, "DATABASE_URL", "postgresql://user:pw@db.example/finnova")
    monkeypatch.setattr(finnova, "API_TOKEN", "prod-token")
    monkeypatch.setattr(qr, "QR_SECRET", "prod-qr")
    monkeypatch.setattr(gateway, "MOCK_WEBHOOK_SECRET", "prod-mock")
    monkeypatch.setattr(finnova, "CHAIN", chain.FakeChain())
    with pytest.raises(RuntimeError, match="FINNOVA_CHAIN_OPERATOR_KEY"):
        finnova.check_production_config()


def test_postgres_translation():
    assert db.to_postgres("SELECT * FROM t WHERE a = ? AND b LIKE ?") == "SELECT * FROM t WHERE a = %s AND b LIKE %s"
    assert db.to_postgres("SELECT ? ORDER BY rowid DESC") == "SELECT %s ORDER BY seq DESC"
    assert db.to_postgres("INSERT OR IGNORE INTO c VALUES (?)") == "INSERT INTO c VALUES (%s) ON CONFLICT DO NOTHING"
    assert db.to_postgres("VALUES (:a, :b)", True, True) == "VALUES (%(a)s, %(b)s)"
    assert "pg_advisory_xact_lock" in db.to_postgres("BEGIN IMMEDIATE")
    assert db.to_postgres("PRAGMA foreign_keys = ON") is None
