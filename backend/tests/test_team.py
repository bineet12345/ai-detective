"""Checks on the detective team, with a scripted stand-in for the model."""
import json
import threading
from pathlib import Path

import pytest

from app.agent.change_scan import change_scan
from app.agent.evidence import Evidence, unverified_numbers
from app.agent.first_look import first_look
from app.agent.llm import Reply
from app.agent.solo import investigate_alone
from app.agent.team import MAX_IDEAS, Report, Review, investigate, judge_again, too_small
from app.db import admin_connection
from app.metrics import compare
from app.agent.evidence import unproven_events
from evals.marking import KEY, points, text_points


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
                                       ("skeptic", "You are the skeptic"), ("reporter", "You write the final"), ("investigator", "You are a data analyst")) if system.startswith(start))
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
    totals, weekly, groups, _ = first_look(case)
    net = next(r for r in totals.rows if r["metric"] == "net_revenue")
    assert abs(float(net["before"]) - official["before"]) <= 1 and abs(float(net["after"]) - official["after"]) <= 1
    assert len(weekly.rows) == 14
    gross = next(r for r in totals.rows if r["metric"] == "gross_revenue")
    platforms = sum(r["before"] for r in groups.rows if r["split_by"] == "platform")
    assert abs(platforms - gross["before"]) <= 3


def test_change_scan_finds_changes_nobody_asked_about():
    """From a real run: the team missed the shop's own price rise because nobody thought of it."""
    by_id = {c["case_id"]: c for c in cases()}
    lines = {k: {(r["table_name"], r["value"]) for r in change_scan(by_id[k]).rows} for k in ("case_02", "case_04", "case_09")}
    assert ("price_history", "Electronics") in lines["case_02"]
    assert ("orders", "payment_failed") in lines["case_04"]
    assert ("orders", "business") in lines["case_09"]
    assert ("marketing_daily", "display") in lines["case_02"]  # misleading changes are listed too


def test_change_scan_names_no_cause_in_its_code():
    code = Path("app/agent/change_scan.py").read_text(encoding="utf-8").split('"""', 2)[2]
    for word in ("price_history", "inventory", "payment", "marketing", "refund", "release", "competitor"):
        assert word not in code


# ---------- the whole team ----------
def test_team_solves_a_case():
    steps, llm = [], ScriptedTeam()
    r = investigate("case_04", llm, lambda agent, change: steps.append(agent))
    assert r.solved and points(r) == 2 and r.llm_calls == 5 and r.tokens == 50
    assert steps == ["first_look", "planner", "investigator", "investigator", "skeptic", "reporter"]
    assert {e.id for e in r.evidence} == {"F1", "F2", "F3", "F4", "H1.1", "H2.1"}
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


def marked(case_id, cause, solved=True):
    base = investigate("case_04", ScriptedTeam())
    return text_points(base.model_copy(update={"case_id": case_id, "cause": cause, "solved": solved}))


def test_marking_gives_full_points_only_to_the_right_cause():
    with admin_connection() as conn:
        answers = conn.execute("SELECT case_id, cause FROM answer_key.answers").fetchall()
    base = investigate("case_04", ScriptedTeam())
    for a in answers:
        marks = {case: text_points(base.model_copy(update={"case_id": case, "cause": a["cause"]})) for case in KEY}
        full = {case for case, mark in marks.items() if mark == 2}
        assert a["case_id"] in full
        assert full == ({a["case_id"]} if KEY[a["case_id"]] else {"case_11", "case_12"})


def test_marking_partial_and_wrong():
    # A real answer from gpt-oss-120b: right event and place, but it never says Electronics
    assert marked("case_01", "Stockouts at the Bhubaneswar warehouse for ten key products began on 2026-04-16.") == 1
    assert marked("case_01", "Display ad spend was cut in Odisha.") == 0
    assert marked("case_04", "Payments started to fail.") == 0  # no detail at all
    assert marked("case_04", "UPI payments on Android failed.", solved=False) == 0


def test_marking_false_alarms():
    assert marked("case_11", "There was no real drop: net revenue barely changed.") == 2
    assert marked("case_11", "No cause was proven.", solved=False) == 2
    assert marked("case_11", "Display ad spend was cut by 60%.") == 0
    assert marked("case_04", "There was no real drop.") == 0


# ---------- events nobody checked ----------
GUESS = "A new Android app version released in early May caused a spike in payment failures, especially for UPI."  # from a real run


def guess_report(cause):
    return {"solved": True, "cause": cause, "confidence": "high", "claims": [{"text": "Failures rose.", "evidence": ["H1.1"]}]}


def test_a_guessed_event_is_sent_back():
    llm = ScriptedTeam(reporter=[guess_report(GUESS), guess_report("UPI payments on Android started to fail.")])
    r = investigate("case_04", llm)
    assert r.unproven_events == [] and points(r) == 2 and "app release" in llm.seen[-1][1][-1]["content"]


def test_a_guess_that_stays_is_flagged_and_loses_points():
    r = investigate("case_04", ScriptedTeam(reporter=[guess_report(GUESS)]))
    assert r.unproven_events == ["an app release"] and r.confidence == "low" and points(r) == 1


def test_an_event_that_was_checked_is_accepted():
    release = Evidence(id="H1.1", purpose="", sql="SELECT * FROM app_releases WHERE platform = 'ios'", columns=["version"], rows=[{"version": "6.2.0"}])
    assert unproven_events("The new iOS release 6.2.0 broke checkout.", [release]) == []
    assert unproven_events("The new iOS release 6.2.0 broke checkout.", [release.model_copy(update={"rows": []})]) == ["an app release"]


def test_the_planted_causes_name_the_events_we_expect():
    with admin_connection() as conn:
        rows = conn.execute("SELECT case_id, cause FROM answer_key.answers").fetchall()
    named = {r["case_id"]: unproven_events(r["cause"], []) for r in rows}
    assert named["case_01"] == ["a stock problem"] and named["case_03"] == ["a marketing change"]
    assert named["case_05"] == ["an app release"] and named["case_08"] == ["a competitor's price change"]
    assert named["case_02"] == ["a price change"] and named["case_10"] == ["a sale or holiday"]
    assert named["case_04"] == named["case_06"] == named["case_07"] == named["case_09"] == named["case_14"] == []


def test_a_symptom_goes_back_for_proof_of_the_event():
    """From a real run: 'Electronics sales in Odisha fell to zero' was accepted, and nobody showed the empty stock."""
    first = {"verdicts": [{"id": "H1", "verdict": "supported", "reason": "Sales fell."}], "main_cause": "H1", "missing_proof": "Check inventory_daily at warehouse 1"}
    final = {"verdicts": [{"id": "H3", "verdict": "supported", "reason": "Stock was zero."}], "main_cause": "H3", "missing_proof": ""}
    llm = ScriptedTeam(skeptic=[first, final])
    r = investigate("case_04", llm)
    again = r.hypotheses[2]
    assert r.rounds == 2 and again.claim == r.hypotheses[0].claim and again.test == "Check inventory_daily at warehouse 1"


FOUND = {"verdicts": [{"id": "H1", "verdict": "rejected", "reason": "The opposite happened."}], "main_cause": None,
         "found_cause": {"claim": "UPI payments on Android started to fail", "evidence": ["H1.1"], "reason": "Failures jumped."}}


def test_skeptic_can_find_a_cause_that_nobody_suggested():
    """From a real run: a query showed prices up 25%, but only the wrong idea it was meant to test was judged."""
    llm = ScriptedTeam(skeptic=[FOUND])
    r = investigate("case_04", llm)
    assert r.main_cause == "H3" and r.hypotheses[2].from_skeptic and r.rounds == 1
    assert r.verdicts[-1].verdict == "supported" and "H1.1" in r.verdicts[-1].reason
    assert "What is proven: UPI payments on Android started to fail" in llm.seen[-1][1][1]["content"]


ADS = {"verdicts": [{"id": "H2", "verdict": "supported", "reason": "Spend fell 85%."}], "main_cause": "H2", "affected": ["display"]}


def test_a_cause_that_is_too_small_is_sent_back():
    """From a real run: an ad cut was accepted that explained only 6% of the drop."""
    better = {**ADS, "main_cause": None, "affected": ["Electronics"], "found_cause": {"claim": "Prices rose", "evidence": ["H1.1"]}}
    llm = ScriptedTeam(skeptic=[ADS, better])
    r = investigate("case_02", llm)
    objection = [m for role, m in llm.seen if role == "skeptic"][1][-1]["content"]
    assert "display (6% of the drop)" in objection and "category Electronics (102%)" in objection
    assert r.main_cause == "H3" and r.hypotheses[2].claim == "Prices rose"


def test_a_cause_that_is_too_small_is_never_accepted():
    r = investigate("case_02", ScriptedTeam(skeptic=[ADS]))
    assert r.main_cause is None and r.verdicts[0].verdict == "rejected"


@pytest.mark.parametrize("case_id, groups", [("case_01", ["Electronics"]), ("case_02", ["Electronics"]), ("case_03", ["paid_search"]),
    ("case_04", ["android", "upi"]), ("case_05", ["ios"]), ("case_06", ["Mumbai"]), ("case_07", ["Electronics"]),
    ("case_08", ["Electronics"]), ("case_09", ["business"]), ("case_10", ["whole store"])])
def test_the_size_check_accepts_real_causes(case_id, groups):
    case = next(c for c in cases() if c["case_id"] == case_id)
    assert too_small(Review(verdicts=[], main_cause="H1", affected=groups), first_look(case)) == ""


def test_a_found_cause_needs_real_evidence():
    fake = {**FOUND, "found_cause": {**FOUND["found_cause"], "evidence": ["H9.9"]}}
    assert investigate("case_04", ScriptedTeam(skeptic=[fake])).main_cause is None


def test_saved_evidence_can_be_judged_again_cheaply():
    old = Report.model_validate_json(investigate("case_04", ScriptedTeam()).model_dump_json())
    llm = ScriptedTeam(skeptic=[FOUND])
    r = judge_again(old, llm)
    assert (llm.count("planner"), llm.count("investigator"), llm.count("skeptic"), llm.count("reporter")) == (0, 0, 1, 1)
    assert r.main_cause == "H3" and len(r.evidence) == len(old.evidence)


def test_investigators_get_every_table_and_real_ids():
    llm = ScriptedTeam()
    investigate("case_04", llm)
    system = next(m[0]["content"] for role, m in llm.seen if role == "investigator")
    assert "warehouse_id 1 = Bhubaneswar, serves Odisha, West Bengal" in system
    assert "TABLE inventory_daily" in system and "TABLE customers" in system


def test_skeptic_is_told_which_tables_were_really_checked():
    llm = ScriptedTeam(planner=[{"ideas": [idea("Prices rose", "price_history", "orders")]}])
    investigate("case_04", llm)
    system = next(m[0]["content"] for role, m in llm.seen if role == "skeptic")
    unused = system.split("no query has looked at:")[1].split("\n")[0]
    assert "price_history" in unused and " orders" not in unused  # planned, but the query never used it


# ---------- the single-agent baseline ----------
def test_solo_agent_uses_the_same_rules():
    report = {"solved": True, "cause": "UPI payments on Android failed.", "confidence": "high",
              "claims": [{"text": "Failures rose.", "evidence": ["S1.1"]}, {"text": "Trust me.", "evidence": ["H1.1"]}]}
    llm = ScriptedTeam(reporter=[report])
    r = investigate_alone("case_04", llm)
    assert r.system == "solo" and points(r) == 2 and r.dropped_claims == 1
    assert (llm.count("planner"), llm.count("skeptic"), llm.count("investigator")) == (0, 0, 1)


# ---------- the runner and the comparison ----------
def test_runner_keeps_old_results_and_compares(monkeypatch, tmp_path, capsys):
    import evals.report as report_module
    import evals.run as run
    from app.agent.llm import FormatError
    for module in (run, report_module):
        monkeypatch.setattr(module, "RESULTS", tmp_path)
    monkeypatch.setattr(report_module, "OUTPUT", tmp_path / "RESULTS.md")
    monkeypatch.setattr(run, "LLM", lambda: None)
    old = investigate("case_04", ScriptedTeam()).model_dump(mode="json")
    for new_field in ("system", "seconds"):  # a report saved by the Phase 3 code
        old.pop(new_field)
    (tmp_path / "phase3_openai-gpt-oss-120b.json").write_text(json.dumps({"case_04": {"correct": False, **old}}))
    (tmp_path / "team-v6_openai-gpt-oss-120b.json").write_text(json.dumps({"case_04": old}))

    def replace(case_id, llm):
        if case_id == "case_11":
            raise FormatError("bad JSON")
        return investigate("case_04", ScriptedTeam()).model_copy(update={"case_id": case_id})
    monkeypatch.setattr(run, "investigate", replace)
    monkeypatch.setattr(run, "investigate_alone", replace)
    monkeypatch.setattr("sys.argv", ["run"])
    run.main()
    out = capsys.readouterr().out
    assert "1 saved, 15 to run" in out and "case_11 SKIPPED" in out and "15/16" in out
    monkeypatch.setattr("sys.argv", ["run", "--solo", "--only", "case_04"])
    run.main()
    assert "team v6, gpt-oss-120b" in capsys.readouterr().out
    text = (tmp_path / "RESULTS.md").read_text()
    assert "solo v6, gpt-oss-120b" in text and "team v1, gpt-oss-120b" in text and "case_12 (no real drop)" in text


def test_report_writes_the_final_sentence_only_when_every_case_is_done():
    from evals.marking import KEY
    from evals.report import right_but_unsure, sentences

    base = investigate("case_04", ScriptedTeam())
    right = base.model_copy(update={"solved": True, "cause": "UPI payments failed on Android"})
    unsure = right.model_copy(update={"solved": False})
    assert right_but_unsure(unsure) and not right_but_unsure(right)

    from evals.run import VERSION
    team, solo = f"team {VERSION}, gpt", f"solo {VERSION}, gpt"
    assert "2 of 16 cases finished" in sentences({team: [right, unsure]})
    full = [right.model_copy(update={"case_id": c, "solved": False, "cause": "No real drop"}) for c in KEY]
    text = sentences({team: full, solo: full, "team v1, gpt": [right]})
    assert text == ("Found the exact cause in 2 of 16 cases, and at least part of it in 2. "
                    "A single agent found the exact cause in 2, and at least part of it in 2.")
