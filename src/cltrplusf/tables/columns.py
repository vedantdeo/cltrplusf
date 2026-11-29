"""A table's columns found from where its words print: gutters no body line crosses, a region
holding two printed figure columns split between them, the header's gaps splitting where the body
barely crosses, and every piece placed in a column; Docling's columns only checked against them."""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Sequence

from cltrplusf.config import TABLE_GUTTER_MIN, TABLE_GUTTER_SHARE, TABLE_PHRASE_GAP
from cltrplusf.tables.bands import bands, docling_columns, figure
from cltrplusf.tables.header import value
from cltrplusf.tables.model import Box, Cell, Extent, Piece


def _height(lines: Iterable[Sequence[Piece]]) -> float:
    heights = [p.box[3] - p.box[1] for line in lines for p in line]
    return statistics.median(heights) if heights else 1.0


def _crossings(lines: Sequence[Sequence[Piece]], left: float, right: float) -> int:
    """How many of `lines` print a piece across the open interval (left, right)."""
    return sum(any(p.box[0] < right and p.box[2] > left for p in line) for line in lines)


def _gaps(lines: Sequence[Sequence[Piece]], left: float, right: float) -> list[Extent]:
    """The x-ranges in [left, right] that at most `TABLE_GUTTER_SHARE` of `lines` print across,
    left to right."""
    allowed = int(TABLE_GUTTER_SHARE * len(lines))
    edges = sorted(
        {left, right, *(x for line in lines for p in line for x in (p.box[0], p.box[2]))}
    )
    edges = [x for x in edges if left <= x <= right]
    out: list[Extent] = []
    for a, b in zip(edges, edges[1:], strict=False):
        if b > a and _crossings(lines, a, b) <= allowed:
            if out and out[-1][1] == a:
                out[-1] = (out[-1][0], b)
            else:
                out.append((a, b))
    return out


def _header_gaps(line: Sequence[Piece]) -> list[Extent]:
    """The gaps between a header line's phrases: wider than `TABLE_PHRASE_GAP` line heights."""
    height = _height([line])
    ordered = sorted(line, key=lambda p: p.box[0])
    return [
        (a.box[2], b.box[0])
        for a, b in zip(ordered, ordered[1:], strict=False)
        if b.box[0] - a.box[2] > TABLE_PHRASE_GAP * height
    ]


def _split_bands(region: Extent, body: Sequence[Sequence[Piece]]) -> list[float]:
    """Where a region holding two printed figure columns or more splits: just left of a later
    column's leftmost figure, where all of its figures start right of the column before's."""
    inside = [[p for p in line if region[0] <= p.box[0] and p.box[2] <= region[1]] for line in body]
    found = bands(inside)
    if len(found) < 2:
        return []
    figures = [p for line in inside for p in line if figure(p.text)]
    by_band: dict[float, list[Piece]] = {}
    for p in figures:
        by_band.setdefault(min(found, key=lambda x: abs(p.box[2] - x)), []).append(p)
    cuts: list[float] = []
    for e, f in zip(found, found[1:], strict=False):
        before, after = by_band.get(e, []), by_band.get(f, [])
        start = min((p.box[0] for p in after), default=f)
        if before and start > max(p.box[2] for p in before):
            cuts.append(start)
    return cuts


def detect(
    lines: Sequence[Sequence[Piece]],
    header: int,
    box: Box,
    label_right: float,
    skip: Iterable[int] = (),
    flat: bool = False,
) -> list[Extent]:
    """The table's columns, left to right, the label column first. Columns are the regions
    between body gutters at least `TABLE_GUTTER_MIN` line heights wide (narrower ones where the
    header's last line also leaves a gap), each split where it holds two printed figure columns.
    The label column ends at the last gutter left of `label_right`, or for a `flat` table of text
    at the first gutter. Body lines are those from `header` on, less `skip` (header lines printed
    mid-table)."""
    skipped = set(skip)
    body = [line for i, line in enumerate(lines) if i >= header and i not in skipped]
    left = min([box[0], *(p.box[0] for line in lines for p in line)])
    right = max([box[2], *(p.box[2] for line in lines for p in line)])
    if not body:
        return [(left, right)] if flat else [(left, label_right), (label_right, right)]
    wide = TABLE_GUTTER_MIN * _height(body)
    hinted = _header_gaps(lines[header - 1]) if header else []
    middles = [
        (a + b) / 2
        for a, b in _gaps(body, left, right)
        if left < a and b < right and (b - a >= wide or any(x < b and y > a for x, y in hinted))
    ]
    if flat:
        end = middles[0] if middles else right
    else:
        end = max((m for m in middles if m <= label_right + 1), default=label_right)
    cuts = [end, *(m for m in middles if m > end), right]
    out: list[Extent] = [(left, end)]
    for a, b in zip(cuts, cuts[1:], strict=False):
        if b > a:
            edges = [a, *_split_bands((a, b), body), b]
            out.extend((x, y) for x, y in zip(edges, edges[1:], strict=False) if y > x)
    return out


def _column(piece: Piece, columns: Sequence[Extent]) -> int:
    """A value's column holds its right edge; any other piece's overlaps it most, or lies nearest
    (a date or a year in a header is set over its column, not aligned to it)."""
    if value(piece):
        x = piece.box[2]
        for j, (a, b) in enumerate(columns):
            if a < x <= b:
                return j
    overlap = [min(piece.box[2], b) - max(piece.box[0], a) for a, b in columns]
    return max(range(len(columns)), key=lambda j: overlap[j])


def place(lines: Sequence[Sequence[Piece]], columns: Sequence[Extent]) -> list[list[int]]:
    """For each line, the column of each of its pieces; column 0 when no column is found."""
    if not columns:
        return [[0] * len(line) for line in lines]
    return [[_column(p, columns) for p in line] for line in lines]


def docling_disagrees(columns: Sequence[Extent], cells: Sequence[Cell]) -> bool:
    """Whether Docling found another number of columns than `columns` (none found is no claim)."""
    theirs = docling_columns(cells)
    return bool(theirs) and len(theirs) != len(columns)


def label_edge(lines: Sequence[Sequence[Piece]], box: Box) -> float:
    """For a table printing no value: the label column's right edge at the first gutter at least
    `TABLE_GUTTER_MIN` line heights wide, else the box's right edge."""
    right = max([box[2], *(p.box[2] for line in lines for p in line)])
    wide = TABLE_GUTTER_MIN * _height(lines)
    left = min([box[0], *(p.box[0] for line in lines for p in line)])
    found = [
        g for g in _gaps(lines, left, right) if g[1] - g[0] >= wide and left < g[0] < g[1] < right
    ]
    return (found[0][0] + found[0][1]) / 2 if found else right
