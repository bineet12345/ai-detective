"""The baseline: ONE agent doing the whole investigation, to see if the team is worth its cost.

The comparison is fair: same model, same first look, same tables, same SQL safety,
same reporting rules. It only lacks the planner, the parallel work and the skeptic.
"""
from .analyst import SQL_RULES
from .first_look import first_look
from .llm import BudgetedLLM
from .retriever import load_tables
from .team import Report, briefing, collect_evidence, file_of, get_case, write_report

MAX_QUERIES = 6

SOLO = """You are a data analyst at an Indian online store. Find out why revenue changed. Write up to {n} PostgreSQL SELECT queries that will let you find the cause and rule out other explanations.

Rules:
{rules}
- Compare the two periods in one row per group, with column names starting with before_ and after_, and a change_pct column when useful.
- Prefer groups a manager would recognise, such as category, brand, city or channel, over long lists of products.
- Aggregate. Return at most 12 rows per query.

Tables:
{tables}

Reply with JSON only: {{"queries": [{{"purpose": "...", "sql": "..."}}]}}"""


def investigate_alone(case_id: str, llm, on_step=lambda agent, update: None) -> Report:
    case, budget = get_case(case_id), BudgetedLLM(llm)
    evidence = first_look(case)
    on_step("first_look", {"evidence": evidence})
    tables = "\n".join(t.text for t in load_tables(case_id))
    messages = [{"role": "system", "content": SOLO.format(n=MAX_QUERIES, rules=SQL_RULES, tables=tables)},
                {"role": "user", "content": f"{briefing(case)}\n\n{file_of([], evidence)}"}]
    found = collect_evidence(case, budget, messages, "S1", limit=MAX_QUERIES, essential=True)
    on_step("investigator", {"evidence": found})
    case_file = file_of([], evidence) + "\n\nYOUR QUERIES\n\n" + "\n\n".join(e.show() for e in found)
    return write_report(case, budget, case_file, evidence + found, system="solo")
