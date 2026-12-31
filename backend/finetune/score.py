"""Marks the SQL that the small model wrote on Kaggle, by running it on the real database.

python -m finetune.score path/to/predictions.json

A query passes when it returns the same values as the correct query. It goes through the
same safety locks as the agents' SQL. This uses no model calls, so it is free.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

import psycopg

from app.agent.retriever import load_tables
from app.agent.sql_tool import SQLRejected, explain_error, run_sql
from evals.report import table
from evals.run_phase2 import matches

HERE = Path(__file__).parent
GROUPS = {"hand_written": "Hand-written questions", "known_type": "Trained types, new values", "new_type": "Types never trained on"}


def clean(text: str) -> str:
    """Models often wrap SQL in a code block. That is not a mistake in the SQL."""
    block = re.search(r"```(?:sql)?\s*(.*?)(?:```|$)", text, re.DOTALL | re.IGNORECASE)
    return (block[1] if block else text).strip()


def check(example: dict, answer: str) -> str:
    known = {t.name for t in load_tables(example["case_id"])}
    try:
        got = run_sql(clean(answer), example["case_id"], known)
    except (SQLRejected, psycopg.Error) as e:
        return "error: " + explain_error(e)[:160]
    gold = run_sql(example["sql"], example["case_id"], known).rows
    return "correct" if matches(gold, got.rows) else "wrong result"


def large_model() -> dict[str, str]:
    """The large model answered the hand-written questions in Phase 2, so reuse those marks."""
    for file in sorted((HERE.parent / "evals" / "results").glob("phase2_*120b.json")):
        saved = json.loads(file.read_text(encoding="utf-8"))
        return {k: "correct" if v["passed"] else "wrong result" for k, v in saved.items()}
    return {}


def main() -> None:
    if len(sys.argv) != 2 or not Path(sys.argv[1]).exists():
        sys.exit("Usage: python -m finetune.score finetune/predictions.json")
    run = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    test = [json.loads(line) for line in (HERE / "data" / "test.jsonl").read_text(encoding="utf-8").splitlines()]
    marks: dict[str, dict[str, str]] = {}
    for name, answers in run["answers"].items():
        marks[name] = {e["id"]: check(e, answers[e["id"]]) for e in test if e["id"] in answers}
    if large := large_model():
        marks["large model (120B, API)"] = {e["id"]: large[e["id"]] for e in test if e["id"] in large}

    rows = []
    for group, title in GROUPS.items():
        ids = [e["id"] for e in test if e["group"] == group]
        cells = []
        for m in marks.values():
            done = [m[i] for i in ids if i in m]
            cells.append(f"{sum(x == 'correct' for x in done)}/{len(done)}" if done else "-")
        rows.append([title, *cells])
    small = [n for n in marks if not n.startswith("large")]
    rows.append(["SQL that failed to run", *(str(sum(x.startswith("error") for x in m.values())) if n in small else "-" for n, m in marks.items())])
    result = table(["Correct answers", *marks], rows)
    about = run.get("about", {})
    facts = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in about.items())
    print(f"\n{result}\n\n{facts}")

    tuned = marks.get("small model, tuned", {})
    failed = Counter(e["type"] for e in test if tuned.get(e["id"], "correct") != "correct")
    if failed:
        print("\nWhere the tuned model still fails: " + ", ".join(f"{t} ({n})" for t, n in failed.most_common()))
    (HERE / "RESULTS.md").write_text(f"# Fine-tuning results\n\n{result}\n\n{facts}\n", encoding="utf-8")
    details = [{"id": e["id"], "type": e["type"], "question": e["question"], "correct_sql": e["sql"],
                **{n: {"mark": marks[n].get(e["id"]), "sql": clean(run["answers"][n].get(e["id"], ""))} for n in run["answers"]}} for e in test]
    (HERE / "details.json").write_text(json.dumps(details, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nSaved to finetune/RESULTS.md. Every query is in finetune/details.json")


if __name__ == "__main__":
    main()
