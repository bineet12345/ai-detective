"""Evidence: a query and what it returned. Every claim in a report must point to one."""
import re
from decimal import Decimal

from pydantic import BaseModel

from .analyst import as_text, known_numbers, missing_numbers


class Evidence(BaseModel):
    id: str  # F1 = first look, H2.1 = first query for hypothesis 2
    purpose: str
    sql: str
    columns: list[str] = []
    rows: list[dict] = []
    truncated: bool = False
    error: str | None = None

    def show(self, max_rows: int = 14) -> str:
        """The text a model reads."""
        if self.error:
            return f"[{self.id}] {self.purpose}\nFAILED: {self.error}"
        lines = [f"[{self.id}] {self.purpose}", " | ".join(self.columns)]
        lines += [" | ".join(as_text(r[c]) for c in self.columns) for r in self.rows[:max_rows]]
        if not self.rows:
            lines.append("(no rows)")
        elif len(self.rows) > max_rows or self.truncated:
            lines.append(f"(first {max_rows} rows only)")
        return "\n".join(lines)


# If a cause names one of these events, some query must have looked at the matching table
EVENTS = {
    "an app release": (r"\b(app|android|ios) (version|release|update)|\bnew (app )?(version|release)|\brelease \d", {"app_releases"}),
    "a competitor's price change": (r"competitor|\brival|bazaarnow", {"competitor_prices"}),
    "a price change": (r"price (rise|increase|hike|jump)|prices? (\w+ )?(rose|increased|went up|jumped)|(raised|raising|increased|higher) (\w+ ){0,2}prices?", {"price_history", "order_items"}),
    "a stock problem": (r"stock.?outs?|out of stock|inventory", {"inventory_daily"}),
    "a marketing change": (r"\b(ad|marketing|advertising)\b.{0,25}\b(spend|budget)|(spend|budget)\b.{0,25}\bcut", {"marketing_daily"}),
    "a sale or holiday": (r"\bsale (event )?(ended|ending|was cancelled|finished|was over)|mega sale|holiday|festival", {"calendar_events"}),
}


def tables_in(evidence: list["Evidence"], known: set[str]) -> set[str]:
    """Tables that were really queried and returned something."""
    seen = {row["table_name"] for e in evidence if e.id == "F4" for row in e.rows}  # the change scan covers many tables
    return (known & seen) | {t for t in known for e in evidence
                             if e.id != "F4" and not e.error and e.rows and re.search(rf"\b{t}\b", e.sql)}


def unproven_events(cause: str, evidence: list["Evidence"]) -> list[str]:
    """Events the cause names although no query ever looked for them.

    A real run blamed "a new Android version" after proving only that payments failed.
    The numbers were right, but nobody had checked that a release happened.
    """
    found = []
    for event, (pattern, tables) in EVENTS.items():
        if re.search(pattern, cause, re.IGNORECASE) and not tables_in(evidence, tables):
            found.append(event)
    return found


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)  # saved reports keep decimals as text
    except (TypeError, ValueError):
        return None


def unverified_numbers(text: str, cited: list[Evidence], extra_texts: list[str]) -> list[str]:
    """Numbers in the text that the cited evidence does not contain.

    The change between a "before" and an "after" column is worked out here too,
    so "fell by 40%" can be checked even if the query returned only the two values.
    """
    known: set[float] = set()
    for e in cited:
        known |= known_numbers(e.rows, extra_texts + [e.sql])
        pairs = [(b, b.replace("before", "after")) for b in e.columns if "before" in b and b.replace("before", "after") in e.columns]
        for row in e.rows:
            for b, a in pairs:
                before, after = _number(row[b]), _number(row[a])
                if before is not None and after is not None:
                    known.add(abs(after - before))
                    if before:
                        known.add(abs(100 * (after - before) / before))
    return missing_numbers(text, known)
