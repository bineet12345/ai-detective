"""Sends the detective team to work on a case.

python -m app.investigate case_04            shows the work and the report
python -m app.investigate case_04 --queries  also prints the SQL behind each piece of evidence
python -m app.investigate case_04 --solo     uses one agent instead of the team
"""
import argparse
import sys

from .agent.llm import LLM, LLMError
from .agent.solo import investigate_alone
from .agent.team import Report, investigate


def show_step(agent: str, change: dict) -> None:
    if agent == "first_look":
        print("\nFIRST LOOK\n" + change["evidence"][0].show(), flush=True)
    elif agent == "planner":
        print("\nPLANNER suggests")
        for h in change["hypotheses"]:
            print(f"  {h.id} {h.claim}", flush=True)
    elif agent == "investigator":
        for e in change["evidence"]:
            print("\nINVESTIGATOR\n" + e.show(8), flush=True)
    elif agent == "skeptic":
        print("\nSKEPTIC")
        for v in change["review"].verdicts:
            print(f"  {v.id} {v.verdict.upper()}: {v.reason}")
        for h in change.get("hypotheses", []):
            print(f"  {'finds in the numbers' if h.from_skeptic else 'asks for more proof'} -> {h.id} {h.claim}")
        sys.stdout.flush()


def show_report(r: Report) -> None:
    print(f"\n{'=' * 70}\n{r.question}\n\n{'CAUSE' if r.solved else 'NOT SOLVED'}: {r.cause}\nConfidence: {r.confidence}")
    if r.unverified_in_cause:
        print(f"Warning: not verified in the cause: {', '.join(r.unverified_in_cause)}")
    if r.unproven_events:
        print(f"Warning: no query checked {', '.join(r.unproven_events)}")
    for title, claims in (("\nWhy we believe it", r.claims), ("\nRuled out", r.ruled_out)):
        if claims:
            print(title)
        for c in claims:
            warning = f"  (not verified: {', '.join(c.unverified_numbers)})" if c.unverified_numbers else ""
            print(f"  - {c.text} [{', '.join(c.evidence)}]{warning}")
    if r.next_step:
        print(f"\nNext step: {r.next_step}")
    if r.dropped_claims:
        print(f"\n{r.dropped_claims} claim(s) removed because they had no evidence.")
    print(f"\n[{r.llm_calls} model calls, {r.tokens:,} tokens, {r.rounds} round(s)]")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("case_id")
    parser.add_argument("--queries", action="store_true")
    parser.add_argument("--solo", action="store_true")
    args = parser.parse_args()
    try:
        report = (investigate_alone if args.solo else investigate)(args.case_id, LLM(), show_step)
    except LLMError as e:
        sys.exit(f"\n{e}")
    except KeyError:
        sys.exit(f"No case called {args.case_id}. Use case_01 to case_16.")
    show_report(report)
    if args.queries:
        for e in report.evidence:
            print(f"\n[{e.id}] {e.purpose}\n{e.sql}")


if __name__ == "__main__":
    main()
