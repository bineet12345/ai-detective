"""The baseline: ONE agent doing the whole investigation, to see if the team is worth its cost.

The comparison is fair: same model, same first look, same tables, same SQL safety,
same reporting rules. It only lacks the planner, the parallel work and the skeptic.
"""
from .analyst import SQL_RULES
from .first_look import first_look
from .llm import BudgetedLLM
from .retriever import load_tables
from .team import Report, briefing, collect_evidence, file_of, get_case, reference, write_report

MAX_QUERIES = 6

SOLO = """You are a data analyst at an Indian online store. Find out why revenue changed. Write up to {n} PostgreSQL SELECT queries that will let you find the cause and rule out other explanations.

Rules:
{rules}
- F4 lists the largest changes found in every table. It mixes real causes with coincidences: prefer changes that fit where revenue was lost (F3) and that touch enough revenue. "rows" is how many entries a table received, not how many products or orders there are: new rows in a table that records changes mean that something was changed, so look up the old and the new value. A positive change_pct is a rise, a negative one is a fall.
- Compare the two periods in one row per group, with column names starting with before_ and after_, and a change_pct column when useful.
- Prefer groups a manager would recognise, such as category, brand, city or channel, over long lists of products.
- Aggregate. Return at most 12 rows per query. Never return one row per day: from a daily table, compare the average or the lowest value before and after.
- If only one place, category or channel is affected, filter or group by it. A total over everything hides the change.
- Never guess an id. Use this list, or join by name.
{reference}

Tables:
{tables}

Reply with JSON only: {{"queries": [{{"purpose": "...", "sql": "..."}}]}}"""


def investigate_alone(case_id: str, llm, on_step=lambda agent, update: None) -> Report:
    case, budget = get_case(case_id), BudgetedLLM(llm)
    evidence = first_look(case)
    on_step("first_look", {"evidence": evidence})
    tables = "\n".join(t.text for t in load_tables(case_id))
    messages = [{"role": "system", "content": SOLO.format(n=MAX_QUERIES, rules=SQL_RULES, reference=reference(case_id), tables=tables)},
                {"role": "user", "content": f"{briefing(case)}\n\n{file_of([], evidence)}"}]
    found = collect_evidence(case, budget, messages, "S1", limit=MAX_QUERIES, essential=True)
    on_step("investigator", {"evidence": found})
    case_file = file_of([], evidence) + "\n\nYOUR QUERIES\n\n" + "\n\n".join(e.show() for e in found)
    return write_report(case, budget, case_file, evidence + found, system="solo")
