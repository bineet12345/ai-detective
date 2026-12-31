"""The Phase 2 agent: question -> SQL -> run -> fix if needed -> answer.

It is a plain Python loop on purpose, so every step is easy to follow.
Phase 3 will put several of these to work together with LangGraph.
"""
import json
import re
from datetime import date, datetime
from decimal import Decimal

import psycopg
from pydantic import BaseModel

from ..db import readonly_connection
from .retriever import Context, load_tables, retrieve
from .sql_tool import QueryResult, SQLRejected, explain_error, run_sql

MAX_ATTEMPTS = 3
ROWS_FOR_ANSWER = 30

SQL_RULES = """- Use only the tables and columns listed. Do not add a schema name. Money is in INR.
- Do all calculations in SQL, including percentages and differences. Round money and percentages to 2 decimals.
- Return only the columns needed, with clear names. For a ranking, include the value it is ranked by.
- order_ts is a timestamp: for a date range use order_ts >= 'start' AND order_ts < 'day after the end'.
- Joining orders to order_items repeats orders, so use count(DISTINCT order_id).
- Never join two tables that both have several rows per day or per order, such as marketing_daily, web_funnel_daily and orders: every sum gets multiplied. Aggregate each table in its own WITH block first, or use separate queries.
- To compare a value with the one before it (LAG), read the whole history first and filter the dates afterwards. Otherwise the earlier value is missing."""

SQL_PROMPT = """You are a careful data analyst for an Indian online store. Write one PostgreSQL SELECT query that answers the question.

Rules:
{rules}
- If the listed data cannot answer the question, do not guess. Return an empty sql and give the reason.

The data covers 2026-01-01 to 2026-06-29. If the question says before or after "the drop" or "the change", use {before_start} to {before_end} and {after_start} to {after_end}, both dates included.

{context}

Reply with JSON only: {{"sql": "...", "reason": "..."}}. Reason is one short sentence."""

ANSWER_PROMPT = """Answer the question for a business reader, using only the query result.
- Use 1 to 3 short sentences. Start with the direct answer.
- Copy numbers from the result exactly, with thousands separators such as 1,234,567.89. Do not calculate new numbers and do not write lakh, crore or million.
- Report what the data shows. Do not guess at causes.
- If the result is empty, say that no matching data was found."""


class Step(BaseModel):
    """One attempt. Kept as evidence, so every answer can be traced to its query."""
    sql: str
    error: str | None = None
    row_count: int | None = None


class Answer(BaseModel):
    case_id: str
    question: str
    status: str  # answered, cannot_answer or failed
    answer: str
    sql: str | None = None
    columns: list[str] = []
    rows: list[dict] = []
    truncated: bool = False
    unverified_numbers: list[str] = []  # numbers in the answer that are not in the result
    steps: list[Step] = []
    tables_given: list[str] = []
    llm_calls: int = 0
    tokens: int = 0
    llm_seconds: float = 0


def describe(context: Context) -> str:
    text = "\n\n".join(t.text for t in context.tables)
    if context.terms:
        text += "\n\nBusiness terms:\n" + "\n".join(f"- {t.name}: {t.text}" for t in context.terms)
    return text


def parse_reply(text: str) -> tuple[str, str]:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    data = json.loads(match.group(0)) if match else None
    if not isinstance(data, dict) or "sql" not in data:
        raise ValueError
    return str(data["sql"] or "").strip(), str(data.get("reason") or "")


def as_text(value) -> str:
    return value.isoformat() if isinstance(value, (date, datetime)) else str(value)


def result_table(result: QueryResult) -> str:
    lines = [" | ".join(result.columns)]
    lines += [" | ".join(as_text(r[c]) for c in result.columns) for r in result.rows[:ROWS_FOR_ANSWER]]
    if len(result.rows) > ROWS_FOR_ANSWER or result.truncated:
        lines.append(f"(only the first {ROWS_FOR_ANSWER} rows are shown; say that the list is longer)")
    return "\n".join(lines)


NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def known_numbers(rows: list[dict], texts: list[str]) -> set[float]:
    """Every number that appears in the rows or in the texts."""
    known, texts = {float(len(rows))}, list(texts)
    for row in rows:
        for value in row.values():
            if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
                known.add(abs(float(value)))
            else:
                texts.append(as_text(value))
    # Dates such as 2026-05-09 may be written as "9 May 2026"
    return known | {float(n.replace(",", "")) for t in texts for n in re.findall(r"\d[\d,]*(?:\.\d+)?", t)}


def missing_numbers(answer: str, known: set[float]) -> list[str]:
    missing = []
    for raw in NUMBER.findall(answer):
        raw = raw.rstrip(",")
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        number = float(raw.replace(",", ""))
        if not any(abs(k - number) <= 0.5 * 10 ** -decimals + 1e-9 for k in known):
            missing.append(raw)
    return missing


def find_unverified_numbers(answer: str, question: str, result: QueryResult) -> list[str]:
    """Hallucination check: each number in the answer must exist in the result or the question."""
    return missing_numbers(answer, known_numbers(result.rows, [question]))


def ask(case_id: str, question: str, llm) -> Answer:
    with readonly_connection() as conn:
        case = conn.execute("SELECT * FROM catalog.cases WHERE case_id = %s", [case_id]).fetchone()
    if case is None:
        raise KeyError(case_id)

    context = retrieve(case_id, question)
    allowed = {t.name for t in load_tables(case_id)}
    out = Answer(case_id=case_id, question=question, status="failed", answer="",
                 tables_given=[t.name for t in context.tables])

    def call(messages, json_mode=False) -> str:
        reply = llm.complete(messages, json_mode=json_mode)
        out.llm_calls += 1
        out.tokens += reply.tokens
        out.llm_seconds = round(out.llm_seconds + reply.seconds, 2)
        return reply.text

    periods = {k: case[k] for k in ("before_start", "before_end", "after_start", "after_end")}
    messages = [{"role": "system", "content": SQL_PROMPT.format(rules=SQL_RULES, context=describe(context), **periods)},
                {"role": "user", "content": question}]
    result, previous_sql = None, None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        text = call(messages, json_mode=True)
        try:
            query, reason = parse_reply(text)
        except ValueError:
            out.steps.append(Step(sql="", error="The model did not return valid JSON."))
            messages += [{"role": "assistant", "content": text or "(empty)"},
                         {"role": "user", "content": 'Reply with JSON only: {"sql": "...", "reason": "..."}'}]
            continue
        if not query:
            out.status, out.answer = "cannot_answer", reason or "The data does not cover this question."
            return out
        try:
            result = run_sql(query, case_id, allowed)
        except (SQLRejected, psycopg.Error) as e:
            problem = explain_error(e)
            out.steps.append(Step(sql=query, error=problem))
        else:
            out.steps.append(Step(sql=query, row_count=len(result.rows)))
            # No rows often means a wrong filter value, so let the model look once more
            if result.rows or query == previous_sql or attempt == MAX_ATTEMPTS:
                break
            problem = "The query ran but returned no rows. Check the filters. If they are right, send the same SQL again."
        previous_sql = query
        messages += [{"role": "assistant", "content": json.dumps({"sql": query})},
                     {"role": "user", "content": f"{problem}\nFix the query and reply with the same JSON format."}]

    if result is None:
        out.answer = f"I could not write a working query after {MAX_ATTEMPTS} attempts."
        return out
    out.sql = next(s.sql for s in reversed(out.steps) if s.row_count is not None)
    out.answer = call([{"role": "system", "content": ANSWER_PROMPT},
                       {"role": "user", "content": f"Question: {question}\n\nSQL:\n{out.sql}"
                                                   f"\n\nResult:\n{result_table(result)}"}]).strip()
    out.status = "answered"
    out.columns, out.rows, out.truncated = result.columns, result.rows, result.truncated
    out.unverified_numbers = find_unverified_numbers(out.answer, question, result)
    return out
