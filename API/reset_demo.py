"""Reset the demo data, so every demo run and every screenshot starts the same.

Run:   python reset_demo.py

All tables are emptied and made again with the demo data from database.py:
Alex (WAL-DEMO0001, 250.00 EUR), Maya (WAL-DEMO0002, 40.00 EUR), Ben (no wallet)
and the two Week 5 demo accounts. The server can keep running while you do this.

Use FINNOVA_DB=... to reset another database file, the same as for app.py,
or DATABASE_URL=postgresql://... to reset the cloud database.
"""

import database as db
import gateway


def reset():
    conn = db.get_connection()
    tables = db.table_names(conn)
    # drop instead of delete, so an old database also gets the newest table layout
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("BEGIN IMMEDIATE")
    cascade = " CASCADE" if db.using_postgres() else ""   # PostgreSQL checks foreign keys on DROP
    for table in tables:
        conn.execute(f'DROP TABLE IF EXISTS "{table}"{cascade}')
    conn.execute("COMMIT")
    conn.close()

    db.init_db()
    gateway.init_db()


def summary():
    conn = db.get_connection()
    rows = conn.execute("""SELECT w.wallet_id, c.first_name || ' ' || c.last_name AS name, w.balance_cents, w.currency
                           FROM wallets w JOIN customers c ON c.customer_id = w.customer_id ORDER BY w.wallet_id""")
    lines = [f"  {r['wallet_id']}  {r['name']:<12} {r['balance_cents'] / 100:>8.2f} {r['currency']}" for r in rows]
    conn.close()
    return "\n".join(lines)


if __name__ == "__main__":
    reset()
    where = "the PostgreSQL database (DATABASE_URL)" if db.using_postgres() else db.DB_PATH
    print(f"Demo data reset in {where}\n{summary()}")
