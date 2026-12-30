"""The "R" in RAG: finds the tables and business terms a question needs.

Fewer irrelevant tables means less for the model to confuse, and fewer tokens. We
rank the documents with BM25, a classic keyword search formula. Each table's
document includes its real category values, so "Electronics" finds products.
"""
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from psycopg import sql

from ..db import readonly_connection

GLOSSARY = Path(__file__).parent / "glossary.md"
STOP_WORDS = set("a an and are as at by did do does each for from had has have how in is it its many much of on or "
                 "our per that the their there to us was we were what when which who with you 2026 total number".split())


@dataclass(frozen=True)
class TableDoc:
    name: str
    text: str               # what the model reads
    links: tuple[str, ...]  # tables it has foreign keys to


@dataclass(frozen=True)
class Term:
    name: str
    text: str
    tables: tuple[str, ...]


@dataclass(frozen=True)
class Context:
    tables: tuple[TableDoc, ...]
    terms: tuple[Term, ...]


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
    # Very light stemming, so "refunds" matches "refund"
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in words if w not in STOP_WORDS]


def bm25(query: str, documents: list[str], k1: float = 1.5, b: float = 0.6) -> list[float]:
    docs = [Counter(tokens(d)) for d in documents]
    average = sum(sum(d.values()) for d in docs) / len(docs)
    scores = [0.0] * len(docs)
    for word in set(tokens(query)):
        found = sum(word in d for d in docs)
        if not found:
            continue
        rarity = math.log(1 + (len(docs) - found + 0.5) / (found + 0.5))
        for i, d in enumerate(docs):
            length = 1 - b + b * sum(d.values()) / average
            scores[i] += rarity * d[word] * (k1 + 1) / (d[word] + k1 * length)
    return scores


def load_terms() -> list[Term]:
    terms = []
    for block in GLOSSARY.read_text(encoding="utf-8").split("## ")[1:]:
        name, tables, text = block.strip().split("\n", 2)
        terms.append(Term(name, text.strip(), tuple(t.strip() for t in tables.removeprefix("tables:").split(","))))
    return terms


@lru_cache(maxsize=32)
def load_tables(case_id: str) -> tuple[TableDoc, ...]:
    """Reads table and column descriptions, plus example values, from PostgreSQL."""
    with readonly_connection() as conn:
        columns = conn.execute("""
            SELECT c.relname AS table_name, obj_description(c.oid) AS about, a.attname AS name,
                   format_type(a.atttypid, NULL) AS type, col_description(c.oid, a.attnum) AS note
            FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
            WHERE s.nspname = %s AND c.relkind = 'r' ORDER BY c.relname, a.attnum""", [case_id]).fetchall()
        links = conn.execute("""
            SELECT DISTINCT conrelid::regclass::text AS source, confrelid::regclass::text AS target
            FROM pg_constraint WHERE contype = 'f' AND connamespace = %s::regnamespace""", [case_id]).fetchall()
        by_table: dict[str, list[dict]] = {}
        for c in columns:
            by_table.setdefault(c["table_name"], []).append(c)

        docs = []
        for table, cols in by_table.items():
            lines = [f"TABLE {table}" + (f" -- {cols[0]['about']}" if cols[0]["about"] else "")]
            for c in cols:
                note = c["note"] or ""
                if c["type"] == "text" and c["name"] not in ("name", "notes"):
                    values = conn.execute(sql.SQL("SELECT DISTINCT {c} AS v FROM {s}.{t} ORDER BY 1 LIMIT 19").format(
                        c=sql.Identifier(c["name"]), s=sql.Identifier(case_id), t=sql.Identifier(table))).fetchall()
                    if len(values) < 19:
                        note = (note + " Values: " + ", ".join(v["v"] for v in values)).strip()
                lines.append(f"  {c['name']} {c['type']}" + (f" -- {note}" if note else ""))
            targets = tuple(k["target"].split(".")[-1] for k in links if k["source"].split(".")[-1] == table)
            docs.append(TableDoc(table, "\n".join(lines), targets))
    return tuple(docs)


def retrieve(case_id: str, question: str, max_tables: int = 6) -> Context:
    tables, terms = load_tables(case_id), load_terms()
    term_scores = bm25(question, [f"{t.name} {t.name} {t.text}" for t in terms])
    best_terms = [i for i in sorted(range(len(terms)), key=lambda i: -term_scores[i])[:2] if term_scores[i] > 1]

    # A table scores for matching the question, and for being named by a matching business term
    scores = dict(zip((t.name for t in tables), bm25(question, [t.text for t in tables])))
    for i in best_terms:
        for name in terms[i].tables:
            scores[name] += term_scores[i]
    ranked = [n for n in sorted(scores, key=lambda n: -scores[n]) if scores[n] > 0]
    chosen = ranked[:max_tables - 1] or ["orders", "order_items"]
    # These two are useless without orders, which holds the date and status
    if {"order_items", "refunds"} & set(chosen) and "orders" not in chosen:
        chosen.append("orders")
    return Context(tuple(t for t in tables if t.name in chosen), tuple(terms[i] for i in best_terms))
