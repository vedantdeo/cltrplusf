"""Gold grids: tables labelled cell by cell from the printed page, kept in one sorted file, and a
reading scored against them with GriTS, as published and as adjusted here (`adjusted`)."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from grits import Cell, cells_to_grid, cells_to_relspan_grid, factored_2dmss, grits_con, grits_top
from grits import lcs_similarity as lcs

from cltrplusf.printed import is_figure, number
from cltrplusf.tables.columns import place
from cltrplusf.tables.model import Table
from cltrplusf.tables.render import grid_rows

GOLD = Path(__file__).resolve().parent / "reference" / "tables" / "grids.json"
RULE = (
    "each table as printed: a cell per printed cell, its text as printed (a wrapped label "
    "joined by one space), its rows and columns spanned; header rows first; previous years in "
    "brackets on their own row as printed; figures set apart under one heading only to show "
    "items and their subtotal (offset columns) one column; the unit governing the table's "
    "figures, printed in its box, just above it or in its page's heading, the table's unit, not "
    "a cell; a box printing no header of its own, continuing the columns of the table above it, "
    "that table's header"
)

Key = tuple[str, int, int]
Text = list[list[str]]

_DASHES = re.compile(r"[‐‑‒–—―−]")
_SPACED_SEP = re.compile(r"(?<=\d)\s*,\s*(?=\d{2,3}(?!\d))")


@dataclass(frozen=True)
class GoldCell:
    """A labelled cell: its first row and column, its text, and how many rows and columns."""

    row: int
    col: int
    text: str
    rows: int = 1
    cols: int = 1


@dataclass(frozen=True)
class Gold:
    """A labelled table: where it is, its split, how many header rows, its cells, and the unit its
    figures are stated in, as printed ("" when none is); a table with no cells is selected but not
    yet labelled."""

    name: str
    page: int
    table: int
    split: str
    header: int
    cells: tuple[GoldCell, ...]
    unit: str = ""

    @property
    def key(self) -> Key:
        return (self.name, self.page, self.table)


@dataclass(frozen=True)
class Score:
    """GriTS as published (topology, content), our adjusted content score, and whether the unit
    was read (None when the table states none)."""

    top: float
    con: float
    adjusted: float
    unit: float | None = None


def read_gold(path: Path = GOLD) -> list[Gold]:
    body = json.loads(path.read_text(encoding="utf-8"))
    return [
        Gold(
            t["name"],
            t["page"],
            t["table"],
            t["split"],
            t["header"],
            tuple(
                GoldCell(c["row"], c["col"], c["text"], c["rows"], c["cols"]) for c in t["cells"]
            ),
            t.get("unit", ""),
        )
        for t in body["tables"]
    ]


def write_gold(golds: Iterable[Gold], path: Path = GOLD) -> None:
    """The gold file in its canonical order: tables by key, cells by row then column, each with
    the same fields in the same order."""
    tables = [
        {
            "name": g.name,
            "page": g.page,
            "table": g.table,
            "split": g.split,
            "header": g.header,
            "unit": g.unit,
            "cells": [
                {"row": c.row, "col": c.col, "rows": c.rows, "cols": c.cols, "text": c.text}
                for c in sorted(g.cells, key=lambda c: (c.row, c.col))
            ],
        }
        for g in sorted(golds, key=lambda g: g.key)
    ]
    path.write_text(
        json.dumps({"rule": RULE, "tables": tables}, indent=1, ensure_ascii=False) + "\n"
    )


def gold_cells(gold: Gold) -> list[Cell]:
    return [
        {
            "row_nums": list(range(c.row, c.row + c.rows)),
            "column_nums": list(range(c.col, c.col + c.cols)),
            "cell_text": c.text,
        }
        for c in gold.cells
    ]


def _unfolded(table: Table, head: Sequence[Sequence[str]], body: Sequence[Sequence[str]]) -> Text:
    """The rendered grid as printed: previous years folded into columns past the printed width
    (`prior.fold`) put back on a row of their own under their row; their headers dropped."""
    width = 1 + max((c for line in place(table.lines, table.columns) for c in line), default=0)
    out: Text = [list(r[:width]) for r in head]
    for r in body:
        out.append(list(r[:width]))
        extra = list(r[width : 2 * width])  # column j's previous year sits at width + j
        if any(t.strip() for t in extra):
            out.append(extra + [""] * (width - len(extra)))
    return out


def reading_cells(table: Table) -> tuple[list[Cell], int]:
    """A reading as cells, as printed (`_unfolded`), and its header row count: adjacent equal
    header cells one spanning cell; every other grid position a cell of its own."""
    head, body = grid_rows(table)
    return as_cells(_unfolded(table, head, body), len(head)), len(head)


def as_cells(rows: Sequence[Sequence[str]], header: int) -> list[Cell]:
    """Grid rows as cells: in the first `header` rows, equal text side by side one spanning cell;
    every other position a cell of its own."""
    cells: list[Cell] = []
    for r, row in enumerate(rows):
        c = 0
        while c < len(row):
            end = c + 1
            if r < header and row[c].strip():
                while end < len(row) and row[end] == row[c]:
                    end += 1
            cells.append({"row_nums": [r], "column_nums": list(range(c, end)), "cell_text": row[c]})
            c = end
    return cells


def _norm(text: object) -> str:
    """Text compared as printed, less its form: NFKC, one dash, single spaces, no space in a
    figure's thousands separator."""
    t = unicodedata.normalize("NFKC", str(text) if isinstance(text, str) else "")
    t = _DASHES.sub("-", t)
    return _SPACED_SEP.sub(",", " ".join(t.split()))


def _figures(text: str) -> Counter[float]:
    found: Counter[float] = Counter()
    for token in text.split():
        read = number(token) if is_figure(token) else None
        if read is not None:
            found[round(read[0], 6)] += 1
    return found


def adjusted_reward(a: object, b: object) -> float:
    """Two cells' similarity with figures by value: a cell printing a figure scores only when both
    print the same figures with the same signs ("(2.8)" is "-2.8"; "1.12" is not "112"), its
    words then by LCS; other cells by LCS of their normalised text."""
    x, y = _norm(a), _norm(b)
    fx, fy = _figures(x), _figures(y)
    if fx or fy:
        if fx != fy:
            return 0.0
        words_x = " ".join(t for t in x.split() if not is_figure(t))
        words_y = " ".join(t for t in y.split() if not is_figure(t))
        return lcs(words_x, words_y)
    return lcs(x, y)


def _flat(cells: Sequence[Cell], header: int) -> Text:
    """A grid with its header rows collapsed into one row of column labels (each column's header
    texts top to bottom, joined by " / "), and its empty rows and columns dropped."""
    grid = [[t if isinstance(t, str) else "" for t in row] for row in cells_to_grid(cells)]
    width = max((len(r) for r in grid), default=0)
    grid = [r + [""] * (width - len(r)) for r in grid]
    labels: list[str] = []
    for j in range(width):
        seen: list[str] = []
        for row in grid[:header]:
            t = _norm(row[j])
            if t and t not in seen:
                seen.append(t)
        labels.append(" / ".join(seen))
    rows = ([labels] if header else []) + grid[header:]
    rows = [r for r in rows if any(_norm(t) for t in r)]
    keep = [j for j in range(width) if any(_norm(r[j]) for r in rows)]
    return [[r[j] for j in keep] for r in rows] or [[]]


def adjusted(
    true: Sequence[Cell], true_header: int, pred: Sequence[Cell], pred_header: int
) -> float:
    """GriTS content as adjusted: headers flattened, empty rows and columns dropped, text
    normalised, and figures compared by value (`adjusted_reward`)."""
    t = np.array(_flat(true, true_header), dtype=object)
    p = np.array(_flat(pred, pred_header), dtype=object)
    return factored_2dmss(t, p, reward_function=adjusted_reward)[0]


def unit_score(true: str, read: str) -> float | None:
    """1 when a reading states the table's unit as printed, 0 when it does not; None when the
    table states none."""
    if not true:
        return None
    return 1.0 if _norm(true) == _norm(read) else 0.0


def score(gold: Gold, table: Table, unit: str = "") -> Score:
    """A reading against its gold grid; `unit` the unit the reading found ("" for none)."""
    true = gold_cells(gold)
    pred, header = reading_cells(table)
    top = grits_top(np.array(cells_to_relspan_grid(true)), np.array(cells_to_relspan_grid(pred)))
    con = grits_con(
        np.array(cells_to_grid(true), dtype=object), np.array(cells_to_grid(pred), dtype=object)
    )
    return Score(
        top[0], con[0], adjusted(true, gold.header, pred, header), unit_score(gold.unit, unit)
    )
