"""A read table printed back as a grid of strings: one row per header line and per body row, in
print order, columns numbered as `grid.placed` numbers them."""

from __future__ import annotations

import re
from collections.abc import Sequence

from cltrplusf.config import TABLE_PHRASE_GAP
from cltrplusf.tables.grid import placed
from cltrplusf.tables.model import Cell, Piece, Table
from cltrplusf.tables.prior import PREVIOUS, year_back

Rows = tuple[tuple[str, ...], ...]

_DIGIT = re.compile(r"\d")


def _phrases(line: Sequence[Piece], homes: Sequence[int]) -> list[tuple[list[Piece], set[int]]]:
    """A header line's words joined into phrases, with the columns their words sit in: neighbours
    join across a gap under `TABLE_PHRASE_GAP` line heights, unless either holds a digit."""
    height = max((p.box[3] - p.box[1] for p in line), default=1.0) or 1.0
    out: list[tuple[list[Piece], set[int]]] = []
    for piece, home in sorted(zip(line, homes, strict=True), key=lambda pair: pair[0].box[0]):
        if out:
            words, at = out[-1]
            last = words[-1]
            near = piece.box[0] - last.box[2] <= TABLE_PHRASE_GAP * height
            if near and not _DIGIT.search(last.text) and not _DIGIT.search(piece.text):
                words.append(piece)
                at.add(home)
                continue
        out.append(([piece], {home}))
    return out


def _line_row(line: Sequence[Piece], homes: Sequence[int], width: int) -> tuple[str, ...]:
    """A header line as a row: each phrase printed whole in every column its words sit in."""
    out: list[list[str]] = [[] for _ in range(width)]
    for words, at in _phrases(line, homes):
        for j in sorted(at):
            out[j].append(" ".join(p.text for p in words))
    return tuple(" ".join(texts) for texts in out)


def _year_back(lines: Rows, width: int, total: int) -> Rows:
    """Header lines widened to `total` columns, column `width + j` heading column `j`'s previous
    year: its header a year back, or the header marked `(previous year)` on its last line when
    it names no year; nothing over the label column."""
    out: list[tuple[str, ...]] = [tuple(line) for line in lines]
    for j in range(total - width):
        texts = [line[j] if j else "" for line in lines]
        dated = any(t and year_back(t) != f"{t} {PREVIOUS}" for t in texts)
        for k, t in enumerate(texts):
            if dated:
                extra = year_back(t) if t and year_back(t) != f"{t} {PREVIOUS}" else t
            elif j and k == len(texts) - 1:
                extra = year_back(t)
            else:
                extra = ""
            out[k] = (*out[k], extra)
    return tuple(out)


def grid_rows(table: Table, cells: Sequence[Cell]) -> tuple[Rows, Rows]:
    """The table's header rows, and its body rows with each block's header lines where they print;
    a body row holds its label in column 0 and each cell in its own column. Columns past the
    printed ones hold previous years folded from brackets (`prior.fold`), headed a year back."""
    columns = placed(table.lines, cells)
    width = 1 + max((c for line in columns for c in line), default=0)
    total = max([width] + [1 + max(r.cells, default=0) for r in table.rows])
    head = tuple(_line_row(table.lines[i], columns[i], width) for i in range(table.header_lines))
    head = _year_back(head, width, total)
    placed_rows: list[tuple[int, tuple[str, ...]]] = []
    for start, end in table.blocks[1:]:
        lines = tuple(_line_row(table.lines[i], columns[i], width) for i in range(start, end))
        lines = _year_back(lines, width, total)
        placed_rows.extend(zip(range(start, end), lines, strict=True))
    for row in table.rows:
        if table.kind == "figures" and not row.values and row.cells.get(0, "").strip():
            printed = (row.label, *[""] * (total - 1))  # a section or block title: words only
        else:
            printed = tuple(row.cells.get(j, "") for j in range(total))
        placed_rows.append((min(row.lines, default=table.header_lines), printed))
    body = tuple(printed for _, printed in sorted(placed_rows, key=lambda pair: pair[0]))
    return head, body
