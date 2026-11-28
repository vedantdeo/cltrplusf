"""Previous-year figures printed in brackets on the line under each row, where a document says so:
the note that says it, each such line folded into the row above as columns of its own, and those
columns' headers set a year back."""

from __future__ import annotations

import re
from collections.abc import Sequence

from docling_core.types.doc.document import DoclingDocument

from cltrplusf.tables.model import Row

_YEAR = r"(?:previous|prior|preceding|last)\s+(?:financial\s+)?years?['’]?s?"
_BRACKETS = r"(?:brackets|parenthes[ie]s)"
_FIGURES = r"(?:figures?|amounts?|numbers?)"
_NOTE = re.compile(
    rf"{_FIGURES}\s+(?:shown\s+|given\s+|mentioned\s+)?(?:in|within)\s+(?:the\s+)?{_BRACKETS}"
    rf"[^.]{{0,60}}?{_YEAR}"
    rf"|{_YEAR}\s+{_FIGURES}[^.]{{0,40}}?(?:in|within)\s+(?:the\s+)?{_BRACKETS}",
    re.I,
)
_BRACKETED = re.compile(r"^\((?:[\d.,]+|[-–—#]|\.\.)\)$")  # (12.5), (-), (#)
_DIGIT = re.compile(r"\d")
_SHIFTS = (
    (re.compile(r"\b((?:19|20)\d{2})\b"), lambda m: str(int(m.group(1)) - 1)),
    (re.compile(r"(?<=\d{4}[-–/])(\d{2})\b"), lambda m: f"{int(m.group(1)) - 1:02d}"),  # 2025-26
    (
        re.compile(r"(?<=\bFY)(\s?'?)(\d{2})\b", re.I),
        lambda m: f"{m.group(1)}{int(m.group(2)) - 1:02d}",
    ),
    (
        re.compile(r"(?<=\d[./-]\d\d[./-])(\d{2})\b"),
        lambda m: f"{int(m.group(1)) - 1:02d}",
    ),  # 31.03.26
)
PREVIOUS = "(previous year)"


def states_prior_in_brackets(parsed: DoclingDocument) -> bool:
    """Whether any text of the document says figures in brackets are the previous year's."""
    return any(_NOTE.search(" ".join(item.text.split())) for item in parsed.texts)


def _bracket_line(row: Row) -> bool:
    printed = [t.strip() for j, t in row.cells.items() if j and t.strip()]
    return (
        not row.cells.get(0, "").strip()
        and bool(printed)
        and all(_BRACKETED.match(t) for t in printed)
        and any(_DIGIT.search(t) for t in printed)
    )


def fold(rows: Sequence[Row], width: int) -> list[Row]:
    """Each line of bracketed figures under a value row, in that row's columns, folded into it:
    column `j`'s figure kept in column `width + j`, as a positive value."""
    out: list[Row] = []
    for row in rows:
        above = out[-1] if out else None
        if above is not None and above.values and _bracket_line(row):
            columns = {j for j, t in above.cells.items() if j and t.strip()}
            if {j for j, t in row.cells.items() if j and t.strip()} <= columns:
                for j, text in row.cells.items():
                    if j:
                        above.cells[width + j] = text
                for j, (value, places) in row.values.items():
                    above.values[width + j] = (abs(value), places)
                above.lines = sorted({*above.lines, *row.lines})
                continue
        out.append(row)
    return out


def year_back(text: str) -> str:
    """A header a year earlier: each year, financial year and two-digit year moved back one; the
    header marked `(previous year)` when it names none."""
    shifted = text
    for pattern, back in _SHIFTS:
        shifted = pattern.sub(back, shifted)
    return shifted if shifted != text else f"{text} {PREVIOUS}".strip()
