"""Shared test setup.

The tests normally use a new SQLite file per test. When DATABASE_URL is set
(the CI pipeline does this with a PostgreSQL service), the same tests run
against PostgreSQL instead: every table is dropped before each test, so each
test still starts with only the demo data.
"""

import pytest

import database as db


@pytest.fixture(autouse=True)
def empty_postgres():
    if db.using_postgres():
        conn = db.get_connection()
        tables = db.table_names(conn)
        if tables:
            conn.execute("DROP TABLE IF EXISTS " + ", ".join(f'"{t}"' for t in tables) + " CASCADE")
        conn.close()
    yield
