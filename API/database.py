"""Database: tables and demo data.

Locally and in the tests this is a SQLite file (FINNOVA_DB). In the cloud
DATABASE_URL points to a PostgreSQL database (Neon), see PostgresConnection
below: the same SQL runs on both, so app.py does not know which one it uses.

One table per aggregate (customers, accounts, payments) plus ledger_entries,
which belong to the Account aggregate. Money is stored in cents (INTEGER).

The Wallet context adds wallets, wallet_transactions, transfers (P2P),
qr_requests and qr_payments (QR payment), gateway_payments (our side of a card top-up) and gateway_events (webhook
events we already booked). chain_links, chain_challenges and chain_moves are
the link to the FinNova Bank smart contract (see chain.py).
The mock card gateway keeps its own table, see gateway.py.
"""

import os
import re
import sqlite3
import threading
from datetime import datetime, timezone
from functools import lru_cache

DB_PATH = os.environ.get("FINNOVA_DB", os.path.join(os.path.dirname(__file__), "finnova.db"))
# postgresql://user:password@host/db?sslmode=require  (cloud). Not set: SQLite.
DATABASE_URL = os.environ.get("DATABASE_URL")

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id      TEXT PRIMARY KEY,
    status           TEXT NOT NULL,
    first_name       TEXT NOT NULL,
    last_name        TEXT NOT NULL,
    date_of_birth    TEXT NOT NULL,
    nationality      TEXT NOT NULL,
    email            TEXT NOT NULL UNIQUE,
    phone_number     TEXT NOT NULL,
    street           TEXT NOT NULL,
    city             TEXT NOT NULL,
    postal_code      TEXT NOT NULL,
    country          TEXT NOT NULL,
    document_type    TEXT NOT NULL,
    document_number  TEXT NOT NULL,
    document_expiry  TEXT NOT NULL,
    registered_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    account_id         TEXT PRIMARY KEY,
    customer_id        TEXT NOT NULL REFERENCES customers(customer_id),
    iban               TEXT NOT NULL UNIQUE,
    account_type       TEXT NOT NULL,
    currency           TEXT NOT NULL,
    balance_cents      BIGINT NOT NULL CHECK (balance_cents >= 0),
    daily_limit_cents  BIGINT NOT NULL,
    opened_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id         TEXT PRIMARY KEY,
    idempotency_key    TEXT NOT NULL UNIQUE,
    request_body       TEXT NOT NULL,
    source_account_id  TEXT NOT NULL REFERENCES accounts(account_id),
    beneficiary_name   TEXT NOT NULL,
    beneficiary_iban   TEXT NOT NULL,
    amount_cents       BIGINT NOT NULL CHECK (amount_cents > 0),
    currency           TEXT NOT NULL,
    reference          TEXT NOT NULL,
    status             TEXT NOT NULL,
    enough_balance     INTEGER NOT NULL,
    within_limit       INTEGER NOT NULL,
    fraud_score        INTEGER NOT NULL,
    rejection_reason   TEXT,
    receipt_id         TEXT,
    settlement_ref     TEXT,
    receipt_issued_at  TEXT,
    created_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ledger_entries (
    entry_id      TEXT PRIMARY KEY,
    account_id    TEXT NOT NULL REFERENCES accounts(account_id),
    payment_id    TEXT REFERENCES payments(payment_id),
    direction     TEXT NOT NULL CHECK (direction IN ('DEBIT', 'CREDIT')),
    amount_cents  BIGINT NOT NULL,
    currency      TEXT NOT NULL,
    reference     TEXT NOT NULL,
    booked_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ledger_account ON ledger_entries(account_id, booked_at);

-- Wallet context

CREATE TABLE IF NOT EXISTS wallets (
    wallet_id          TEXT PRIMARY KEY,
    customer_id        TEXT NOT NULL REFERENCES customers(customer_id),
    currency           TEXT NOT NULL,
    balance_cents      BIGINT NOT NULL CHECK (balance_cents >= 0),
    daily_limit_cents  BIGINT NOT NULL,
    status             TEXT NOT NULL CHECK (status IN ('ACTIVE', 'FROZEN')),
    created_at         TEXT NOT NULL,
    UNIQUE (customer_id, currency)
);

CREATE TABLE IF NOT EXISTS wallet_transactions (
    tx_id         TEXT PRIMARY KEY,
    wallet_id     TEXT NOT NULL REFERENCES wallets(wallet_id),
    type          TEXT NOT NULL CHECK (type IN ('TOPUP', 'P2P_OUT', 'P2P_IN', 'QR_PAY', 'QR_RECEIVE',
                                         'CHAIN_OUT', 'CHAIN_IN')),
    direction     TEXT NOT NULL CHECK (direction IN ('DEBIT', 'CREDIT')),
    amount_cents  BIGINT NOT NULL CHECK (amount_cents > 0),
    currency      TEXT NOT NULL,
    counterparty  TEXT NOT NULL,
    reference     TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('COMPLETED', 'FAILED', 'REJECTED')),
    related_id    TEXT,
    created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_wallet_tx ON wallet_transactions(wallet_id, created_at);

-- P2P transfer between two wallets. A rejected transfer is saved too, with the
-- reason and the risk check result, the same as a Week 5 payment.
CREATE TABLE IF NOT EXISTS transfers (
    transfer_id       TEXT PRIMARY KEY,
    idempotency_key   TEXT NOT NULL UNIQUE,
    request_body      TEXT NOT NULL,
    from_wallet       TEXT NOT NULL REFERENCES wallets(wallet_id),
    to_wallet         TEXT NOT NULL REFERENCES wallets(wallet_id),
    amount_cents      BIGINT NOT NULL CHECK (amount_cents > 0),
    currency          TEXT NOT NULL,
    note              TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('COMPLETED', 'REJECTED')),
    enough_balance    INTEGER NOT NULL,
    within_limit      INTEGER NOT NULL,
    fraud_score       INTEGER NOT NULL,
    rejection_reason  TEXT,
    created_at        TEXT NOT NULL
);

-- QR payment request made by the receiver. The QR code content is signed
-- (see qr.py), valid for 10 minutes and can only be paid once.
CREATE TABLE IF NOT EXISTS qr_requests (
    qr_id            TEXT PRIMARY KEY,
    receiver_wallet  TEXT NOT NULL REFERENCES wallets(wallet_id),
    amount_cents     BIGINT NOT NULL CHECK (amount_cents > 0),
    currency         TEXT NOT NULL,
    note             TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('PENDING', 'PAID', 'EXPIRED', 'CANCELLED')),
    payload          TEXT NOT NULL,
    signature        TEXT NOT NULL,
    expires_unix     INTEGER NOT NULL,
    expires_at       TEXT NOT NULL,
    paid_by          TEXT REFERENCES wallets(wallet_id),
    paid_at          TEXT,
    created_at       TEXT NOT NULL
);

-- One try to pay a QR code. Like a transfer, a try that the risk check rejects
-- is saved with the reason (the QR code then stays PENDING).
CREATE TABLE IF NOT EXISTS qr_payments (
    payment_id        TEXT PRIMARY KEY,
    idempotency_key   TEXT NOT NULL UNIQUE,
    request_body      TEXT NOT NULL,
    qr_id             TEXT NOT NULL REFERENCES qr_requests(qr_id),
    payer_wallet      TEXT NOT NULL REFERENCES wallets(wallet_id),
    amount_cents      BIGINT NOT NULL CHECK (amount_cents > 0),
    currency          TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('COMPLETED', 'REJECTED')),
    enough_balance    INTEGER NOT NULL,
    within_limit      INTEGER NOT NULL,
    fraud_score       INTEGER NOT NULL,
    rejection_reason  TEXT,
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gateway_payments (
    payment_id      TEXT PRIMARY KEY,
    wallet_id       TEXT NOT NULL REFERENCES wallets(wallet_id),
    gateway         TEXT NOT NULL CHECK (gateway IN ('stripe', 'mock')),
    gateway_ref     TEXT NOT NULL,
    amount_cents    BIGINT NOT NULL CHECK (amount_cents > 0),
    currency        TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('CREATED', 'SUCCEEDED', 'FAILED')),
    checkout_url    TEXT NOT NULL,
    card_last4      TEXT,
    failure_reason  TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gateway_events (
    event_id     TEXT PRIMARY KEY,
    payment_id   TEXT NOT NULL,
    received_at  TEXT NOT NULL
);

-- Blockchain link (see chain.py): the Ethereum address the wallet owner proved
-- with a MetaMask signature, the open sign-in challenge, and every move of money
-- between the wallet and the FinNova Bank contract.
CREATE TABLE IF NOT EXISTS chain_links (
    wallet_id   TEXT PRIMARY KEY REFERENCES wallets(wallet_id),
    address     TEXT NOT NULL UNIQUE,
    linked_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chain_challenges (
    wallet_id   TEXT PRIMARY KEY REFERENCES wallets(wallet_id),
    address     TEXT NOT NULL,
    message     TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

-- amount_wei is TEXT: 10 ETH in wei is already too big for BIGINT
CREATE TABLE IF NOT EXISTS chain_moves (
    move_id          TEXT PRIMARY KEY,
    wallet_id        TEXT NOT NULL REFERENCES wallets(wallet_id),
    direction        TEXT NOT NULL CHECK (direction IN ('TO_CHAIN', 'FROM_CHAIN')),
    idempotency_key  TEXT UNIQUE,
    request_body     TEXT,
    amount_cents     BIGINT NOT NULL CHECK (amount_cents > 0),
    currency         TEXT NOT NULL,
    amount_wei       TEXT NOT NULL,
    rate             TEXT NOT NULL,
    address          TEXT NOT NULL,
    tx_hash          TEXT UNIQUE,
    status           TEXT NOT NULL CHECK (status IN ('PENDING', 'COMPLETED', 'FAILED', 'REJECTED')),
    failure_reason   TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
"""

# Demo data so the payment endpoints can be tried in Swagger straight away.
# New accounts start at 0.00 and there is no deposit endpoint in this task.
DEMO_CUSTOMER_ID = "CUS-DEMO0001"
DEMO_ACCOUNTS = [
    # account_id, IBAN (valid checksum), balance in cents
    ("ACC-DEMO0001", "HU94999000100000000000000001", 500000),   # 5000.00 EUR
    ("ACC-DEMO0002", "HU67999000100000000000000002", 5000),     #   50.00 EUR
]


# Wallet demo data: Alex gets a wallet, Maya is the second user for the side by
# side demo, and Ben has no wallet yet, so POST /wallets can be tried in Swagger.
WALLET_DEMO_CUSTOMERS = [
    # customer_id, status, first name, last name, e-mail, phone
    ("CUS-DEMO0002", "ACTIVE", "Maya", "Kovacs", "maya.kovacs@finnova.example", "+36301234567"),
    ("CUS-DEMO0003", "VERIFIED", "Ben", "Nagy", "ben.nagy@finnova.example", "+36709876543"),
]
DEMO_WALLETS = [
    # wallet_id, customer_id, balance in cents
    ("WAL-DEMO0001", "CUS-DEMO0001", 25000),   # 250.00 EUR
    ("WAL-DEMO0002", "CUS-DEMO0002", 4000),    #  40.00 EUR
]
DEMO_WALLET_DAILY_LIMIT_CENTS = 100000         # 1000.00 EUR


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def using_postgres():
    return bool(DATABASE_URL)


def get_connection():
    if using_postgres():
        return PostgresConnection(_pool().getconn())
    # isolation_level=None lets us start transactions ourselves with BEGIN
    conn = sqlite3.connect(DB_PATH, isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def table_names(conn):
    if using_postgres():
        sql = "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
    else:
        sql = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    return [row[0] for row in conn.execute(sql)]


# ---------------------------------------------------------------------------
# PostgreSQL (cloud)
# ---------------------------------------------------------------------------
# The SQL in app.py is written for SQLite. PostgresConnection gives the same
# interface as sqlite3 (execute, executescript, in_transaction, row["name"] and
# row[0]) and changes the few SQLite only parts of a statement:
#   ? and :name           -> %s and %(name)s  (placeholders)
#   BEGIN IMMEDIATE       -> BEGIN + a transaction-wide advisory lock, so two
#                            payments still cannot be booked at the same time
#   INSERT OR IGNORE      -> INSERT ... ON CONFLICT DO NOTHING
#   rowid                 -> seq (an extra BIGSERIAL column, the insert order)
#   PRAGMA                -> nothing (foreign keys are always on in PostgreSQL)

WRITE_LOCK_ID = 4242   # any number, all writers use the same one

# tables whose history is sorted by rowid in SQLite get an extra seq column
SEQ_TABLES = ("ledger_entries", "wallet_transactions", "chain_moves")

_pool_lock = threading.Lock()
_pool_instance = None


def _pool():
    global _pool_instance
    with _pool_lock:
        if _pool_instance is None:
            from psycopg_pool import ConnectionPool
            # a few connections are kept open; check= tests a connection before
            # it is used, because Neon closes idle connections after a while
            _pool_instance = ConnectionPool(
                DATABASE_URL, min_size=1, max_size=int(os.environ.get("DB_POOL_SIZE", "5")),
                kwargs={"autocommit": True, "row_factory": _row_factory},
                check=ConnectionPool.check_connection, open=True)
        return _pool_instance


class Row:
    """Like sqlite3.Row: row["column"], row[0], dict(row) and row.keys()."""

    __slots__ = ("_names", "_values")

    def __init__(self, names, values):
        self._names = names
        self._values = values

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        return self._values[self._names.index(key)]

    def keys(self):
        return list(self._names)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __repr__(self):
        return f"Row({dict(zip(self._names, self._values))})"


def _row_factory(cursor):
    names = [c.name for c in cursor.description] if cursor.description else []
    return lambda values: Row(names, values)


@lru_cache(maxsize=512)
def to_postgres(sql, has_params=True, named=False):
    stripped = sql.strip()
    if stripped.upper().startswith("PRAGMA"):
        return None
    if stripped.upper() == "BEGIN IMMEDIATE":
        return f"BEGIN; SELECT pg_advisory_xact_lock({WRITE_LOCK_ID})"
    if has_params:
        # psycopg uses %s for parameters, so a literal % must be written %%
        sql = sql.replace("%", "%%").replace("?", "%s")
        if named:
            sql = re.sub(r"(?<!:):([A-Za-z_]\w*)", r"%(\1)s", sql)
    sql = re.sub(r"\browid\b", "seq", sql)
    if re.match(r"\s*INSERT OR IGNORE", sql, re.I):
        sql = re.sub(r"INSERT OR IGNORE", "INSERT", sql, count=1, flags=re.I).rstrip().rstrip(";")
        sql += " ON CONFLICT DO NOTHING"
    return sql


def postgres_schema(schema):
    # the SQLite schema is also valid PostgreSQL, only the seq column is added
    extra = "".join(f"\nALTER TABLE {t} ADD COLUMN IF NOT EXISTS seq BIGSERIAL;" for t in SEQ_TABLES
                    if f"CREATE TABLE IF NOT EXISTS {t} " in schema)
    # Widen monetary columns in existing PostgreSQL tables.
    # CREATE TABLE IF NOT EXISTS alone does not update column types.
    migrations = []

    tables = re.findall(
        r"CREATE TABLE IF NOT EXISTS (\w+)\s*\((.*?)\);",
        schema,
        re.S,
    )

    for table, definition in tables:
        columns = re.findall(
            r"^\s*((?:balance|daily_limit|amount)_cents)\s+BIGINT\b",
            definition,
            re.M,
        )

        for column in columns:
            migrations.append(
                f"DO $$ BEGIN "
                f"IF EXISTS ("
                f"SELECT 1 FROM information_schema.columns "
                f"WHERE table_schema = current_schema() "
                f"AND table_name = '{table}' "
                f"AND column_name = '{column}' "
                f"AND data_type = 'integer'"
                f") THEN "
                f"ALTER TABLE {table} "
                f"ALTER COLUMN {column} TYPE BIGINT; "
                f"END IF; END $$;"
            )

    return schema + extra + "\n" + "\n".join(migrations)


class _EmptyCursor:
    def fetchone(self):
        return None

    def fetchall(self):
        return []

    def __iter__(self):
        return iter(())


class PostgresConnection:
    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=()):
        pg_sql = to_postgres(sql, bool(params), isinstance(params, dict))
        if pg_sql is None:
            return _EmptyCursor()
        return self._conn.execute(pg_sql, params) if params else self._conn.execute(pg_sql)

    def executescript(self, script):
        # in one transaction, and one instance at a time (CREATE TABLE IF NOT
        # EXISTS is not safe when two connections run it at the same moment)
        self._conn.execute(f"BEGIN; SELECT pg_advisory_xact_lock({WRITE_LOCK_ID}); "
                           f"{postgres_schema(script)}; COMMIT")

    @property
    def in_transaction(self):
        from psycopg.pq import TransactionStatus
        return self._conn.info.transaction_status != TransactionStatus.IDLE

    def close(self):
        if self._conn is None:
            return
        if self.in_transaction:
            self._conn.execute("ROLLBACK")
        _pool().putconn(self._conn)
        self._conn = None


def init_db():
    conn = get_connection()
    if using_postgres():
        # several cloud instances can start at the same time: one at a time
        # creates the tables and the demo data
        conn.execute(f"SELECT pg_advisory_lock({WRITE_LOCK_ID})")
    conn.executescript(SCHEMA)
    allow_chain_tx_types(conn)

    exists = conn.execute("SELECT 1 FROM customers WHERE customer_id = ?", (DEMO_CUSTOMER_ID,)).fetchone()
    if not exists:
        ts = now()
        conn.execute("BEGIN")
        conn.execute(
            "INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (DEMO_CUSTOMER_ID, "ACTIVE", "Alex", "Demo", "1995-01-01", "HU",
             "alex.demo@finnova.example", "+36300000000", "Egyetem ter 1", "Budapest",
             "1053", "HU", "PASSPORT", "DEMO12345", "2035-01-01", ts))
        for account_id, iban, balance in DEMO_ACCOUNTS:
            conn.execute(
                "INSERT INTO accounts VALUES (?,?,?,?,?,?,?,?)",
                (account_id, DEMO_CUSTOMER_ID, iban, "CURRENT", "EUR", balance, 200000, ts))
            conn.execute(
                "INSERT INTO ledger_entries VALUES (?,?,?,?,?,?,?,?)",
                ("TRX-OPEN-" + account_id[-4:], account_id, None, "CREDIT", balance, "EUR",
                 "Opening deposit (demo data)", ts))
        conn.execute("COMMIT")

    # separate check, so a database from Week 5 also gets the wallet demo data
    if not conn.execute("SELECT 1 FROM wallets WHERE wallet_id = 'WAL-DEMO0001'").fetchone():
        add_wallet_demo_data(conn)
    if using_postgres():
        conn.execute(f"SELECT pg_advisory_unlock({WRITE_LOCK_ID})")
    conn.close()


def allow_chain_tx_types(conn):
    """A database made before the blockchain link has the old list of types in
    the CHECK of wallet_transactions. CREATE TABLE IF NOT EXISTS does not change
    an existing table, so the CHECK is changed here (once)."""
    if using_postgres():
        conn.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'wallet_transactions_type_check' "
            "AND pg_get_constraintdef(oid) NOT LIKE '%CHAIN_OUT%') THEN "
            "ALTER TABLE wallet_transactions DROP CONSTRAINT wallet_transactions_type_check; "
            "ALTER TABLE wallet_transactions ADD CONSTRAINT wallet_transactions_type_check "
            "CHECK (type IN ('TOPUP', 'P2P_OUT', 'P2P_IN', 'QR_PAY', 'QR_RECEIVE', 'CHAIN_OUT', 'CHAIN_IN')); "
            "END IF; END $$")
        return
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'wallet_transactions'"
                       ).fetchone()[0]
    if "CHAIN_OUT" in sql:
        return
    # SQLite cannot change a CHECK: copy the rows into a new table, in the same order
    create = re.search(r"CREATE TABLE IF NOT EXISTS wallet_transactions \(.*?\);", SCHEMA, re.S).group(0)
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(create.replace("wallet_transactions", "wallet_transactions_new", 1))
    conn.execute("INSERT INTO wallet_transactions_new SELECT * FROM wallet_transactions ORDER BY rowid")
    conn.execute("DROP TABLE wallet_transactions")
    conn.execute("ALTER TABLE wallet_transactions_new RENAME TO wallet_transactions")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_wallet_tx ON wallet_transactions(wallet_id, created_at)")
    conn.execute("COMMIT")


def add_wallet_demo_data(conn):
    ts = now()
    conn.execute("BEGIN")
    for customer_id, status, first, last, email, phone in WALLET_DEMO_CUSTOMERS:
        conn.execute(
            "INSERT OR IGNORE INTO customers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (customer_id, status, first, last, "1998-04-17", "HU", email, phone,
             "Pazmany Peter setany 1/A", "Budapest", "1117", "HU", "ID_CARD",
             "DEMO" + customer_id[-4:] + "X", "2035-01-01", ts))
    for wallet_id, customer_id, balance in DEMO_WALLETS:
        conn.execute("INSERT INTO wallets VALUES (?,?,?,?,?,?,?)",
                     (wallet_id, customer_id, "EUR", balance, DEMO_WALLET_DAILY_LIMIT_CENTS, "ACTIVE", ts))
        # the opening balance is a transaction too, so the history adds up to the balance
        conn.execute("INSERT INTO wallet_transactions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     ("WTX-OPEN-" + wallet_id[-4:], wallet_id, "TOPUP", "CREDIT", balance, "EUR",
                      "FinNova Bank", "Opening balance (demo data)", "COMPLETED", None, ts))
    conn.execute("COMMIT")
