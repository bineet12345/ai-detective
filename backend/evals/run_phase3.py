"""Sends the team to all 10 cases and marks the causes they report.

python -m evals.run_phase3                 continues where the last run stopped
python -m evals.run_phase3 --only case_04  runs or repeats one case
python -m evals.run_phase3 --fresh         starts again

Marking is simple on purpose: the one-sentence cause must name what changed and
where. Saved reports are marked again on every run, without calling the model. Always read the reports too. Phase 4 brings stricter marking.
"""
import argparse
import json
import re
from pathlib import Path

from app.agent.llm import LLM, FormatError, LLMError
from app.agent.team import Report, investigate
from app.config import settings

RESULTS = Path(__file__).parent / "results"

# Every pattern must be found in the cause
MUST_MENTION = {
    "case_01": ["stock|inventor", "electronic|bhubaneswar|warehouse 1"],
    "case_02": ["price", "electronic", "increas|rais|rose|rise|higher|hike|jump"],
    "case_03": ["paid.?search", "spend|budget|cut|reduc|marketing"],
    "case_04": ["upi", "android", "fail"],
    "case_05": ["ios", r"checkout|release|6\.2|update|address form"],
    "case_06": ["deliver|shipping|late|delay", "mumbai|warehouse 3"],
    "case_07": ["voltix", "refund|defect|return|quality"],
    "case_08": ["competitor|rival|bazaarnow", "electronic", "price|cheap|undercut"],
    "case_09": ["business", "customer|buyer|account", "stop|left|churn|inactive|lost|no longer|ceased"],
    "case_10": ["sale", "end|over|after|finish|return|normal"],
}


def is_correct(report: Report) -> bool:
    return report.solved and all(re.search(p, report.cause, re.IGNORECASE) for p in MUST_MENTION[report.case_id])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--only")
    args = parser.parse_args()
    if args.only and args.only not in MUST_MENTION:
        parser.error("use case_01 to case_10")
    RESULTS.mkdir(exist_ok=True)
    file = RESULTS / f"phase3_{re.sub(r'[^a-zA-Z0-9.-]+', '-', settings.llm_model)}.json"
    done = {} if args.fresh or not file.exists() else json.loads(file.read_text(encoding="utf-8"))
    if args.only:
        done.pop(args.only, None)
    try:
        llm = LLM()
        for case_id in [args.only] if args.only else MUST_MENTION:
            if case_id in done:
                continue
            print(f"{case_id} investigating ...", flush=True)
            try:
                report = investigate(case_id, llm)
            except FormatError as e:
                print(f"{case_id} SKIPPED, it will be tried again next time. {e}")
                continue
            done[case_id] = {"correct": is_correct(report), **report.model_dump(mode="json")}
            file.write_text(json.dumps(dict(sorted(done.items())), indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"{case_id} {'CORRECT' if done[case_id]['correct'] else 'WRONG  '} {report.cause}")
    except LLMError as e:
        print(f"\nStopped: {e}\nFinished cases are saved. Run the same command later to continue.")
    if not done:
        return
    for r in done.values():
        r["correct"] = is_correct(Report.model_validate(r))
    file.write_text(json.dumps(dict(sorted(done.items())), indent=2, ensure_ascii=False), encoding="utf-8")
    results = list(done.values())
    n = len(results)
    claims = [c for r in results for c in r["claims"] + r["ruled_out"]]
    print(f"\nModel             {settings.llm_model}")
    print(f"Correct cause     {sum(r['correct'] for r in results)}/{n}" + ("" if n == 10 else f"  ({10 - n} still to run)"))
    print(f"Claims            {len(claims)} kept, {sum(r['dropped_claims'] for r in results)} dropped for having no evidence")
    print(f"Unverified nums   {sum(bool(c['unverified_numbers']) for c in claims)} claims")
    print(f"Needed 2 rounds   {sum(r['rounds'] > 1 for r in results)}")
    print(f"Average cost      {sum(r['llm_calls'] for r in results) / n:.1f} calls, {sum(r['tokens'] for r in results) / n:,.0f} tokens")
    print(f"Wrong             {', '.join(sorted(c for c, r in done.items() if not r['correct'])) or 'none'}\nReports           evals/results/{file.name}")


if __name__ == "__main__":
    main()
