
"""Regression checks for Issue #4: PostgreSQL monetary overflow."""

import ast
import sqlite3
import unittest
from pathlib import Path

import database as db


def mock_schema():
    path = Path(__file__).with_name("gateway.py")
    tree = ast.parse(path.read_text(encoding="utf-8"))

    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(
                isinstance(t, ast.Name) and t.id == "MOCK_SCHEMA"
                for t in node.targets
            ):
                return ast.literal_eval(node.value)

    raise AssertionError("MOCK_SCHEMA not found")


class MonetaryBigintTests(unittest.TestCase):

    def test_postgres_migration_covers_all_columns(self):
        main = db.postgres_schema(db.SCHEMA)
        mock = db.postgres_schema(mock_schema())

        self.assertEqual(main.count("ALTER COLUMN"), 12)   # 11 + chain_moves.amount_cents
        self.assertEqual(mock.count("ALTER COLUMN"), 1)

        for sql in (main, mock):
            self.assertIn("data_type = 'integer'", sql)
            self.assertIn("TYPE BIGINT", sql)
            self.assertIn("CREATE TABLE IF NOT EXISTS", sql)

    def test_sqlite_balance_crosses_integer_boundary(self):
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(db.SCHEMA)

            conn.execute(
                "INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "CUS-TEST", "ACTIVE", "Test", "User",
                    "1990-01-01", "HU", "test@example.com",
                    "+36123456789", "Street", "Budapest",
                    "1000", "HU", "PASSPORT", "TEST123",
                    "2030-01-01", "2026-01-01"
                )
            )

            conn.execute(
                "INSERT INTO wallets VALUES (?,?,?,?,?,?,?)",
                (
                    "WAL-TEST", "CUS-TEST", "HUF",
                    0, 40000000, "ACTIVE", "2026-01-01"
                )
            )

            # Simulate 54 balance increments of 400,000 HUF.
            for _ in range(54):
                conn.execute(
                    "UPDATE wallets "
                    "SET balance_cents = balance_cents + ? "
                    "WHERE wallet_id = ?",
                    (40000000, "WAL-TEST")
                )

            balance = conn.execute(
                "SELECT balance_cents FROM wallets "
                "WHERE wallet_id = ?",
                ("WAL-TEST",)
            ).fetchone()[0]

            self.assertEqual(balance, 2160000000)
            self.assertGreater(balance, 2147483647)

            # Existing CHECK constraint must remain active.
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "UPDATE wallets SET balance_cents = -1 "
                    "WHERE wallet_id = ?",
                    ("WAL-TEST",)
                )

            preserved = conn.execute(
                "SELECT balance_cents FROM wallets "
                "WHERE wallet_id = ?",
                ("WAL-TEST",)
            ).fetchone()[0]

            self.assertEqual(preserved, 2160000000)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
