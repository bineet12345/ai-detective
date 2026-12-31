"""Finished investigations, kept as files so they can be replayed without calling the model.

Live runs from the web page are saved in backend/saved. Reports from the test runs in
backend/evals/results are used when a case has no live run yet.
"""
import json
import re
from pathlib import Path

from .agent.team import Report

ROOT = Path(__file__).parent.parent
SAVED = ROOT / "saved"
RESULTS = ROOT / "evals" / "results"


def save_report(report: Report) -> None:
    SAVED.mkdir(exist_ok=True)
    (SAVED / f"{report.case_id}.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")


def _test_runs() -> list[Path]:
    """Team runs: the larger model first, then the newest version of the agents."""
    files = [f for pattern in ("team*_*.json", "phase3_*.json") for f in RESULTS.glob(pattern)]
    version = lambda f: int(m[1]) if (m := re.match(r"team-v(\d+)_", f.name)) else 1
    return sorted(files, key=lambda f: ("120b" not in f.name, -version(f), f.name))


def _find(case_id: str) -> dict | None:
    live = SAVED / f"{case_id}.json"
    if live.exists():
        return json.loads(live.read_text(encoding="utf-8"))
    for file in _test_runs():
        found = json.loads(file.read_text(encoding="utf-8")).get(case_id)
        if found:
            return found
    return None


def has_report(case_id: str) -> bool:
    return _find(case_id) is not None


def load_report(case_id: str) -> Report | None:
    found = _find(case_id)
    return Report.model_validate(found) if found else None
