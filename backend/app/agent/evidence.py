"""Evidence: a query and what it returned. Every claim in a report must point to one."""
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


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) else None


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
