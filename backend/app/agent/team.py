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
MAX_ROUNDS = 2


# ---------- what each agent must return ----------
class Idea(BaseModel):
    claim: str
    test: str
    tables: list[str] = []


class Hypothesis(Idea):
    id: str
    from_user: bool = False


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


class Review(BaseModel):
    verdicts: list[Verdict]
    main_cause: str | None = None  # a hypothesis id
    proven_part: str = ""  # the main cause, cut down to what the evidence shows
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
- Go through the tables below one by one. For each, think what change in it could produce exactly the pattern in the first look.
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
- Aggregate. Return at most 12 rows per query.

{context}

Reply with JSON only: {{"queries": [{{"purpose": "...", "sql": "..."}}]}}"""

SKEPTIC = """You are the skeptic. Others suggested causes for a revenue change and collected evidence. Attack each idea and accept only what the evidence proves.

First check the question itself. If net revenue barely changed, there was no real drop: set main_cause to null and ask for nothing more.

For each hypothesis ask:
1. Did it really happen, according to the numbers? If the query failed or does not test the claim, the verdict is "unclear".
2. Did it start when revenue changed?
3. Is it big enough? A real change in something that brings little revenue is a coincidence, not the cause. Compare its size with the total drop.
4. Is every part of the claim shown? If the evidence proves only the effect, and not the event that is said to have caused it, the event is a guess.
5. Is it a cause or only a symptom of something deeper? If it is a symptom, ask for a follow-up on the deeper reason.
6. Would another explanation fit better? Were the comparison weeks themselves unusual?

Set main_cause to the id of the one hypothesis that explains most of the drop, or null if none is proven. In proven_part, rewrite that cause so that it contains only what the evidence shows, without any guess.
Only if main_cause is null or is just a symptom, give up to {n} follow_ups. First find the group that lost by far the most. Then ask what could have changed for that group that nobody has checked yet. Tables that no query has looked at: {unused}.

Reply with JSON only: {{"verdicts": [{{"id": "H1", "verdict": "supported|rejected|unclear", "reason": "..."}}], "main_cause": "H1" or null, "proven_part": "...", "follow_ups": [{{"claim": "...", "test": "...", "tables": ["..."]}}]}}"""

REPORTER = """You write the final report for a business reader. Use only the evidence and the skeptic's verdicts.

- cause: one plain sentence that says what changed, where (product, place, platform or channel) and how it lowered revenue. Name the exact product group, place, platform, channel, payment method or customer group. Be specific: if the affected products share a category or brand, name it. If net revenue barely changed, set solved to true and say plainly that there was no real drop. If there was a drop but no cause was proven, set solved to false and say so.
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


def file_of(hypotheses: list[Hypothesis], evidence: list[Evidence]) -> str:
    """The case file: first look, then each hypothesis with its own evidence."""
    parts = ["FIRST LOOK"] + [e.show(40) for e in evidence if e.id.startswith("F")]
    for h in hypotheses:
        parts.append(f"HYPOTHESIS {h.id}: {h.claim}")
        parts += [e.show() for e in evidence if e.id.startswith(h.id + ".")]
    return "\n\n".join(parts)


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


def build_team(llm: BudgetedLLM):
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
        allowed = {t.name for t in tables}
        found = retrieve(case["case_id"], f"{h.claim} {h.test}")
        # Trust the plan's table list. Fall back to search if it named none
        wanted = {n.lower() for n in h.tables} & allowed
        chosen = tuple(t for t in tables if t.name in wanted | {"orders"}) if wanted else found.tables
        messages = chat(INVESTIGATOR.format(rules=SQL_RULES, context=describe(Context(chosen, found.terms))),
                        f"{briefing(case)}\n\nPossible cause: {h.claim}\nTest: {h.test}")
        return {"evidence": collect_evidence(case, llm, messages, h.id, limit=2)}

    def skeptic(state: State) -> dict:
        case, hypotheses, evidence = state["case"], state["hypotheses"], state["evidence"]
        # Look at the SQL itself: a plan may name a table that no query ever used
        known = {t.name for t in load_tables(case["case_id"])}
        unused = sorted(known - tables_in([e for e in evidence if e.id.startswith("H")], known))
        review = ask_for(Review, llm, chat(SKEPTIC.format(n=MAX_FOLLOW_UPS, unused=", ".join(unused) or "none"),
                                           briefing(case) + "\n\n" + file_of(hypotheses, evidence)),
                         effort="medium", essential=True)
        if review.main_cause not in {h.id for h in hypotheses}:
            review.main_cause = None
        update = {"review": review, "pending": []}
        if review.follow_ups and state["round"] < MAX_ROUNDS:
            start = len(hypotheses) + 1
            new = [Hypothesis(id=f"H{i}", **idea.model_dump())
                   for i, idea in enumerate(review.follow_ups[:MAX_FOLLOW_UPS], start=start)]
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
    graph.add_edge(START, "first_look")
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
