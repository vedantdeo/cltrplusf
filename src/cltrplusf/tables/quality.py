"""A table checked without labels: every word and every figure's sign it prints kept in its reading,
each value cell of its grid holding one figure, and each value column's header naming one date."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence

from cltrplusf.printed import is_figure, number
from cltrplusf.tables.model import Table

Rows = Sequence[Sequence[str]]

_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATE = re.compile(
    rf"\b\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}}\b"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH},?\s+\d{{4}}\b"
    rf"|\b{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b",
    re.I,
)
_YEAR = re.compile(r"\b(?:FY\s?)?(?:19|20)\d{2}(?:[-–/]\d{2,4})?\b", re.I)
_WORD = re.compile(r"[A-Za-z]{2,}")


def _figures(cell: str) -> list[str]:
    return [t for t in _DATE.sub(" ", cell).split() if is_figure(t)]


def fused(cell: str) -> bool:
    """Whether a cell holds two figures, or a figure among words: columns or a label run in."""
    found = _figures(cell)
    return len(found) >= 2 or (bool(found) and bool(_WORD.search(_DATE.sub(" ", cell))))


def fused_cells(body: Rows) -> tuple[int, int]:
    """Value cells (past the label column, printing a figure) and how many of them are `fused`."""
    cells = [c for row in body for c in row[1:] if _figures(c)]
    return len(cells), sum(map(fused, cells))


def _dates(texts: Sequence[str], pattern: re.Pattern[str]) -> set[str]:
    return {" ".join(m.group(0).lower().split()) for t in texts for m in pattern.finditer(t)}


def header_dates(head: Rows, body: Rows) -> tuple[int, int]:
    """Value columns under a header printing a date anywhere, and how many of them name exactly one
    date in their own header: a full date where the header prints any, else a year."""
    width = max((len(r) for r in [*head, *body]), default=0)
    values = [j for j in range(1, width) if any(j < len(r) and _figures(r[j]) for r in body)]
    pattern = _DATE if any(_DATE.search(c) for r in head for c in r) else _YEAR
    if not _dates([c for r in head for c in r], pattern):
        return 0, 0
    columns = {j: _dates([r[j] for r in head if j < len(r)], pattern) for j in values}
    return len(columns), sum(len(found) == 1 for found in columns.values())


def _held(table: Table) -> list[str]:
    """What the reading keeps: the header lines of every block, and every cell of every row."""
    heads = [line for k in range(len(table.blocks) or 1) for line in table.block_header(k)]
    return [p.text for line in heads for p in line] + [
        t for row in table.rows for t in row.cells.values()
    ]


def _lost(printed: Iterable[str], held: Iterable[str]) -> tuple[int, int]:
    want, have = Counter(printed), Counter(held)
    return sum(want.values()), sum((want - have).values())


def kept_words(table: Table) -> tuple[int, int]:
    """Words the table prints, and how many its reading lost."""
    return _lost(
        (w for line in table.lines for p in line for w in p.text.split()),
        (w for t in _held(table) for w in t.split()),
    )


def _signed(texts: Iterable[str]) -> Iterable[str]:
    for t in texts:
        for w in t.split():
            read = number(w) if is_figure(w) else None
            if read is not None:
                yield f"{'-' if read[0] < 0 else '+'}{abs(read[0])}"


def kept_signs(table: Table) -> tuple[int, int]:
    """Figures the table prints, and how many its reading lost or kept with the other sign."""
    return _lost(_signed(p.text for line in table.lines for p in line), _signed(_held(table)))
