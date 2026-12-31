"""Finds what changed most, in every table that has dates. Plain SQL, no model.

The agents used to check only the causes they happened to think of. This scan looks
everywhere instead. It is built from the database schema alone: it knows nothing about
prices, stock or payments, so it would work on other tables too.

For each table it compares the two periods, split by each small text column (also those of
linked tables, such as a product's category). It measures the number of rows, the average of
each number, and the average wait until each other date. It does NOT say what matters:
some changes are coincidences, and judging that is the agents' job.
"""
from functools import lru_cache

from psycopg import sql

from ..db import readonly_connection
from .evidence import Evidence

NUMBERS = {"integer", "numeric", "bigint", "double precision"}
DATES = {"date", "timestamp without time zone"}
MIN_CHANGE = 20      # percent
PER_TABLE = 4
MAX_ROWS = 24
MAX_GROUPS = 20


@lru_cache(maxsize=32)
def _schema(case_id: str) -> tuple[dict, dict]:
    with readonly_connection() as conn:
        columns = conn.execute("SELECT table_name AS t, column_name AS c, data_type AS type FROM information_schema.columns "
                               "WHERE table_schema = %s ORDER BY table_name, ordinal_position", [case_id]).fetchall()
        links = conn.execute("""
            SELECT c.conrelid::regclass::text AS source, c.confrelid::regclass::text AS target, a.attname AS col, b.attname AS ref
            FROM pg_constraint c
            JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
            JOIN pg_attribute b ON b.attrelid = c.confrelid AND b.attnum = c.confkey[1]
            WHERE c.contype = 'f' AND cardinality(c.conkey) = 1 AND c.connamespace = %s::regnamespace""", [case_id]).fetchall()
        small: dict[str, list[str]] = {}
        for x in columns:
            if x["type"] == "text":
                n = conn.execute(sql.SQL("SELECT count(*) AS n FROM (SELECT DISTINCT {} FROM {}.{} LIMIT {}) d").format(
                    sql.Identifier(x["c"]), sql.Identifier(case_id), sql.Identifier(x["t"]), sql.Literal(MAX_GROUPS + 1))).fetchone()["n"]
                if 1 < n <= MAX_GROUPS:
                    small.setdefault(x["t"], []).append(x["c"])
    tables: dict[str, dict] = {}
    for x in columns:
        tables.setdefault(x["t"], {})[x["c"]] = x["type"]
    short = lambda name: name.split(".")[-1]
    joins: dict[str, list[tuple[str, str, str]]] = {}
    for k in links:
        joins.setdefault(short(k["source"]), []).append((k["col"], short(k["target"]), k["ref"]))
    return tables, {"small": small, "joins": joins}


def _queries(case_id: str):
    tables, extra = _schema(case_id)
    small, joins = extra["small"], extra["joins"]
    for table, columns in tables.items():
        dates = [c for c, kind in columns.items() if kind in DATES]
        linked_ids = {j[0] for j in joins.get(table, [])}
        if not dates or table == "customers":  # sign-up dates describe people, not events
            continue
        day = dates[0]
        measures = [("rows", "count(*)")]
        measures += [(f"average {c}", f"avg(t.{c})") for c, kind in columns.items()
                     if kind in NUMBERS and c not in linked_ids and not c.endswith("_id")]
        measures += [(f"average days until {c}", f"avg(t.{c} - t.{day}::date)") for c in dates[1:] if columns[c] == "date"]
        groups = [(c, f"t.{c}", "") for c in small.get(table, [])]
        for col, target, ref in joins.get(table, []):
            groups += [(f"{target}.{c}", f"j.{c}", f"JOIN {target} j ON j.{ref} = t.{col}") for c in small.get(target, [])]
        for label, expression, join in groups or [("all", "'all'", "")]:
            yield table, day, label, expression, join, measures


def change_scan(case: dict) -> Evidence:
    found, shown = [], ""
    with readonly_connection() as conn:
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(case["case_id"])))
        for table, day, label, expression, join, measures in _queries(case["case_id"]):
            first = f"t.{day} >= '{case['before_start']}' AND t.{day} < '{case['after_start']}'"
            second = f"t.{day} >= '{case['after_start']}' AND t.{day} < '{case['after_end']}'::date + 1"
            parts = ", ".join(f"{m} FILTER (WHERE {first}) AS b{i}, {m} FILTER (WHERE {second}) AS a{i}" for i, (_, m) in enumerate(measures))
            query = f"SELECT {expression} AS value, {parts} FROM {table} t {join} WHERE ({first}) OR ({second}) GROUP BY 1"
            shown = shown or query
            for row in conn.execute(query).fetchall():
                for i, (name, _) in enumerate(measures):
                    before, after = float(row[f"b{i}"] or 0), float(row[f"a{i}"] or 0)
                    if i and (not row["b0"] or not row["a0"]):
                        continue  # nothing to average on one side; the row count already shows that
                    if max(abs(before), abs(after)) == 0:
                        continue
                    change = 100 * (after - before) / abs(before) if before else None
                    if change is not None and abs(change) < MIN_CHANGE:
                        continue
                    found.append({"table_name": table, "measure": name, "split_by": label, "value": row["value"],
                                  "before": round(before, 2), "after": round(after, 2),
                                  "change_pct": "new" if change is None else round(change, 1)})
    size = lambda r: 1e9 if r["change_pct"] == "new" else abs(r["change_pct"])
    best: list[dict] = []
    for table in {r["table_name"] for r in found}:
        best += sorted((r for r in found if r["table_name"] == table), key=lambda r: (-size(r), r["measure"], str(r["value"])))[:PER_TABLE]
    best = sorted(best, key=lambda r: (r["table_name"], -size(r)))[:MAX_ROWS]
    return Evidence(id="F4", purpose="Largest changes in every table (whole store). new = nothing before. Some are coincidences",
                    sql=f"-- One query like this for each table and each way to split it (app/agent/change_scan.py):\n{shown}",
                    columns=["table_name", "measure", "split_by", "value", "before", "after", "change_pct"], rows=best)
