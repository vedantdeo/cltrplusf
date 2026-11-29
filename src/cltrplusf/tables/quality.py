"""A table checked without labels: every word and every figure's sign it prints kept in its reading,
each value cell holding one figure, and each value column's header naming one date."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path

from cltrplusf.printed import is_figure, number
from cltrplusf.tables.model import Table

Rows = Sequence[Sequence[str]]

CURRENCIES = Path(__file__).with_name("currencies.txt")  # ISO 4217 codes, one a line, sorted

_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATE = re.compile(
    rf"\b\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}}\b"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH},?\s+\d{{4}}\b"
    rf"|\b{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b",
    re.I,
)
_MONTH_YEAR = re.compile(rf"\b{_MONTH},?\s+(?:19|20)\d{{2}}\b", re.I)
_YEAR = re.compile(r"\b(?:FY\s?)?(?:19|20)\d{2}(?:[-–/]\d{2,4})?\b", re.I)
_WORD = re.compile(r"[A-Za-z]{2,}")
_CURRENCY = re.compile(
    r"(?<!\w)(?:" + "|".join(CURRENCIES.read_text().split()) + r"|Rs\.?)(?!\w)|₹"
)
_SCALE = re.compile(r"\b(?:crores?|lakhs?|thousands?|millions?|billions?)\b", re.I)


def _figures(cell: str) -> list[str]:
    return [t for t in _DATE.sub(" ", cell).split() if is_figure(t)]


def _bare(cell: str) -> str:
    """A cell less what prints beside its figure as part of it: dates, currencies, scale words."""
    for pattern in (_DATE, _MONTH_YEAR, _CURRENCY, _SCALE):
        cell = pattern.sub(" ", cell)
    return cell


def mixed(cell: str) -> bool:
    """Whether a value cell holds more than its figure: another figure, or a word run in."""
    bare = _bare(cell)
    found = [t for t in bare.split() if is_figure(t)]
    return len(found) >= 2 or (bool(found) and bool(_WORD.search(bare)))


def _figures_only(cell: str) -> bool:
    found = _DATE.sub(" ", cell).split()
    return bool(found) and all(is_figure(t) for t in found)


def mixed_cells(table: Table) -> tuple[int, int]:
    """Value cells and how many are `mixed`. A value cell is past the label column: in a table of
    figures, where its row holds a value; in a table of text, where it prints figures only."""
    if table.kind == "figures":
        cells = [r.cells.get(c, "") for r in table.rows for c in r.values if c != 0]
    else:
        cells = [t for r in table.rows for c, t in r.cells.items() if c != 0 and _figures_only(t)]
    return len(cells), sum(map(mixed, cells))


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
