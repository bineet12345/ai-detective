"""Judges saved evidence again, without collecting it again. Prints only; saves nothing.

python -m evals.rejudge case_02

Use it to check a change to the skeptic or reporter for about 3 model calls. It never counts
as a result: the score comes from full runs with python -m evals.run
"""
import json
import re
import sys

from app.agent.llm import LLM, LLMError
from app.agent.team import Report, judge_again
from app.investigate import show_report

from .marking import KEY, points
from .run import LABEL, RESULTS


def newest(case_id: str) -> tuple[str, Report] | None:
    version = lambda f: int(m[1]) if (m := re.match(r"team-v(\d+)_", f.name)) else 1
    for file in sorted(RESULTS.glob("team-v*_*.json"), key=version, reverse=True):
        saved = json.loads(file.read_text(encoding="utf-8"))
        if case_id in saved:
            return file.name, Report.model_validate(saved[case_id])
    return None


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in KEY:
        sys.exit("Usage: python -m evals.rejudge case_02")
    found = newest(sys.argv[1])
    if found is None:
        sys.exit("No saved evidence for this case yet.")
    name, old = found
    print(f"Evidence from {name}\nBefore: {LABEL[points(old)].strip()}: {old.cause}", flush=True)
    try:
        report = judge_again(old, LLM())
    except LLMError as e:
        sys.exit(f"Stopped: {e}")
    print("\nSKEPTIC")
    for v in report.verdicts:
        print(f"  {v.id} {v.verdict.upper()}: {v.reason}")
    show_report(report)
    print(f"\nAfter: {LABEL[points(report)].strip()}. This is a check, not a result.")


if __name__ == "__main__":
    main()
