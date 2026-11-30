"""Gold grids: tables labelled cell by cell from the printed page as `Grid`s, kept in one sorted
file, and a reading's `Grid` scored against them with GriTS, as published and as adjusted here
(`adjusted`)."""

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
from cltrplusf.tables.model import Grid, GridCell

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
class Gold:
    """A labelled table: where it is, its split, and its grid as printed; a grid with no cells is
    selected but not yet labelled."""

    name: str
    page: int
    table: int
    split: str
    grid: Grid

    @property
    def key(self) -> Key:
        return (self.name, self.page, self.table)


@dataclass(frozen=True)
class Chain:
    """Gold tables read in one go, top to bottom, each lower one carrying context (its header, its
    unit) from those above it."""

    split: str
    keys: tuple[Key, ...]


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
            Grid(
                tuple(
                    GridCell(c["row"], c["col"], c["text"], c["rows"], c["cols"])
                    for c in t["cells"]
                ),
                t["header"],
                t.get("unit", ""),
            ),
        )
        for t in body["tables"]
    ]


def read_chains(path: Path = GOLD) -> list[Chain]:
    body = json.loads(path.read_text(encoding="utf-8"))
    return [
        Chain(c["split"], tuple((t["name"], t["page"], t["table"]) for t in c["tables"]))
        for c in body.get("chains", [])
    ]


def write_gold(
    golds: Iterable[Gold], path: Path = GOLD, chains: Iterable[Chain] | None = None
) -> None:
    """The gold file in its canonical order: tables by key, cells by row then column, each with
    the same fields in the same order; chains by their first table, the file's own kept when none
    are given."""
    if chains is None:
        chains = read_chains(path) if path.exists() else []
    ordered = [
        {
            "split": c.split,
            "tables": [{"name": n, "page": p, "table": t} for n, p, t in c.keys],
        }
        for c in sorted(chains, key=lambda c: c.keys)
    ]
    tables = [
        {
            "name": g.name,
            "page": g.page,
            "table": g.table,
            "split": g.split,
            "header": g.grid.header,
            "unit": g.grid.unit,
            "cells": [
                {"row": c.row, "col": c.col, "rows": c.rows, "cols": c.cols, "text": c.text}
                for c in sorted(g.grid.cells, key=lambda c: (c.row, c.col))
            ],
        }
        for g in sorted(golds, key=lambda g: g.key)
    ]
    body: dict[str, object] = {"rule": RULE, "tables": tables}
    if ordered:
        body["chains"] = ordered
    path.write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n")


def grits_cells(grid: Grid) -> list[Cell]:
    """A grid's cells as GriTS takes them."""
    return [
        {
            "row_nums": list(range(c.row, c.row + c.rows)),
            "column_nums": list(range(c.col, c.col + c.cols)),
            "cell_text": c.text,
        }
        for c in grid.cells
    ]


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


def adjusted(true: Grid, pred: Grid) -> float:
    """GriTS content as adjusted: headers flattened, empty rows and columns dropped, text
    normalised, and figures compared by value (`adjusted_reward`)."""
    t = np.array(_flat(grits_cells(true), true.header), dtype=object)
    p = np.array(_flat(grits_cells(pred), pred.header), dtype=object)
    return factored_2dmss(t, p, reward_function=adjusted_reward)[0]


def unit_score(true: str, read: str) -> float | None:
    """1 when a reading states the table's unit as printed, 0 when it does not; None when the
    table states none."""
    if not true:
        return None
    return 1.0 if _norm(true) == _norm(read) else 0.0


def score(true: Grid, read: Grid) -> Score:
    """A reading's grid against its gold grid."""
    t, p = grits_cells(true), grits_cells(read)
    top = grits_top(np.array(cells_to_relspan_grid(t)), np.array(cells_to_relspan_grid(p)))
    con = grits_con(
        np.array(cells_to_grid(t), dtype=object), np.array(cells_to_grid(p), dtype=object)
    )
    return Score(top[0], con[0], adjusted(true, read), unit_score(true.unit, read.unit))
