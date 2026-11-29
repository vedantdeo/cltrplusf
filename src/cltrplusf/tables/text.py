"""A table of text read flat: each printed line put in the Docling row whose cells hold it, a row's
words joined per column, its first cell with words the label (a serial number is not one)."""

from __future__ import annotations

from collections.abc import Sequence

from cltrplusf.tables.model import Cell, Piece, Row
from cltrplusf.tables.rows import line_row, merge, read_line


def _bands(cells: Sequence[Cell]) -> list[tuple[int, float, float]]:
    """Each Docling row as (row, top, bottom), from its one-row boxed cells, top down."""
    spans: dict[int, list[tuple[float, float]]] = {}
    for c in cells:
        if c.box is not None and c.row_end - c.row == 1 and c.text.strip():
            spans.setdefault(c.row, []).append((c.box[1], c.box[3]))
    return sorted((r, min(t for t, _ in v), max(b for _, b in v)) for r, v in spans.items())


def docling_rows(lines: Sequence[Sequence[Piece]], cells: Sequence[Cell]) -> list[int]:
    """For each line, the Docling row holding its middle, else the one whose edge is nearest; never
    one above the line before's. -1 for every line when no cell is boxed."""
    bands = _bands(cells)
    if not bands:
        return [-1] * len(lines)
    out: list[int] = []
    for line in lines:
        middle = sum((p.box[1] + p.box[3]) / 2 for p in line) / len(line)
        r, _, _ = min(bands, key=lambda b: max(b[1] - middle, middle - b[2], 0.0))
        out.append(max(r, out[-1]) if out else r)
    return out


def header_lines(rows: Sequence[int], cells: Sequence[Cell]) -> int:
    """How many leading lines sit in Docling's header rows: rows all of whose cells are headings."""
    heads = {c.row for c in cells if c.header} - {c.row for c in cells if not c.header}
    return next((i for i, r in enumerate(rows) if r not in heads), len(rows))


def text_rows(
    lines: Sequence[Sequence[Piece]],
    columns: Sequence[Sequence[int]],
    rows: Sequence[int],
    label_right: float,
    first: int = 0,
) -> list[Row]:
    """The lines as rows, one per Docling row (`rows`, one per line; -1 is a row per line), each
    labelled by its first column's words; `first` is the first line's number in the table."""
    out: list[Row] = []
    for i, (pieces, cols, r) in enumerate(zip(lines, columns, rows, strict=True)):
        row = line_row(read_line(pieces, label_right), pieces, cols, label_right, first + i)
        if out and r >= 0 and r == rows[i - 1]:
            merge(out[-1], row)
        else:
            out.append(row)
    for row in out:
        row.label = next((row.cells[c] for c in sorted(row.cells) if _worded(row.cells[c])), "")
    return out


def _worded(text: str) -> bool:
    return sum(ch.isalpha() for ch in text) >= 2
