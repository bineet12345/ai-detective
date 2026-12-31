"""The detective team, connected with LangGraph.

    first look -> planner -> investigators (in parallel) -> skeptic -> reporter
                                    ^                          |
                                    +---- needs more proof ----+   (one extra round at most)

Investigators only collect evidence. The skeptic, who did not come up with the
ideas, decides what the evidence proves. That separation is what stops the team
from falling in love with its first theory.
"""
from operator import add
from typing import Annotated, Literal, TypedDict

import psycopg
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from psycopg import sql
from pydantic import BaseModel, Field

from ..db import readonly_connection
from .analyst import SQL_RULES, describe
from .evidence import Evidence, tables_in, unproven_events, unverified_numbers
from .first_look import first_look
from .llm import BudgetedLLM, BudgetExceeded, FormatError, ask_for
from .retriever import Context, load_tables, retrieve
from .sql_tool import SQLRejected, explain_error, run_sql

MAX_IDEAS = 4
MAX_FOLLOW_UPS = 2
MIN_SHARE = 50  # percent of the drop that the groups touched by a main cause must explain
MAX_ROUNDS = 2


# ---------- what each agent must return ----------
class Idea(BaseModel):
    claim: str
    test: str
    tables: list[str] = []


class Hypothesis(Idea):
    id: str
    from_user: bool = False
    from_skeptic: bool = False


class Plan(BaseModel):
    ideas: list[Idea] = Field(min_length=1)


class Query(BaseModel):
    purpose: str
    sql: str


class Queries(BaseModel):
    queries: list[Query] = Field(min_length=1)


class Verdict(BaseModel):
    id: str
    verdict: Literal["supported", "rejected", "unclear"]
    reason: str


class Found(BaseModel):
    """A cause that nobody suggested, but that the collected numbers already show."""
    claim: str
    evidence: list[str]
    reason: str = ""


class Review(BaseModel):
    verdicts: list[Verdict]
    affected: list[str] = []  # groups of F3 that the accepted cause touched directly
    main_cause: str | None = None  # a hypothesis id
    missing_proof: str = ""  # what still has to be shown before the main cause is more than a symptom
    proven_part: str = ""  # the main cause, cut down to what the evidence shows
    found_cause: Found | None = None
    follow_ups: list[Idea] = []


class Claim(BaseModel):
    text: str
    evidence: list[str]
    unverified_numbers: list[str] = []


class Draft(BaseModel):
    solved: bool
    cause: str
    confidence: Literal["high", "medium", "low"]
    claims: list[Claim]
    ruled_out: list[Claim] = []
    next_step: str = ""


class Report(Draft):
    case_id: str
    question: str
    unverified_in_cause: list[str] = []
    unproven_events: list[str] = []  # events named in the cause that no query looked for
    dropped_claims: int = 0  # claims removed because they had no valid evidence
    hypotheses: list[Hypothesis] = []
    verdicts: list[Verdict] = []
    evidence: list[Evidence] = []
    rounds: int = 1
    llm_calls: int = 0
    tokens: int = 0
    seconds: float = 0  # time the model spent, without waiting for limits
    system: Literal["team", "solo"] = "team"
    main_cause: str | None = None  # the hypothesis the skeptic accepted


class State(TypedDict, total=False):
    case: dict
    suggestion: str | None  # a cause the user wants checked
    hypotheses: Annotated[list[Hypothesis], add]  # "add" lets parallel agents append safely
    evidence: Annotated[list[Evidence], add]
    pending: list[Hypothesis]
    review: Review
    round: int
    report: Report


class InvestigatorInput(TypedDict):
    case: dict
    hypothesis: Hypothesis


# ---------- prompts ----------
PLANNER = """You plan investigations for an Indian online store. Suggest {n} different explanations for the change in revenue.

- A cause is something that changed in the world or in the business. "Fewer orders in one city" is only a symptom: ask what made it happen.
- F4 lists the largest changes found in every table. Go through it line by line. It mixes real causes with coincidences, so prefer changes that fit WHERE revenue was lost (F3), and that touch enough revenue to explain the drop. A large percentage in a small group explains little. "rows" is how many entries a table received, not how many products or orders there are: new rows in a table that records changes mean that something was changed, so look up the old and the new value. A positive change_pct is a rise, a negative one is a fall.
- Then think what else in the tables below could produce exactly the pattern in the first look.
- Choose explanations that differ from each other and that use different tables. Put the most likely first.
- Consider changes the company made itself, as well as things that happened to it.
- It is possible that nothing broke, and that the earlier period was unusual. Check the weekly trend.
- For each, describe a test: what to compare before and after, for the suspected part AND for a part that should be unaffected.

Tables:
{tables}

Reply with JSON only: {{"ideas": [{{"claim": "...", "test": "...", "tables": ["..."]}}]}}"""

INVESTIGATOR = """You investigate one possible cause of a revenue change at an Indian online store. Write 1 or 2 PostgreSQL SELECT queries that could prove it right OR wrong.

Rules:
{rules}
- If the cause names an event (a release, a price change, a cut, a sale), the first query must check that this event really happened, and when.
- Compare the two periods in one row per group, with column names starting with before_ and after_, and a change_pct column when useful.
- Prefer groups a manager would recognise, such as category, brand, city or channel, over long lists of products.
- Include groups that should NOT be affected, so there is something to compare with.
- Aggregate. Return at most 12 rows per query. Never return one row per day: from a daily table, compare the average or the lowest value before and after.
- If only one place, category or channel is affected, filter or group by it. A total over everything hides the change.
- Never guess an id. Use this list, or join by name.
{reference}

{context}

Reply with JSON only: {{"queries": [{{"purpose": "...", "sql": "..."}}]}}"""

SKEPTIC = """You are the skeptic. Others suggested causes for a revenue change and collected evidence. Attack each idea and accept only what the evidence proves.

First check the question itself. If net revenue barely changed, there was no real drop: set main_cause and found_cause to null and ask for nothing more.

For each hypothesis ask:
1. Did it really happen, according to the numbers? If the query failed or does not test the claim, the verdict is "unclear".
2. Did it start when revenue changed?
3. Is it big enough? A real change in something that brings little revenue is a coincidence, not the cause. Compare its size with the total drop: share_of_drop_pct in F3 says how much of the drop each group explains. A cause that touched a group with a small share is not the main cause, however large its own percentage is.
4. Is every part of the claim shown? If the evidence proves only the effect, and not the event that is said to have caused it, the event is a guess.
5. Is it a cause or only a symptom of something deeper? If it is a symptom, ask for a follow-up on the deeper reason.
6. Would another explanation fit better? Were the comparison weeks themselves unusual?

Then forget the ideas and read all the numbers again. A wrong idea often uncovers the right cause: a query that disproves one explanation may show another. If the evidence already shows an event that fits the time, the place and the size of the drop, but no hypothesis describes it correctly, put it in found_cause with the ids of the evidence. This matters more than judging the ideas. Otherwise set found_cause to null.

Set main_cause to the id of the one hypothesis that explains most of the drop, or null if none is proven. In proven_part, rewrite that cause so that it contains only what the evidence shows, without any guess. In affected, list the values from F3 of the groups which that cause touched directly, such as ["fashion"] or ["web", "card"], or ["whole store"] if it touched everyone. Your answer is checked against F3.
"Sales of this group fell" or "this group disappeared" is never a cause. The cause is the event behind it, seen directly in the data: stock at zero, a new price, failed payments, a cut budget, late deliveries, a release, refunds, customers who left. If no query shows such an event for the main cause, write in missing_proof exactly which table to check, for which group, and what to compare. If the event is shown, leave missing_proof empty.
Only if main_cause is null or is just a symptom, give up to {n} follow_ups. First find the group that lost by far the most, and any line of F4 about it that nobody has tested. Then ask what could have changed for that group that nobody has checked yet. Tables that no query has looked at: {unused}.

Reply with JSON only: {{"verdicts": [{{"id": "H1", "verdict": "supported|rejected|unclear", "reason": "..."}}], "main_cause": "H1" or null, "affected": ["..."], "proven_part": "...", "missing_proof": "...", "found_cause": {{"claim": "...", "evidence": ["H2.2"], "reason": "..."}} or null, "follow_ups": [{{"claim": "...", "test": "...", "tables": ["..."]}}]}}"""

REPORTER = """You write the final report for a business reader. Use only the evidence and the skeptic's verdicts.

- cause: one plain sentence that says what changed, where (product, place, platform or channel) and how it lowered revenue. Name the exact product group, place, platform, channel, payment method or customer group. Be specific: if the affected products share a category or brand, name it. If net revenue barely changed, set solved to true and say plainly that there was no real drop. If there was a drop but no cause was proven, set solved to false and say so.
- "Sales of a group fell" is a symptom. If the evidence shows the event behind it, name that event. If it does not, set solved to false.
- Never name an event that the evidence does not show. If payments failed but the reason is unknown, say that payments failed, not why.
- claims: 2 to 4 short facts that prove the cause. Each must list the ids of the evidence it comes from, such as ["H2.1"].
- ruled_out: other suspects and why they are not the main cause, with evidence ids.
- Copy numbers exactly from the cited evidence. Do not calculate new ones. Do not write lakh, crore or million.
- confidence: high only if timing, size and an unaffected comparison group all agree.
- next_step: one practical action.

Reply with JSON only: {"solved": true, "cause": "...", "confidence": "high|medium|low", "claims": [{"text": "...", "evidence": ["..."]}], "ruled_out": [{"text": "...", "evidence": ["..."]}], "next_step": "..."}"""


def briefing(case: dict) -> str:
    text = (f"Question: {case['question']}\nBefore: {case['before_start']} to {case['before_end']}. "
            f"After: {case['after_start']} to {case['after_end']}. Both dates included. The data runs from 2026-01-01 to 2026-06-29.")
    if case["scope"].get("state"):
        text += f"\nThe question is only about customers with state = '{case['scope']['state']}'."
    return text


def reference(case_id: str) -> str:
    """Which warehouse serves which states, with ids."""
    with readonly_connection() as conn:
        rows = conn.execute(sql.SQL("SELECT w.warehouse_id, w.name, string_agg(s.state, ', ' ORDER BY s.state) AS states "
                                    "FROM {0}.warehouses w JOIN {0}.states s USING (warehouse_id) GROUP BY 1, 2 ORDER BY 1")
                            .format(sql.Identifier(case_id))).fetchall()
    return "\n".join(f"  warehouse_id {r['warehouse_id']} = {r['name']}, serves {r['states']}" for r in rows)


def file_of(hypotheses: list[Hypothesis], evidence: list[Evidence]) -> str:
    """The case file: first look, then each hypothesis with its own evidence."""
    parts = ["FIRST LOOK"] + [e.show(40) for e in evidence if e.id.startswith("F")]
    for h in hypotheses:
        parts.append(f"HYPOTHESIS {h.id}: {h.claim}")
        parts += [e.show() for e in evidence if e.id.startswith(h.id + ".")]
    return "\n\n".join(parts)


def too_small(review: Review, evidence: list[Evidence]) -> str:
    """Size is arithmetic, so code checks it. Returns the objection, or nothing if the cause is big enough."""
    if not (review.main_cause or review.found_cause):
        return ""
    by_id = {e.id: e for e in evidence}
    totals = {r["metric"]: float(r["after"] or 0) - float(r["before"] or 0) for r in by_id["F1"].rows}
    if totals["gross_revenue"] > 0.5 * totals["net_revenue"]:
        return ""  # most of the loss is in refunds, which F3 does not show
    groups = [r for r in by_id["F3"].rows if r.get("share_of_drop_pct") is not None]
    named = {a.split(":")[-1].strip().lower() for a in review.affected}
    shares = {r["value"]: float(r["share_of_drop_pct"]) for r in groups if str(r["value"]).lower() in named}
    if not shares or max(shares.values()) >= MIN_SHARE:
        return ""
    largest = sorted(groups, key=lambda r: -float(r["share_of_drop_pct"]))[:5]
    return (f"Size check failed. Your cause touched {', '.join(f'{k} ({v:.0f}% of the drop)' for k, v in shares.items())}. "
            f"That is too small to be the main cause. The groups that explain most of the drop are "
            f"{', '.join(f'{r['split_by']} {r['value']} ({float(r['share_of_drop_pct']):.0f}%)' for r in largest)}. "
            "Large customer groups are often just where most sales are, so look for the group whose own change_pct is unusual. "
            "Read all the evidence about that group again, including queries written to test other ideas. "
            "If it already shows an event there, use found_cause. If not, set main_cause to null and ask for follow_ups about that group. Send the full JSON again.")


def collect_evidence(case: dict, llm: BudgetedLLM, messages: list[dict], prefix: str, limit: int, essential=False) -> list[Evidence]:
    """Asks for queries, runs them safely, and allows one repair of those that failed."""
    allowed = {t.name for t in load_tables(case["case_id"])}
    done: list[Evidence] = []
    try:
        queries = ask_for(Queries, llm, messages, essential=essential).queries[:limit]
        for attempt in (1, 2):
            failed = []
            for q in queries:
                e = Evidence(id=f"{prefix}.{len(done) + 1}", purpose=q.purpose, sql=q.sql)
                try:
                    r = run_sql(q.sql, case["case_id"], allowed)
                    e.columns, e.rows, e.truncated = r.columns, r.rows[:40], r.truncated or len(r.rows) > 40
                except (SQLRejected, psycopg.Error) as error:
                    e.error = explain_error(error)
                    if attempt == 1:
                        failed.append(e)
                        continue
                done.append(e)
            if not failed:
                break
            problems = "\n\n".join(f"{e.sql}\nERROR: {e.error}" for e in failed)
            try:
                queries = ask_for(Queries, llm, messages + [
                    {"role": "user", "content": f"These queries failed. Send corrected versions only, in the same JSON format.\n\n{problems}"}], essential=essential).queries[:len(failed)]
            except (BudgetExceeded, FormatError):
                done += [e.model_copy(update={"id": f"{prefix}.{len(done) + i}"}) for i, e in enumerate(failed, start=1)]
                raise
    except (BudgetExceeded, FormatError) as error:
        if not done:
            done.append(Evidence(id=f"{prefix}.1", purpose="Not tested", sql="", error=str(error)))
    return done


def write_report(case: dict, llm: BudgetedLLM, case_file: str, evidence: list[Evidence], **extra) -> Report:
    """Writes the report and enforces the rules: every claim needs evidence, every number must be in it."""
    by_id = {e.id: e for e in evidence if not e.error}
    messages = [{"role": "system", "content": REPORTER}, {"role": "user", "content": f"{briefing(case)}\n\n{case_file}"}]
    known_dates = [briefing(case)]

    def problems(draft: Draft) -> list[str]:
        found = []
        for c in draft.claims + draft.ruled_out:
            c.evidence = [i for i in c.evidence if i in by_id]
            c.unverified_numbers = unverified_numbers(c.text, [by_id[i] for i in c.evidence], known_dates)
            if not c.evidence:
                found.append(f'"{c.text}" has no valid evidence id.')
            elif c.unverified_numbers:
                found.append(f'"{c.text}" uses {", ".join(c.unverified_numbers)}, which is not in {", ".join(c.evidence)}.')
        if wrong := cause_numbers(draft):
            found.append(f"The cause uses {', '.join(wrong)}, which is not in any evidence.")
        for event in unproven_events(draft.cause, evidence):
            found.append(f"The cause names {event}, but no query checked that it happened. Remove it and state only what is proven.")
        return found

    def cause_numbers(draft: Draft) -> list[str]:
        return unverified_numbers(draft.cause, list(by_id.values()), known_dates)

    draft = ask_for(Draft, llm, messages, essential=True)
    issues = problems(draft)
    if issues:  # one chance to correct the report
        try:
            draft = ask_for(Draft, llm, messages + [
                {"role": "assistant", "content": draft.model_dump_json()},
                {"role": "user", "content": "Fix these problems and send the full JSON again:\n- " + "\n- ".join(issues)}], essential=True)
            problems(draft)
        except FormatError:
            pass  # keep the first draft, with its warnings
    # The rule: no evidence, no claim
    claims, ruled_out = [c for c in draft.claims if c.evidence], [c for c in draft.ruled_out if c.evidence]
    dropped = len(draft.claims) + len(draft.ruled_out) - len(claims) - len(ruled_out)
    guesses = unproven_events(draft.cause, evidence)
    if guesses:
        draft.confidence = "low"
    fields = draft.model_dump() | {"claims": claims, "ruled_out": ruled_out, "solved": draft.solved and bool(claims)}
    return Report(**fields, case_id=case["case_id"], question=case["question"], dropped_claims=dropped,
                  unverified_in_cause=cause_numbers(draft), unproven_events=guesses,
                  evidence=evidence, llm_calls=llm.calls, tokens=llm.tokens, seconds=round(llm.seconds, 1), **extra)


def build_team(llm: BudgetedLLM, start: str = "first_look"):
    def chat(system: str, user: str) -> list[dict]:
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def look(state: State) -> dict:
        return {"evidence": first_look(state["case"]), "round": 1}

    def planner(state: State) -> dict:
        case = state["case"]
        tables = "\n".join(t.text for t in load_tables(case["case_id"]))
        plan = ask_for(Plan, llm, chat(PLANNER.format(n=MAX_IDEAS, tables=tables),
                                       briefing(case) + "\n\n" + file_of([], state["evidence"])), essential=True)
        suggestion = state.get("suggestion")
        ideas = plan.ideas[:MAX_IDEAS - 1 if suggestion else MAX_IDEAS]
        new = [Hypothesis(id=f"H{i}", **idea.model_dump()) for i, idea in enumerate(ideas, start=1)]
        if suggestion:  # the user's idea is tested as hard as any other
            new.append(Hypothesis(id=f"H{len(new) + 1}", claim=suggestion, from_user=True,
                                  test="Check whether this happened when revenue changed, and whether it is big enough. Compare with an unaffected group."))
        return {"hypotheses": new, "pending": new}

    def investigator(task: InvestigatorInput) -> dict:
        case, h = task["case"], task["hypothesis"]
        tables = load_tables(case["case_id"])
        found = retrieve(case["case_id"], f"{h.claim} {h.test}")
        # The whole schema is small. Leaving tables out made an investigator guess a warehouse id
        messages = chat(INVESTIGATOR.format(rules=SQL_RULES, reference=reference(case["case_id"]), context=describe(Context(tables, found.terms))),
                        f"{briefing(case)}\n\nPossible cause: {h.claim}\nTest: {h.test}")
        return {"evidence": collect_evidence(case, llm, messages, h.id, limit=2)}

    def skeptic(state: State) -> dict:
        case, hypotheses, evidence = state["case"], state["hypotheses"], state["evidence"]
        # Look at the SQL itself: a plan may name a table that no query ever used
        known = {t.name for t in load_tables(case["case_id"])}
        unused = sorted(known - tables_in([e for e in evidence if e.id.startswith("H")], known))
        messages = chat(SKEPTIC.format(n=MAX_FOLLOW_UPS, unused=", ".join(unused) or "none"),
                        briefing(case) + "\n\n" + file_of(hypotheses, evidence))
        review = ask_for(Review, llm, messages, effort="medium", essential=True)
        if objection := too_small(review, evidence):
            review = ask_for(Review, llm, messages + [{"role": "assistant", "content": review.model_dump_json()},
                                                      {"role": "user", "content": objection}], effort="medium", essential=True)
            if too_small(review, evidence):  # it insists, but the numbers decide
                for v in review.verdicts:
                    if v.id == review.main_cause:
                        v.verdict, v.reason = "rejected", f"Too small to explain the drop. {v.reason}"
                review.main_cause = review.found_cause = None
                review.proven_part = review.missing_proof = ""
        if review.main_cause not in {h.id for h in hypotheses}:
            review.main_cause = None
        update = {"review": review, "pending": []}
        good = {e.id for e in evidence if not e.error and e.rows}
        cited = [i for i in review.found_cause.evidence if i in good] if review.found_cause else []
        if cited:
            # The numbers beat the ideas. Record it like any other cause, so the report can use it
            new = Hypothesis(id=f"H{len(hypotheses) + 1}", claim=review.found_cause.claim, from_skeptic=True,
                             test=f"Found by the skeptic in {', '.join(cited)}")
            review.verdicts.append(Verdict(id=new.id, verdict="supported", reason=f"{review.found_cause.reason} Shown by {', '.join(cited)}.".strip()))
            review.main_cause, review.proven_part = new.id, review.found_cause.claim
            return update | {"hypotheses": [new]}
        ideas = review.follow_ups
        if review.main_cause and review.missing_proof.strip():
            # A favourite without proof of the event itself goes back to an investigator first
            favourite = next(h for h in hypotheses if h.id == review.main_cause)
            ideas = [Idea(claim=favourite.claim, test=review.missing_proof, tables=favourite.tables), *ideas]
        if ideas and state["round"] < MAX_ROUNDS:
            start = len(hypotheses) + 1
            new = [Hypothesis(id=f"H{i}", **idea.model_dump())
                   for i, idea in enumerate(ideas[:MAX_FOLLOW_UPS], start=start)]
            update |= {"hypotheses": new, "pending": new, "round": state["round"] + 1}
        return update

    def reporter(state: State) -> dict:
        review = state["review"]
        verdicts = "\n".join(f"{v.id}: {v.verdict}. {v.reason}" for v in review.verdicts)
        case_file = (f"{file_of(state['hypotheses'], state['evidence'])}\n\n"
                     f"SKEPTIC\n{verdicts}\nMain cause: {review.main_cause or 'none proven'}\nWhat is proven: {review.proven_part}")
        return {"report": write_report(state["case"], llm, case_file, state["evidence"], hypotheses=state["hypotheses"],
                                       verdicts=review.verdicts, rounds=state["round"], main_cause=review.main_cause)}

    def assign(state: State):
        """One investigator per open hypothesis, all at the same time."""
        if not state["pending"]:
            return "reporter"
        return [Send("investigator", {"case": state["case"], "hypothesis": h}) for h in state["pending"]]

    graph = StateGraph(State)
    for name, node in (("first_look", look), ("planner", planner), ("investigator", investigator),
                       ("skeptic", skeptic), ("reporter", reporter)):
        graph.add_node(name, node)
    graph.add_edge(START, start)
    graph.add_edge("first_look", "planner")
    graph.add_conditional_edges("planner", assign, ["investigator", "reporter"])
    graph.add_edge("investigator", "skeptic")
    graph.add_conditional_edges("skeptic", assign, ["investigator", "reporter"])
    graph.add_edge("reporter", END)
    return graph.compile()


def get_case(case_id: str) -> dict:
    with readonly_connection() as conn:
        case = conn.execute("SELECT * FROM catalog.cases WHERE case_id = %s", [case_id]).fetchone()
    if case is None:
        raise KeyError(case_id)
    return case


def investigate(case_id: str, llm, on_step=lambda agent, update: None, suggestion: str | None = None) -> Report:
    """Runs the whole team on one case. on_step is called after each agent finishes."""
    case = get_case(case_id)
    report = None
    for update in build_team(BudgetedLLM(llm)).stream({"case": case, "suggestion": suggestion, "hypotheses": [], "evidence": [], "pending": []},
                                                      stream_mode="updates"):
        for agent, change in update.items():
            on_step(agent, change)
            report = change.get("report", report)
    return report


def judge_again(old: Report, llm) -> Report:
    """Runs only the skeptic and the reporter on evidence that was already collected.

    A cheap way to test a change in how evidence is judged: about 3 model calls instead of 14.
    """
    state = {"case": get_case(old.case_id), "hypotheses": old.hypotheses, "pending": [], "round": MAX_ROUNDS,
             "evidence": first_look(get_case(old.case_id)) + [e for e in old.evidence if not e.id.startswith("F")]}
    return build_team(BudgetedLLM(llm), start="skeptic").invoke(state)["report"]
