"""How a report is marked. Fixed before the Phase 4 runs, and the same for every system.

    2 points  exact    the right event AND every detail: product group, place, channel ...
    1 point   partial  the right event, and at least one of its details
    0 points  wrong    anything else

A cause that also names an event nobody checked gets at most 1 point, even if the rest is right.
For the two cases with no real problem, inventing a cause is a false alarm: 0 points.
The patterns look only at the one-sentence cause. They are simple, so read the reports too.
"""
import re

from app.agent.evidence import unproven_events
from app.agent.team import Report

# case: (what happened, [details])
KEY = {
    "case_01": (r"stock|inventor", [r"electronic", r"bhubaneswar|warehouse 1\b"]),
    "case_02": (r"(?<!competitor )price", [r"electronic", r"increas|rais|rose|rise|higher|hike|jump"]),
    "case_03": (r"spend|budget|marketing|\bads?\b|advert", [r"paid.?search"]),
    "case_04": (r"payment.*fail|fail.*payment|upi.*fail|fail.*upi", [r"upi", r"android"]),
    "case_05": (r"checkout|release|6\.2|update", [r"\bios\b"]),
    "case_06": (r"deliver|shipping|shipment", [r"mumbai|warehouse 3\b", r"late|delay|slow|longer"]),
    "case_07": (r"refund|defect|return|quality", [r"voltix"]),
    "case_08": (r"competitor|rival|bazaarnow", [r"electronic", r"price|cheap|undercut"]),
    "case_09": (r"stop|left|churn|inactive|lost|no longer|ceased|disappear", [r"business"]),
    "case_10": (r"sale", [r"\bend|\bover\b|after|finish|return|normal"]),
    "case_11": None,
    "case_12": None,
    "case_13": (r"stock|inventor", [r"fashion", r"mumbai|warehouse 3\b"]),
    "case_14": (r"payment.*fail|fail.*payment|netbanking.*fail|fail.*netbanking", [r"net.?banking"]),
    "case_15": (r"checkout|release|6\.2|update", [r"android"]),
    "case_16": (r"spend|budget|marketing|\bads?\b|advert", [r"social"]),
}
FRESH = [f"case_{i}" for i in range(11, 17)]
NO_DROP = (r"\bno (real|actual|significant|meaningful|material|major|true|genuine|substantial)\b|did(n't| not) (really |actually )?(drop|fall|decline|collapse)"
           r"|nothing (is |was )?wrong|barely changed|no drop|no decline|(essentially|virtually|almost|roughly) (flat|unchanged|stable|the same)|remained (flat|stable)")


def has(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def points(report: Report) -> int:
    mark = text_points(report)
    return min(mark, 1) if KEY[report.case_id] and unproven_events(report.cause, report.evidence) else mark


def text_points(report: Report) -> int:
    """Looks only at the wording of the cause."""
    key = KEY[report.case_id]
    if key is None:
        return 2 if not report.solved or has(NO_DROP, report.cause) else 0
    if not report.solved or has(NO_DROP, report.cause):
        return 0
    event, details = key
    found = sum(has(d, report.cause) for d in details)
    if not has(event, report.cause) or not found:
        return 0
    return 2 if found == len(details) else 1
