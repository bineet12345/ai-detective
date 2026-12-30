"""Runs SQL written by a language model. Never trust it: four separate locks.

1. check_sql: exactly one SELECT, using only this case's tables.
2. The read-only database account: it has no permission to change anything.
3. A time limit of 10 seconds, set on that account.
4. A row limit, so a huge result cannot fill the memory or the prompt.
"""
from dataclasses import dataclass

import psycopg
import sqlglot
from psycopg import sql
from sqlglot import exp

from ..db import readonly_connection

MAX_ROWS = 200
# Functions that read server files, run other SQL, wait, or change settings
BLOCKED_PREFIXES = ("pg_", "lo_", "dblink", "set_config", "current_setting", "query_to_xml", "table_to_xml",
                    "schema_to_xml", "database_to_xml", "cursor_to_xml", "has_", "txid_")


class SQLRejected(ValueError):
    """The query is not allowed. The message goes back to the model."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[dict]
    truncated: bool


def check_sql(query: str, case_id: str, allowed_tables: set[str]) -> str:
    try:
        statements = [s for s in sqlglot.parse(query, read="postgres") if s is not None]
    except sqlglot.errors.SqlglotError as e:
        raise SQLRejected(f"The SQL could not be parsed: {str(e)[:300]}") from e
    if len(statements) != 1:
        raise SQLRejected("Send exactly one SQL statement.")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise SQLRejected("Only SELECT queries are allowed.")
    # Also catches a DELETE hidden inside WITH, and SELECT ... INTO / FOR UPDATE
    if any(tree.find_all(exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.DDL, exp.Command, exp.Into, exp.Lock)):
        raise SQLRejected("Only reading is allowed.")

    for function in tree.find_all(exp.Func):
        name = (function.name if isinstance(function, exp.Anonymous) else function.sql_name()).lower()
        if name.startswith(BLOCKED_PREFIXES):
            raise SQLRejected(f"The function {name} is not allowed.")
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if isinstance(table.this, exp.Func):  # e.g. generate_series(...), already checked above
            continue
        name, schema = table.name.lower(), table.db.lower()
        if (schema and schema != case_id) or table.catalog or (name not in allowed_tables and (schema or name not in cte_names)):
            raise SQLRejected(f"Table {table.sql()} is not available. Use only: {', '.join(sorted(allowed_tables))}.")
    return query.strip().rstrip(";").strip()


def run_sql(query: str, case_id: str, allowed_tables: set[str]) -> QueryResult:
    """Raises SQLRejected or psycopg.Error. Both have messages the model can learn from."""
    query = check_sql(query, case_id, allowed_tables)
    with readonly_connection() as conn:
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(case_id)))
        with conn.cursor(name="agent") as cursor:  # server-side: only the rows we ask for are sent
            cursor.execute(query)
            rows = cursor.fetchmany(MAX_ROWS + 1)
            columns = [c.name for c in cursor.description]
    return QueryResult(columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS)


def explain_error(error: Exception) -> str:
    if isinstance(error, psycopg.Error) and error.diag.message_primary:
        hint = f" Hint: {error.diag.message_hint}" if error.diag.message_hint else ""
        return f"PostgreSQL error: {error.diag.message_primary}.{hint}"
    return str(error)[:400]
