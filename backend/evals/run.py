"""Runs investigations on all 16 cases and saves the reports.

python -m evals.run                 the team, continuing where it stopped
python -m evals.run --solo          the single-agent baseline
python -m evals.run --only case_04  runs or repeats one case
python -m evals.run --fresh         starts again

See the comparison with: python -m evals.report
"""
import argparse
import json
import re
from pathlib import Path

from app.agent.llm import LLM, FormatError, LLMError
from app.agent.solo import investigate_alone
from app.agent.team import Report, investigate
from app.config import settings

from .marking import KEY, points

RESULTS = Path(__file__).parent / "results"
LABEL = {2: "EXACT  ", 1: "PARTIAL", 0: "WRONG  "}


def results_file(system: str, model: str) -> Path:
    return RESULTS / f"{system}_{re.sub(r'[^a-zA-Z0-9.-]+', '-', model)}.json"


def load(file: Path) -> dict[str, dict]:
    if not file.exists() and file.name.startswith("team_"):
        file = file.with_name(file.name.replace("team_", "phase3_", 1))  # keep the reports from Phase 3
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--solo", action="store_true")
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--only", choices=list(KEY))
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    system = "solo" if args.solo else "team"
    file = results_file(system, settings.llm_model)
    done = {} if args.fresh and not args.only else load(file)
    if args.only:
        done.pop(args.only, None)
    todo = [args.only] if args.only else [c for c in KEY if c not in done]
    print(f"{system} with {settings.llm_model}: {len(done)} saved, {len(todo)} to run", flush=True)
    try:
        llm = LLM()
        for case_id in todo:
            print(f"{case_id} investigating ...", flush=True)
            try:
                report = (investigate_alone if args.solo else investigate)(case_id, llm)
            except FormatError as e:
                print(f"{case_id} SKIPPED, it will be tried again next time. {e}")
                continue
            done[case_id] = report.model_dump(mode="json")
            file.write_text(json.dumps(dict(sorted(done.items())), indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"{case_id} {LABEL[points(report)]} {report.cause}", flush=True)
    except LLMError as e:
        print(f"\nStopped: {e}\nFinished cases are saved. Run the same command later to continue.")
    from .report import main as show
    show()


if __name__ == "__main__":
    main()
