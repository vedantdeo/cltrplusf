"""A read table printed back: as a grid of strings, one row per header line and per body row, in
print order, in the table's own columns (`columns.place`); and as a `Grid` laid out as printed."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

from cltrplusf.config import TABLE_PHRASE_GAP
from cltrplusf.tables.columns import place
from cltrplusf.tables.model import Grid, GridCell, Piece, Row, Table
from cltrplusf.tables.prior import PREVIOUS, year_back

Rows = tuple[tuple[str, ...], ...]

_DIGIT = re.compile(r"\d")


def _phrases(line: Sequence[Piece], homes: Sequence[int]) -> list[tuple[list[Piece], set[int]]]:
    """A header line's words joined into phrases, with the columns their words sit in: neighbours
    join across a gap under `TABLE_PHRASE_GAP` line heights, unless both hold a digit."""
    height = max((p.box[3] - p.box[1] for p in line), default=1.0) or 1.0
    out: list[tuple[list[Piece], set[int]]] = []
    for piece, home in sorted(zip(line, homes, strict=True), key=lambda pair: pair[0].box[0]):
        if out:
            words, at = out[-1]
            last = words[-1]
            near = piece.box[0] - last.box[2] <= TABLE_PHRASE_GAP * height
            if near and not (_DIGIT.search(last.text) and _DIGIT.search(piece.text)):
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


def _title(row: Row) -> bool:
    """A row printing no value whose label holds every word of its cells: a title, printed whole."""
    if row.values or not row.cells.get(0, "").strip():
        return False
    words = Counter(w for text in row.cells.values() for w in text.split())
    return not words - Counter(row.label.split())


def grid_rows(table: Table) -> tuple[Rows, Rows]:
    """The table's header rows, and its body rows with each block's header lines where they print;
    a body row holds its label in column 0 and each cell in its own column. Columns past the
    printed ones hold previous years folded from brackets (`prior.fold`), headed a year back."""
    columns = place(table.lines, table.columns)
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
        if table.kind == "figures" and _title(row):
            printed = (row.label, *[""] * (total - 1))  # a section or block title: words only
        else:
            printed = tuple(row.cells.get(j, "") for j in range(total))
        placed_rows.append((min(row.lines, default=table.header_lines), printed))
    body = tuple(printed for _, printed in sorted(placed_rows, key=lambda pair: pair[0]))
    return head, body


def _unfolded(table: Table, head: Rows, body: Rows) -> list[list[str]]:
    """The grid as printed: previous years folded into columns past the printed width
    (`prior.fold`) put back on a row of their own under their row; their headers dropped."""
    width = 1 + max((c for line in place(table.lines, table.columns) for c in line), default=0)
    out = [list(r[:width]) for r in head]
    for r in body:
        out.append(list(r[:width]))
        extra = list(r[width : 2 * width])  # column j's previous year sits at width + j
        if any(t.strip() for t in extra):
            out.append(extra + [""] * (width - len(extra)))
    return out


def as_cells(rows: Sequence[Sequence[str]], header: int) -> tuple[GridCell, ...]:
    """Grid rows as cells: in the first `header` rows, equal text side by side one spanning cell;
    every other position a cell of its own."""
    cells: list[GridCell] = []
    for r, row in enumerate(rows):
        c = 0
        while c < len(row):
            end = c + 1
            if r < header and row[c].strip():
                while end < len(row) and row[end] == row[c]:
                    end += 1
            cells.append(GridCell(r, c, row[c], 1, end - c))
            c = end
    return tuple(cells)


def grid(table: Table) -> Grid:
    """The table as printed (`grid_rows`, previous years unfolded), header text repeated over
    columns one spanning cell."""
    head, body = grid_rows(table)
    return Grid(as_cells(_unfolded(table, head, body), len(head)), len(head), table.unit)
