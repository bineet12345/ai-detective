"""Compares every saved run. No model calls, so it is free to run.

python -m evals.report    prints the table and writes evals/RESULTS.md
"""
from pathlib import Path

from app.agent.evidence import unproven_events
from app.agent.team import Report

from .marking import FRESH, KEY, points
from .run import RESULTS, VERSION, load

OUTPUT = Path(__file__).parent / "RESULTS.md"
SYMBOL = {2: "exact", 1: "partial", 0: "wrong"}


def right_but_unsure(report: Report) -> bool:
    """Named the right cause, but reported it as not proven. Still marked wrong; counted only for information."""
    return KEY[report.case_id] is not None and points(report) == 0 and not report.solved \
        and points(report.model_copy(update={"solved": True})) > 0


def sentences(runs: dict[str, list[Report]]) -> str:
    """Finished sentences for a resume or README, written only when all cases have been run."""
    full = {name.split(",")[0]: reports for name, reports in runs.items() if len(reports) == len(KEY)}
    team = next((n for n in full if n == f"team {VERSION}"), None)
    if not team:
        done = next((len(rs) for n, rs in runs.items() if n.startswith(f"team {VERSION},")), 0)
        return f"Final test: {done} of {len(KEY)} cases finished. Continue with: python -m evals.run"
    exact = lambda name: sum(points(r) == 2 for r in full[name])
    some = lambda name: sum(points(r) > 0 for r in full[name])
    text = f"Found the exact cause in {exact(team)} of {len(KEY)} cases, and at least part of it in {some(team)}"
    solo = f"solo {VERSION}"
    if solo in full:
        return f"{text}. A single agent found the exact cause in {exact(solo)}, and at least part of it in {some(solo)}."
    return f"{text}.\nTo compare it with a single agent: python -m evals.run --solo"


def summary(reports: list[Report]) -> dict[str, str]:
    n = len(reports)
    marks = {r.case_id: points(r) for r in reports}
    fresh = [c for c in marks if c in FRESH]
    calm = [c for c in marks if KEY[c] is None]
    claims = [c for r in reports for c in r.claims + r.ruled_out]
    queries = [e for r in reports for e in r.evidence if not e.id.startswith("F") and e.sql]
    return {
        "Cases run": f"{n}/{len(KEY)}",
        "Exact cause": f"{sum(m == 2 for m in marks.values())}/{n}",
        "Exact or partial": f"{sum(m > 0 for m in marks.values())}/{n}",
        "Right cause, but not confirmed": f"{sum(map(right_but_unsure, reports))}/{n}",
        "Exact on fresh cases": f"{sum(marks[c] == 2 for c in fresh)}/{len(fresh)}" if fresh else "-",
        "False alarms": f"{sum(marks[c] == 0 for c in calm)}/{len(calm)}" if calm else "-",
        "Guessed an event": f"{sum(bool(unproven_events(r.cause, r.evidence)) for r in reports)}/{n}",
        "Claims with unverified numbers": f"{sum(bool(c.unverified_numbers) for c in claims)}/{len(claims)}",
        "Queries that failed": f"{sum(bool(e.error) for e in queries)}/{len(queries)}",
        "Average model calls": f"{sum(r.llm_calls for r in reports) / n:.1f}",
        "Average tokens": f"{sum(r.tokens for r in reports) / n:,.0f}",
    }


def table(header: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in [header] + rows) for i in range(len(header))]
    line = lambda r: "| " + " | ".join(c.ljust(w) for c, w in zip(r, widths)) + " |"
    return "\n".join([line(header), "|" + "|".join("-" * (w + 2) for w in widths) + "|"] + [line(r) for r in rows])


def main() -> None:
    names = sorted((f.stem for p in ("team*_*.json", "solo*_*.json", "phase3_*.json") for f in RESULTS.glob(p)), reverse=True)
    runs = {}
    for name in names:
        saved = load(RESULTS / f"{name}.json")
        if saved:
            system, model = name.split("_", 1)
            system = {"phase3": "team v1", "team": "team v1"}.get(system, system.replace("-", " "))
            runs[f"{system}, {model.removeprefix('openai-')}"] = [Report.model_validate(r) for r in saved.values()]
    if not runs:
        print("No results yet. Run: python -m evals.run")
        return
    stats = {name: summary(reports) for name, reports in runs.items()}
    metrics = list(next(iter(stats.values())))
    overall = table(["Measure", *stats], [[m, *(s[m] for s in stats.values())] for m in metrics])
    marks = {name: {r.case_id: SYMBOL[points(r)] for r in reports} for name, reports in runs.items()}
    cases = table(["Case", *marks], [[c + (" (no real drop)" if KEY[c] is None else ""), *(m.get(c, "-") for m in marks.values())] for c in KEY])
    note = "Only compare runs that cover the same cases."
    final = sentences(runs)
    print(f"\n{overall}\n\n{cases}\n\n{note}\n\n{final}\n")
    OUTPUT.write_text(f"# Results\n\n{final}\n\n{overall}\n\n## Each case\n\n{cases}\n\n"
                      "Exact = the right event with every detail. Partial = the right event with some details. "
                      "\"Right cause, but not confirmed\" counts as wrong: the report named the cause but said it was not proven. "
                      f"Cases 11-16 were added after the agents were built. {note}\n", encoding="utf-8")
    print("Saved to evals/RESULTS.md")


if __name__ == "__main__":
    main()
