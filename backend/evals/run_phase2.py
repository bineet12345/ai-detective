"""Asks the agent all 20 questions and marks the answers.

python -m evals.run_phase2          continues where the last run stopped
python -m evals.run_phase2 --fresh  starts again

A question passes when the rows the agent found contain the correct values.
Results are saved after each question, so a usage limit never loses progress.
"""
import argparse
import json
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from app.agent.analyst import ask, as_text
from app.agent.llm import LLM, LLMError
from app.agent.retriever import load_tables
from app.agent.sql_tool import run_sql
from app.config import settings

from .questions import QUESTIONS

RESULTS = Path(__file__).parent / "results"


def same(expected, actual) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected == actual
    if isinstance(expected, int) and isinstance(actual, (int, float, Decimal)):
        return float(actual) == expected  # counts must be exact
    if isinstance(expected, (float, Decimal)) and isinstance(actual, (int, float, Decimal)):
        return abs(float(expected) - float(actual)) <= max(0.051, 1e-6 * abs(float(expected)))  # rounding is fine
    return as_text(expected).strip().lower() == as_text(actual).strip().lower()


def matches(gold: list[dict], rows: list[dict]) -> bool:
    """Same number of rows, and every correct row is found. Extra columns are allowed."""
    if len(gold) != len(rows):
        return False
    left = [list(r.values()) for r in rows]
    for g in gold:
        hit = next((r for r in left if all(any(same(v, x) for x in r) for v in g.values())), None)
        if hit is None:
            return False
        left.remove(hit)
    return True


def mark(gold_sql: str | None, case_id: str, answer) -> bool:
    if gold_sql is None:
        return answer.status == "cannot_answer"
    if answer.status != "answered":
        return False
    return matches(run_sql(gold_sql, case_id, {t.name for t in load_tables(case_id)}).rows, answer.rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    file = RESULTS / f"phase2_{re.sub(r'[^a-zA-Z0-9.-]+', '-', settings.llm_model)}.json"
    done = {} if args.fresh or not file.exists() else json.loads(file.read_text(encoding="utf-8"))
    try:
        llm = LLM()
        for qid, case_id, question, gold in QUESTIONS:
            if qid in done:
                continue
            answer = ask(case_id, question, llm)
            done[qid] = {"passed": mark(gold, case_id, answer), **answer.model_dump(mode="json", exclude={"rows", "columns"}),
                         "rows": answer.model_dump(mode="json")["rows"][:10]}
            file.write_text(json.dumps(done, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"{qid} {'PASS' if done[qid]['passed'] else 'FAIL'}  {question}\n       {answer.answer}")
    except LLMError as e:
        print(f"\nStopped: {e}\nYour progress is saved. Run the same command later to continue.")
    if not done:
        sys.exit(1)

    results = list(done.values())
    n = len(results)
    print(f"\nModel            {settings.llm_model}")
    print(f"Correct          {sum(r['passed'] for r in results)}/{n}" + ("" if n == len(QUESTIONS) else f"  ({len(QUESTIONS) - n} still to run)"))
    print(f"Fixed own error  {sum(r['passed'] and any(s['error'] for s in r['steps']) for r in results)}")
    print(f"Unverified nums  {sum(bool(r['unverified_numbers']) for r in results)} answers")
    print(f"Average cost     {sum(r['llm_calls'] for r in results) / n:.1f} calls, {sum(r['tokens'] for r in results) / n:,.0f} tokens")
    print(f"Status           {dict(Counter(r['status'] for r in results))}")
    failed = [q for q, r in done.items() if not r["passed"]]
    print(f"Failed           {', '.join(failed) or 'none'}\nDetails          evals/results/{file.name}")


if __name__ == "__main__":
    main()
