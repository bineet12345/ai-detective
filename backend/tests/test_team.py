"""Checks on the detective team, with a scripted stand-in for the model."""
import json
import threading

import pytest

from app.agent.evidence import Evidence, unverified_numbers
from app.agent.first_look import first_look
from app.agent.llm import Reply
from app.agent.team import MAX_IDEAS, investigate
from app.db import admin_connection
from app.metrics import compare
from evals.run_phase3 import MUST_MENTION, is_correct


def cases():
    with admin_connection() as conn:
        return conn.execute("SELECT * FROM catalog.cases ORDER BY case_id").fetchall()


PAYMENTS = """SELECT platform, round(100.0 * avg((status = 'payment_failed')::int) FILTER (WHERE order_ts < '2026-05-09'), 1) AS before_failed_pct,
  round(100.0 * avg((status = 'payment_failed')::int) FILTER (WHERE order_ts >= '2026-05-09'), 1) AS after_failed_pct
  FROM orders WHERE payment_method = 'upi' AND order_ts >= '2026-04-11' AND order_ts < '2026-06-06' GROUP BY 1 ORDER BY 1"""
SPEND = """SELECT channel, sum(spend_inr) FILTER (WHERE day < '2026-05-09') AS before_spend, sum(spend_inr) FILTER (WHERE day >= '2026-05-09') AS after_spend
  FROM marketing_daily WHERE day BETWEEN '2026-04-11' AND '2026-06-05' GROUP BY 1"""


def idea(claim, *tables):
    return {"claim": claim, "test": "compare before and after", "tables": list(tables)}


class ScriptedTeam:
    """Answers by role, because investigators run at the same time in any order."""
    def __init__(self, **changes):
        self.lock, self.seen = threading.Lock(), []
        self.replies = {
            "planner": [{"ideas": [idea("UPI payments fail on Android", "orders"), idea("Marketing was cut", "marketing_daily")]}],
            "investigator": lambda user: {"queries": [{"purpose": "check", "sql": SPEND if "Marketing" in user else PAYMENTS}]},
            "skeptic": [{"verdicts": [{"id": "H1", "verdict": "supported", "reason": "Large and well timed."},
                                      {"id": "H2", "verdict": "rejected", "reason": "Too small."}], "main_cause": "H1", "follow_ups": []}],
            "reporter": [{"solved": True, "cause": "UPI payments on Android started to fail.", "confidence": "high",
                          "claims": [{"text": "Failed payments rose on Android.", "evidence": ["H1.1"]}],
                          "ruled_out": [{"text": "Display spend is a small channel.", "evidence": ["H2.1"]}], "next_step": "Call the payment provider."}],
        } | changes

    def complete(self, messages, json_mode=False, effort="low"):
        system, user = messages[0]["content"], messages[-1]["content"]
        role = next(r for r, start in (("planner", "You plan"), ("investigator", "You investigate"),
                                       ("skeptic", "You are the skeptic"), ("reporter", "You write the final")) if system.startswith(start))
        with self.lock:
            self.seen.append((role, messages))
            script = self.replies[role]
            reply = script(messages[1]["content"] if len(messages) == 2 else user) if callable(script) else script.pop(0) if len(script) > 1 else script[0]
        return Reply(reply if isinstance(reply, str) else json.dumps(reply), tokens=10)

    def count(self, role):
        return sum(r == role for r, _ in self.seen)


# ---------- first look ----------
@pytest.mark.parametrize("case", cases(), ids=lambda c: c["case_id"])
def test_first_look_uses_the_official_revenue(case):
    with admin_connection() as conn:
        official = compare(conn, case)
    totals, weekly, groups = first_look(case)
    net = next(r for r in totals.rows if r["metric"] == "net_revenue")
    assert abs(float(net["before"]) - official["before"]) <= 1 and abs(float(net["after"]) - official["after"]) <= 1
    assert len(weekly.rows) == 14
    gross = next(r for r in totals.rows if r["metric"] == "gross_revenue")
    platforms = sum(r["before"] for r in groups.rows if r["split_by"] == "platform")
    assert abs(platforms - gross["before"]) <= 3


# ---------- the whole team ----------
def test_team_solves_a_case():
    steps, llm = [], ScriptedTeam()
    r = investigate("case_04", llm, lambda agent, change: steps.append(agent))
    assert r.solved and is_correct(r) and r.llm_calls == 5 and r.tokens == 50
    assert steps == ["first_look", "planner", "investigator", "investigator", "skeptic", "reporter"]
    assert {e.id for e in r.evidence} == {"F1", "F2", "F3", "H1.1", "H2.1"}
    android = next(e for e in r.evidence if e.id == "H1.1").rows[0]
    assert android["platform"] == "android" and android["after_failed_pct"] > 60 > 10 > android["before_failed_pct"]


def test_skeptic_can_ask_for_more_proof():
    first = {"verdicts": [{"id": "H1", "verdict": "unclear", "reason": "No proof."}], "main_cause": None,
             "follow_ups": [idea("Payments fail for one method", "orders")]}
    final = {"verdicts": [{"id": "H3", "verdict": "supported", "reason": "Yes."}], "main_cause": "H3", "follow_ups": [idea("One more")]}
    llm = ScriptedTeam(skeptic=[first, final])
    r = investigate("case_04", llm)
    assert r.rounds == 2 and [h.id for h in r.hypotheses] == ["H1", "H2", "H3"]
    assert llm.count("skeptic") == 2 and llm.count("investigator") == 3  # the last request is ignored: 2 rounds is the limit


def test_claims_without_evidence_are_removed():
    bad = {"solved": True, "cause": "UPI failed on Android.", "confidence": "high", "ruled_out": [],
           "claims": [{"text": "Failures rose.", "evidence": ["H1.1"]}, {"text": "Customers are angry.", "evidence": ["H9.9"]}]}
    llm = ScriptedTeam(reporter=[bad])
    r = investigate("case_04", llm)
    assert [c.text for c in r.claims] == ["Failures rose."] and r.dropped_claims == 1
    assert llm.count("reporter") == 2  # it was given one chance to correct the report


def test_no_evidence_means_not_solved():
    bad = {"solved": True, "cause": "Aliens.", "confidence": "high", "claims": [{"text": "I feel it.", "evidence": []}]}
    assert investigate("case_04", ScriptedTeam(reporter=[bad])).solved is False


def test_invented_numbers_are_corrected():
    def report(text):
        return {"solved": True, "cause": "UPI failed on Android.", "confidence": "high", "claims": [{"text": text, "evidence": ["H1.1"]}]}
    llm = ScriptedTeam(reporter=[report("Failures hit 99.9%."), report("Failures rose.")])
    r = investigate("case_04", llm)
    assert r.claims[0].text == "Failures rose." and "99.9" in llm.seen[-1][1][-1]["content"]


def test_broken_query_is_repaired():
    answers = iter([{"queries": [{"purpose": "x", "sql": "SELECT nope FROM orders"}]}, {"queries": [{"purpose": "x", "sql": PAYMENTS}]}])
    one = {"ideas": [idea("Payments fail", "orders")]}
    r = investigate("case_04", ScriptedTeam(planner=[one], investigator=lambda user: next(answers)))
    found = [e for e in r.evidence if e.id.startswith("H1")]
    assert [(e.id, e.error) for e in found] == [("H1.1", None)] and found[0].rows


def test_unsafe_query_becomes_failed_evidence():
    r = investigate("case_04", ScriptedTeam(investigator=lambda user: {"queries": [{"purpose": "x", "sql": "SELECT * FROM answer_key.answers"}]}))
    bad = [e for e in r.evidence if e.id.startswith("H")]
    assert bad and all(e.error and not e.rows for e in bad) and r.solved is False


def test_call_limit_stops_investigators_but_not_the_report(monkeypatch):
    monkeypatch.setattr("app.agent.team.BudgetedLLM.__init__.__defaults__", (2,))
    r = investigate("case_04", ScriptedTeam())
    assert any("limit" in (e.error or "") for e in r.evidence) and r.cause


def test_a_messy_reply_does_not_stop_the_team():
    r = investigate("case_04", ScriptedTeam(investigator=lambda user: "sorry, no JSON"))
    assert all("format" in e.error for e in r.evidence if e.id.startswith("H"))


def test_plan_size_is_limited():
    many = {"ideas": [idea(f"idea {i}", "orders") for i in range(9)]}
    assert len(investigate("case_04", ScriptedTeam(planner=[many])).hypotheses) == MAX_IDEAS


def test_agents_never_see_the_answers():
    with admin_connection() as conn:
        a = conn.execute("SELECT * FROM answer_key.answers WHERE case_id = 'case_04'").fetchone()
    llm = ScriptedTeam()
    investigate("case_04", llm)
    everything = json.dumps([m for _, messages in llm.seen for m in messages])
    assert a["cause"] not in everything and a["cause_type"] not in everything.replace("payment_failed", "")


# ---------- checking numbers and marking ----------
def test_changes_between_before_and_after_can_be_verified():
    e = Evidence(id="H1.1", purpose="", sql="", columns=["before_n", "after_n"], rows=[{"before_n": 200, "after_n": 150}])
    assert unverified_numbers("It fell 25% from 200 to 150, a loss of 50.", [e], []) == []
    assert unverified_numbers("It fell 31%.", [e], []) == ["31"]


def test_marking_accepts_the_real_causes_and_rejects_the_others():
    with admin_connection() as conn:
        answers = conn.execute("SELECT case_id, cause FROM answer_key.answers").fetchall()
    base = investigate("case_04", ScriptedTeam())
    for a in answers:
        right = [case for case in MUST_MENTION if is_correct(base.model_copy(update={"case_id": case, "cause": a["cause"]}))]
        assert right == [a["case_id"]]


def test_marking_accepts_a_real_report_that_names_the_warehouse():
    """A real answer from gpt-oss-120b: right event and place, without the word Electronics."""
    base = investigate("case_04", ScriptedTeam())
    text = "Stockouts at the Bhubaneswar warehouse for ten key products began on 2026-04-16, eliminating their sales."
    assert is_correct(base.model_copy(update={"case_id": "case_01", "cause": text}))
    assert not is_correct(base.model_copy(update={"case_id": "case_01", "cause": "Display ad spend was cut in Odisha."}))


def test_eval_marks_saved_reports_again_and_continues(monkeypatch, tmp_path, capsys):
    import evals.run_phase3 as run
    from app.agent.llm import FormatError
    monkeypatch.setattr(run, "RESULTS", tmp_path)
    monkeypatch.setattr(run, "LLM", lambda: None)
    monkeypatch.setattr("sys.argv", ["run_phase3"])
    good = investigate("case_04", ScriptedTeam())
    saved = {"correct": False, **good.model_dump(mode="json")}
    (tmp_path / "phase3_openai-gpt-oss-120b.json").write_text(json.dumps({"case_04": saved}))

    def broken(case_id, llm):
        raise FormatError("bad JSON")
    monkeypatch.setattr(run, "investigate", broken)
    run.main()
    out = capsys.readouterr().out
    assert out.count("SKIPPED") == 9 and "Correct cause     1/1" in out
