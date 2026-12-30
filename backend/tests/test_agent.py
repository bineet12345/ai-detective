"""Checks on the agent using a scripted stand-in for the model, so no API key is needed."""
import json
import time

import httpx
import pytest
import sqlglot
from fastapi.testclient import TestClient
from sqlglot import exp

from app.agent.analyst import ask, find_unverified_numbers
from app.agent.llm import LLM, LLMError, Reply
from app.agent.retriever import load_tables, retrieve
from app.agent.sql_tool import MAX_ROWS, QueryResult, SQLRejected, check_sql, run_sql
from app.config import settings
from app.main import app, get_llm
from evals.questions import QUESTIONS
from evals.run_phase2 import mark, matches

TABLES = {t.name for t in load_tables("case_01")}


class FakeLLM:
    """Replies from a script, and remembers what it was asked."""
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def complete(self, messages, json_mode=False, effort="low"):
        self.calls.append(messages)
        reply = self.replies.pop(0)
        return Reply(json.dumps(reply) if isinstance(reply, dict) else reply, tokens=100)


COUNT = {"sql": "SELECT count(*) AS n FROM orders"}


# ---------- safety ----------
@pytest.mark.parametrize("query", [
    "DELETE FROM orders",
    "DROP TABLE orders",
    "UPDATE products SET current_price = 1",
    "INSERT INTO warehouses VALUES (9, 'x', 'y')",
    "TRUNCATE orders",
    "SELECT 1; DELETE FROM orders",
    "WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone",
    "SELECT * INTO copy FROM orders",
    "SELECT * FROM orders FOR UPDATE",
    "SELECT * FROM answer_key.answers",
    "SELECT * FROM case_02.orders",
    "SELECT * FROM pg_roles",
    "SELECT * FROM information_schema.tables",
    "WITH answers AS (SELECT 1) SELECT * FROM answer_key.answers",
    "SELECT pg_sleep(60)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT set_config('statement_timeout', '0', false)",
    "SELECT query_to_xml('select * from answer_key.answers', true, false, '')",
    "COPY orders TO '/tmp/x'",
    "SET statement_timeout = 0",
    "EXPLAIN ANALYZE SELECT * FROM orders",
    "this is not sql",
])
def test_unsafe_sql_is_rejected(query):
    with pytest.raises(SQLRejected):
        check_sql(query, "case_01", TABLES)


@pytest.mark.parametrize("query", [
    "SELECT count(*) FROM orders;",
    "SELECT * FROM case_01.orders o JOIN case_01.customers c USING (customer_id)",
    "WITH d AS (SELECT order_ts::date AS day FROM orders) SELECT day, count(*) FROM d GROUP BY 1",
    "SELECT day::date FROM generate_series('2026-01-01'::date, '2026-01-03', interval '1 day') AS day",
    "SELECT status FROM orders UNION SELECT reason FROM refunds",
    "SELECT date_trunc('month', order_ts), extract(dow FROM order_ts), lag(order_id) OVER (ORDER BY order_ts) FROM orders",
])
def test_normal_sql_runs(query):
    assert run_sql(query, "case_01", TABLES).rows


def test_large_results_are_cut():
    result = run_sql("SELECT order_id FROM orders ORDER BY order_id", "case_01", TABLES)
    assert result.truncated and len(result.rows) == MAX_ROWS and result.rows[0]["order_id"] == 1


# ---------- retrieval ----------
@pytest.mark.parametrize("qid,case_id,question,gold", [q for q in QUESTIONS if q[3]], ids=lambda v: v if str(v).startswith("q") else "")
def test_retriever_finds_every_needed_table(qid, case_id, question, gold):
    needed = {t.name for t in sqlglot.parse_one(gold, read="postgres").find_all(exp.Table)} & TABLES
    assert needed <= {t.name for t in retrieve(case_id, question).tables}


# ---------- the agent loop ----------
def test_answers_a_question():
    llm = FakeLLM({"sql": "SELECT count(*) AS n FROM warehouses"}, "There are 4 warehouses.")
    a = ask("case_01", "How many warehouses do we have?", llm)
    assert (a.status, a.rows, a.llm_calls, a.unverified_numbers) == ("answered", [{"n": 4}], 2, [])


def test_fixes_its_own_error():
    llm = FakeLLM({"sql": "SELECT count(*) FROM orders WHERE state = 'Odisha'"}, COUNT, "Done.")
    a = ask("case_01", "How many orders?", llm)
    assert a.status == "answered" and "state" in a.steps[0].error
    assert "does not exist" in llm.calls[1][-1]["content"]  # the model was shown the real error


def test_a_delete_never_reaches_the_database():
    bad = {"sql": "DELETE FROM orders"}
    a = ask("case_01", "Delete all orders", FakeLLM(bad, bad, bad))
    assert a.status == "failed" and all("SELECT" in s.error for s in a.steps) and a.sql is None


def test_empty_result_is_checked_once():
    empty = {"sql": "SELECT * FROM customers WHERE state = 'Orissa'"}
    a = ask("case_01", "Customers in Orissa?", FakeLLM(empty, empty, "No matching data was found."))
    assert a.status == "answered" and a.rows == [] and a.llm_calls == 3


def test_recovers_when_a_later_attempt_breaks():
    """An empty result followed by a broken query must still report the query that ran."""
    empty = {"sql": "SELECT * FROM customers WHERE state = 'Orissa'"}
    a = ask("case_01", "Customers?", FakeLLM(empty, {"sql": "SELECT nope FROM customers"}, "not json", "Nothing found."))
    assert a.status == "answered" and a.sql == empty["sql"]


def test_says_when_data_is_missing():
    a = ask("case_01", "How many employees?", FakeLLM({"sql": "", "reason": "There is no employee data."}))
    assert a.status == "cannot_answer" and "employee" in a.answer


def test_catches_invented_numbers():
    result = QueryResult(["total"], [{"total": 1234567.891}], False)
    assert find_unverified_numbers("The total was INR 1,234,567.89.", "Total in May 2026?", result) == []
    assert find_unverified_numbers("It rose 45% to 1,234,568.", "Total?", result) == ["45"]


# ---------- marking ----------
def test_gold_queries_pass_their_own_marking():
    for _, case_id, _, gold in QUESTIONS:
        if gold:
            rows = run_sql(gold, case_id, TABLES).rows
            assert rows and all(v is not None for r in rows for v in r.values())
            assert matches(rows, rows)


def test_marking_rejects_wrong_values():
    assert not matches([{"a": "upi", "n": 10}], [{"a": "upi", "n": 11}])
    assert not matches([{"a": 1}], [{"a": 1}, {"a": 2}])
    a = ask("case_01", "How many orders?", FakeLLM(COUNT, "Done."))
    assert mark(QUESTIONS[0][3], "case_01", a) is False


# ---------- the real client, against a pretend server ----------
def fake_server(monkeypatch, *responses):
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    queue, waits, sent = list(responses), [], []

    def handle(request):
        sent.append(json.loads(request.content))
        status, headers, body = queue.pop(0)
        return httpx.Response(status, headers=headers, json=body)

    llm = LLM(http_client=httpx.Client(transport=httpx.MockTransport(handle)), sleep=waits.append)
    return llm, waits, sent


OK = (200, {}, {"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "hi"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}})


def test_client_waits_and_retries_when_limited(monkeypatch):
    llm, waits, sent = fake_server(monkeypatch, (429, {"retry-after": "7"}, {"error": {"message": "slow"}}), OK)
    reply = llm.complete([{"role": "user", "content": "hi"}], json_mode=True)
    assert (reply.text, reply.tokens) == ("hi", 7) and 8 in waits
    assert sent[0]["response_format"] == {"type": "json_object"}


def test_client_spreads_calls_to_stay_under_the_token_limit(monkeypatch):
    llm, waits, _ = fake_server(monkeypatch, OK, OK)
    monkeypatch.setattr(settings, "llm_requests_per_minute", 6000)
    big = [{"role": "user", "content": "x" * 4 * 5000}]
    llm.recent.append([time.monotonic(), 5000])  # a call that just used 5,000 of the 8,000 tokens
    llm.complete(big)
    assert 55 < max(waits) <= 60


@pytest.mark.parametrize("error", [
    {"message": "Failed to generate JSON. Please adjust your prompt. See 'failed_generation' for more details."},
    {"message": "Bad output", "code": "json_validate_failed"},
])
def test_client_retries_without_strict_json(monkeypatch, error):
    llm, _, sent = fake_server(monkeypatch, (400, {}, {"error": error}), OK)
    assert llm.complete([{"role": "user", "content": "JSON please"}], json_mode=True).text == "hi"
    assert "response_format" in sent[0] and "response_format" not in sent[1]


def test_client_explains_other_errors(monkeypatch):
    for status in (400, 413):
        llm, _, _ = fake_server(monkeypatch, (status, {}, {"error": {"message": "too large"}}))
        with pytest.raises(LLMError, match="too large"):
            llm.complete([{"role": "user", "content": "hi"}])


def test_client_stops_at_the_daily_limit(monkeypatch):
    llm, _, _ = fake_server(monkeypatch, (429, {"retry-after": "3600"}, {"error": {"message": "daily"}}))
    with pytest.raises(LLMError, match="60 minutes"):
        llm.complete([{"role": "user", "content": "hi"}])


def test_client_explains_a_bad_key(monkeypatch):
    llm, _, _ = fake_server(monkeypatch, (401, {}, {"error": {"message": "invalid"}}))
    with pytest.raises(LLMError, match="LLM_API_KEY"):
        llm.complete([{"role": "user", "content": "hi"}])


def test_missing_key_gives_a_clear_message(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "")
    with pytest.raises(LLMError, match=".env"):
        LLM()


# ---------- the API ----------
def test_ask_endpoint():
    app.dependency_overrides[get_llm] = lambda: FakeLLM(COUNT, "Done.")
    try:
        client = TestClient(app)
        body = client.post("/cases/case_01/ask", json={"question": "How many orders?"}).json()
        assert body["status"] == "answered" and body["sql"] == COUNT["sql"] and body["rows"][0]["n"] > 0
        assert client.post("/cases/nope/ask", json={"question": "How many orders?"}).status_code == 404
    finally:
        app.dependency_overrides.clear()
