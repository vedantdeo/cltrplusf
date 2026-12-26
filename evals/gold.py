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

from cltrplusf.geometry import Box
from cltrplusf.printed import is_figure, number
from cltrplusf.tables.model import Grid, GridCell, Note

GOLD = Path(__file__).resolve().parent / "reference" / "tables" / "grids.json"
RULE = (
    "each table as printed: a cell per printed cell, its text as printed (a wrapped label joined "
    "by one space), its rows and columns spanned; header rows first; one heading over two figures "
    "for two periods, printed side by side or one over the other (each item a line per period, "
    "told apart by place, colour or brackets), a column per period under that heading, the periods"
    " a header row; figures set apart under one heading only to show items and their subtotal "
    "(offset columns) one column; the unit governing the table's figures, printed in its box, just"
    " above it or in its page's heading, the table's unit, not a cell; a box printing no header of"
    " its own, continuing the columns of the table above it, that table's header; a mark printed "
    "raised kept in its cell as <sup>mark</sup>, one printed full size kept as printed; the notes "
    "those marks point to, its notes wherever they print, on a later page too (mark and text, in "
    "print order), never a row of cells, even printed inside its box; an icon a legend explains a "
    "mark (* for the legend's first, ** its second) with the legend's words its note, any other "
    "icon an empty cell; a date line printed above the header, a header row; the heading naming "
    "the table, printed just above its box or in it, its title, a sentence introducing the table "
    "joined to it, or its title when no heading is printed; one printed in the box also kept as a "
    "section heading row, never a header row (a box printing none under the heading of the table "
    "above, that table's title); a table continued over a page break one table, its header, "
    "printed again, kept once; an unlabelled row adding up the rows above it labelled Total; a "
    "unit printed in a section row its section's, the table's only when it covers every figure; a "
    "title printed in the header's corner cell the title only, that cell empty; the pages a title "
    "or unit printed outside the box prints on, its `outside`; a table printed inside a cell a "
    "table of its own, naming that cell, its words not the cell's; a column of serial numbers "
    "headed by its own heading (Sr. No.) its own column, one with none or under a heading it "
    "shares with the labels joined to its labels, number and label one cell"
)

Key = tuple[str, int, int]
Text = list[list[str]]

_DASHES = re.compile(r"[‐‑‒–—―−]")
_SPACED_SEP = re.compile(r"(?<=\d)\s*,\s*(?=\d{2,3}(?!\d))")
_SUP = re.compile(r"<sup>(.*?)</sup>")


@dataclass(frozen=True)
class Outside:
    """The pages a table's title and unit print on, outside its box; None for one printed in the
    box or not at all."""

    title: int | None = None
    unit: int | None = None


@dataclass(frozen=True)
class Gold:
    """A labelled table: where it is, its split, and its grid as printed; a grid with no cells is
    selected but not yet labelled. `inside` is the cell a nested table prints in: its table's index
    on the page, its row and its column. `continued` is the later boxes (page, table) of a table
    printed over several pages, in order; `outside` where its title and unit print; `box` its own
    box on its first page, where Docling's box is not the table's (shared with another, or cut
    short or long), else None; `hold` the checks it is held out of, each with why (a gap the reader
    or the check has not closed yet), by check."""

    name: str
    page: int
    table: int
    split: str
    grid: Grid
    inside: tuple[int, int, int] | None = None
    continued: tuple[tuple[int, int], ...] = ()
    outside: Outside = Outside()
    box: Box | None = None
    hold: tuple[tuple[str, str], ...] = ()

    @property
    def key(self) -> Key:
        return (self.name, self.page, self.table)

    @property
    def keys(self) -> tuple[Key, ...]:
        """Every box the table prints in, its own first."""
        return (self.key, *((self.name, p, t) for p, t in self.continued))


@dataclass(frozen=True)
class Chain:
    """Gold tables read in one go, top to bottom, each lower one carrying context (its header, its
    unit) from those above it."""

    split: str
    keys: tuple[Key, ...]


@dataclass(frozen=True)
class Score:
    """GriTS as published (topology, content), our adjusted content score, whether the unit was
    read, how close the title read is, and how well the marks and notes were read; the unit and the
    notes None when the table states none. `unit_given` and `title_given`, the same with what
    prints outside the box handed to the reader."""

    top: float
    con: float
    adjusted: float
    unit: float | None = None
    title: float | None = None
    notes: float | None = None
    unit_given: float | None = None
    title_given: float | None = None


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
                t.get("title", ""),
                tuple(Note(n["mark"], n["text"]) for n in t.get("notes", [])),
            ),
            (i["table"], i["row"], i["col"]) if (i := t.get("inside")) else None,
            tuple((b["page"], b["table"]) for b in t.get("continued", [])),
            Outside(**t.get("outside", {})),
            (b["left"], b["top"], b["right"], b["bottom"]) if (b := t.get("box")) else None,
            tuple(t.get("hold", {}).items()),
        )
        for t in body["tables"]
    ]


def read_chains(path: Path = GOLD) -> list[Chain]:
    body = json.loads(path.read_text(encoding="utf-8"))
    return [
        Chain(c["split"], tuple((t["name"], t["page"], t["table"]) for t in c["tables"]))
        for c in body.get("chains", [])
    ]


def read_no_tables(path: Path = GOLD) -> list[Gold]:
    """The boxes a reader should read no table from (signature blocks), as golds with no cells."""
    body = json.loads(path.read_text(encoding="utf-8"))
    return [
        Gold(t["name"], t["page"], t["table"], t["split"], Grid((), 0))
        for t in body.get("no_tables", [])
    ]


def write_gold(
    golds: Iterable[Gold],
    path: Path = GOLD,
    chains: Iterable[Chain] | None = None,
    no_tables: Iterable[Gold] | None = None,
) -> None:
    """The gold file in its canonical order: tables by key, cells by row then column, each with
    the same fields in the same order; chains by their first table and boxes holding no table by
    key, the file's own kept when none are given."""
    if no_tables is None:
        no_tables = read_no_tables(path) if path.exists() else []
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
            **(
                {"inside": dict(zip(("table", "row", "col"), g.inside, strict=True))}
                if g.inside
                else {}
            ),
            **(
                {"continued": [{"page": p, "table": t} for p, t in g.continued]}
                if g.continued
                else {}
            ),
            **(
                {"outside": {k: p for k, p in vars(g.outside).items() if p is not None}}
                if g.outside != Outside()
                else {}
            ),
            **(
                {"box": dict(zip(("left", "top", "right", "bottom"), g.box, strict=True))}
                if g.box
                else {}
            ),
            **({"hold": dict(sorted(g.hold))} if g.hold else {}),
            "title": g.grid.title,
            "header": g.grid.header,
            "unit": g.grid.unit,
            "notes": [{"mark": n.mark, "text": n.text} for n in g.grid.notes],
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
    empty = [
        {"name": g.name, "page": g.page, "table": g.table, "split": g.split}
        for g in sorted(no_tables, key=lambda g: g.key)
    ]
    if empty:
        body["no_tables"] = empty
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
    """Text compared as printed, less its form and its raised marks: NFKC, one dash, single spaces,
    no space in a figure's thousands separator."""
    t = _SUP.sub(" ", str(text) if isinstance(text, str) else "")
    t = unicodedata.normalize("NFKC", t)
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


def title_score(true: str, read: str) -> float:
    """How close the title read is to the table's, by LCS of their normalised text; for a table
    printing none, 1 when none is read, else 0."""
    return lcs(_norm(true), _norm(read))


def _mark(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def _placed(grid: Grid) -> Counter[tuple[str, str]]:
    """Each raised mark in a grid with the text of the cell it is printed in."""
    return Counter((_norm(c.text), _mark(m)) for c in grid.cells for m in _SUP.findall(c.text))


def _f1(hit: float, true: int, read: int) -> float:
    return 0.0 if not hit else 2 * hit / (true + read)


def notes_score(true: Grid, read: Grid) -> float | None:
    """How well a reading kept a table's raised marks (each by the cell it sits in) and its notes
    (each by its mark, its text by LCS): the mean of the two F1 scores the table gives cause for;
    None when it prints neither."""
    parts: list[float] = []
    placed, got = _placed(true), _placed(read)
    if placed:
        parts.append(_f1(sum((placed & got).values()), sum(placed.values()), sum(got.values())))
    if true.notes:
        left = list(read.notes)
        hit = 0.0
        for note in true.notes:
            same = [n for n in left if _mark(n.mark) == _mark(note.mark)]
            if same:
                best = max(same, key=lambda n: lcs(_norm(n.text), _norm(note.text)))
                hit += lcs(_norm(best.text), _norm(note.text))
                left.remove(best)
        parts.append(_f1(hit, len(true.notes), len(read.notes)))
    return sum(parts) / len(parts) if parts else None


def score(true: Grid, read: Grid) -> Score:
    """A reading's grid against its gold grid."""
    t, p = grits_cells(true), grits_cells(read)
    top = grits_top(np.array(cells_to_relspan_grid(t)), np.array(cells_to_relspan_grid(p)))
    con = grits_con(
        np.array(cells_to_grid(t), dtype=object), np.array(cells_to_grid(p), dtype=object)
    )
    return Score(
        top[0],
        con[0],
        adjusted(true, read),
        unit_score(true.unit, read.unit),
        title_score(true.title, read.title),
        notes_score(true, read),
    )
