"""Creates and fills the database.

python -m app.seed             rebuild everything
python -m app.seed --if-empty  do nothing if the data is already there
"""
import argparse
import time
from pathlib import Path

from psycopg import sql
from psycopg.types.json import Json

from .config import settings
from .datagen.generator import generate
from .datagen.scenarios import CASES
from .db import admin_connection

TABLES_SQL = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")

# catalog: safe for agents to read. answer_key: private.
SHARED_SQL = """
CREATE SCHEMA IF NOT EXISTS catalog;
CREATE SCHEMA IF NOT EXISTS answer_key;
CREATE TABLE IF NOT EXISTS catalog.cases (
    case_id text PRIMARY KEY,
    question text NOT NULL,
    scope jsonb NOT NULL,
    before_start date NOT NULL, before_end date NOT NULL,
    after_start date NOT NULL, after_end date NOT NULL
);
CREATE TABLE IF NOT EXISTS answer_key.answers (
    case_id text PRIMARY KEY REFERENCES catalog.cases ON DELETE CASCADE,
    cause_type text NOT NULL,
    cause text NOT NULL,
    evidence text NOT NULL,
    effects jsonb NOT NULL
);
"""


def create_readonly_role(conn) -> None:
    role = sql.Identifier(settings.readonly_user)
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [settings.readonly_user]).fetchone()
    if not exists:
        conn.execute(sql.SQL("CREATE ROLE {}").format(role))
    conn.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(role, sql.Literal(settings.readonly_password)))
    conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role))
    conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '10s'").format(role))
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA catalog TO {}").format(role))
    conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA catalog TO {}").format(role))


def load_case(conn, case) -> int:
    data = generate(case)
    schema, role = sql.Identifier(case.case_id), sql.Identifier(settings.readonly_user)
    conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(schema))
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
    conn.execute(TABLES_SQL)
    for table, rows in data.tables.items():
        with conn.cursor().copy(sql.SQL("COPY {} FROM STDIN").format(sql.Identifier(table))) as copy:
            for row in rows:
                copy.write_row(row)
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema, role))
    conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(schema, role))

    conn.execute("DELETE FROM catalog.cases WHERE case_id = %s", [case.case_id])
    conn.execute("INSERT INTO catalog.cases VALUES (%s, %s, %s, %s, %s, %s, %s)",
                 [case.case_id, case.question, Json(case.scope), *case.before, *case.after])
    effects = [{"role": e.role, "kind": e.kind, "description": e.description, "lost_revenue_inr": lost}
               for e, lost in zip(case.effects, data.lost_revenue)]
    cause = next(e.description for e in case.effects if e.role == "cause")
    conn.execute("INSERT INTO answer_key.answers VALUES (%s, %s, %s, %s, %s)",
                 [case.case_id, case.cause_type, cause, case.evidence, Json(effects)])
    return sum(len(rows) for rows in data.tables.values())


def is_seeded(conn) -> bool:
    if conn.execute("SELECT to_regclass('catalog.cases') AS t").fetchone()["t"] is None:
        return False
    return conn.execute("SELECT count(*) AS n FROM catalog.cases").fetchone()["n"] == len(CASES)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--if-empty", action="store_true")
    args = parser.parse_args()
    with admin_connection() as conn:
        if args.if_empty and is_seeded(conn):
            print("Database already has all cases, skipping the seed.")
            return
        started = time.time()
        conn.execute(SHARED_SQL)
        create_readonly_role(conn)
        conn.commit()
        for case in CASES:
            rows = load_case(conn, case)
            conn.commit()  # each case is saved completely or not at all
            print(f"{case.case_id}: {rows:,} rows")
    with admin_connection() as conn:
        conn.autocommit = True
        conn.execute("ANALYZE")
    print(f"Done in {time.time() - started:.0f}s. {len(CASES)} cases are ready.")


if __name__ == "__main__":
    main()
