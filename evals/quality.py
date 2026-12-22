"""A table checked without labels: every word and every figure's sign it prints kept in its reading,
each value cell holding one figure, and each value column under a header of its own naming at most
one date."""

from __future__ import annotations

import hashlib
import inspect
import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Literal

from cltrplusf.printed import is_figure, number, untagged
from cltrplusf.tables.model import Table

Rows = Sequence[Sequence[str]]
Mixed = Literal["figures", "words"]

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
_RANGE = re.compile(r"\b(?:from|to|till|until|between)\b", re.I)
_SCALE = re.compile(r"\b(?:crores?|lakhs?|thousands?|millions?|billions?)\b", re.I)


def _figures(cell: str) -> list[str]:
    return [t for t in _DATE.sub(" ", cell).split() if is_figure(t)]


def _bare(cell: str) -> str:
    """A cell less what prints beside its figure as part of it: dates, currencies, scale words."""
    for pattern in (_DATE, _MONTH_YEAR, _CURRENCY, _SCALE):
        cell = pattern.sub(" ", cell)
    return cell


def mixed(cell: str) -> Mixed | None:
    """How a value cell holds more than its figure: another figure ("figures"), or a word run in
    beside it ("words"); None when it holds its figure alone."""
    bare = _bare(cell)
    found = [t for t in bare.split() if is_figure(t)]
    if len(found) >= 2:
        return "figures"
    return "words" if found and _WORD.search(untagged(bare)) else None


def _figures_only(cell: str) -> bool:
    found = _DATE.sub(" ", cell).split()
    return bool(found) and all(is_figure(t) for t in found)


def mixed_cells(table: Table) -> tuple[int, int, int]:
    """Value cells, and how many are `mixed` by figures and by words. A value cell is past the
    label column: in a table of figures, where its row holds a value; in one of text, where it
    prints figures only."""
    if table.kind == "figures":
        cells = [r.cells.get(c, "") for r in table.rows for c in r.values if c != 0]
    else:
        cells = [t for r in table.rows for c, t in r.cells.items() if c != 0 and _figures_only(t)]
    kinds = Counter(map(mixed, cells))
    return len(cells), kinds["figures"], kinds["words"]


def _dates(texts: Sequence[str], pattern: re.Pattern[str]) -> set[str]:
    return {" ".join(m.group(0).lower().split()) for t in texts for m in pattern.finditer(t)}


def header_columns(head: Rows, body: Rows) -> tuple[int, int, int]:
    """Value columns under a header that prints anything, and how many are piled (their own header
    names two dates or more, a range from one to the other excused) or headless (no header words
    over them). Dates are full dates where the header prints any, else years."""
    if not any(c.strip() for r in head for c in r):
        return 0, 0, 0
    width = max((len(r) for r in [*head, *body]), default=0)
    values = [j for j in range(1, width) if any(j < len(r) and _figures(r[j]) for r in body)]
    pattern = _DATE if any(_DATE.search(c) for r in head for c in r) else _YEAR
    piled = headless = 0
    for j in values:
        own = [r[j] for r in head if j < len(r) and r[j].strip()]
        if not own:
            headless += 1
        elif len(_dates(own, pattern)) >= 2 and not any(_RANGE.search(t) for t in own):
            piled += 1
    return len(values), piled, headless


def _held(table: Table) -> list[str]:
    """What the reading keeps: the header lines of every block, and every cell of every row."""
    heads = [line for k in range(len(table.blocks) or 1) for line in table.block_header(k)]
    return [p.text for line in heads for p in line] + [
        t for row in table.rows for t in row.cells.values()
    ]


def _lost(printed: Iterable[str], held: Iterable[str]) -> tuple[int, int]:
    want, have = Counter(printed), Counter(held)
    return sum(want.values()), sum((want - have).values())


def grid_lost(table: Table, grid: Rows) -> int:
    """How many of the words the table prints its printed grid (`render.grid_rows`) and its unit
    lost."""
    return _lost(
        (w for line in table.lines for p in line for w in p.text.split()),
        (w for text in (*(c for row in grid for c in row), table.unit) for w in text.split()),
    )[1]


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


def fingerprint() -> str:
    """The hash of the eval code a full run's records depend on: these checks, the currencies they
    excuse, and the records' shape (`samples`)."""
    import samples

    source = inspect.getsource(sys.modules[__name__]) + inspect.getsource(samples)
    return hashlib.sha256(f"{source}|{CURRENCIES.read_text()}".encode()).hexdigest()[:12]
