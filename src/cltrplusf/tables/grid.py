"""Printed figure columns by their right edges, a piece printing a figure, and Docling's columns by
the boxes of its cells (only checked against a table's own, `columns.detect`)."""

from __future__ import annotations

import re
import statistics
from collections.abc import Sequence

from cltrplusf.config import TABLE_BAND_GAP, TABLE_BAND_MIN_LINES
from cltrplusf.printed import is_figure
from cltrplusf.tables.model import Cell, Piece

_SPACED_SEP = re.compile(
    r"(?<=\d)\s*,\s*(?=\d{2,3}(?!\d))"
)  # "2 ,121.80" as a text layer spaces it

Span = tuple[float, float]


def figure(text: str) -> bool:
    """Whether a piece prints a figure, its thousands separators spaced or not."""
    return is_figure(_SPACED_SEP.sub("", text))


def docling_columns(cells: Sequence[Cell]) -> dict[int, Span]:
    """Each of Docling's columns as the median left and right edges of its one-column cells."""
    spans: dict[int, list[Span]] = {}
    for c in cells:
        if c.box is not None and c.col_end - c.col == 1 and c.text.strip():
            spans.setdefault(c.col, []).append((c.box[0], c.box[2]))
    return {
        j: (statistics.median_high([a for a, _ in v]), statistics.median_high([b for _, b in v]))
        for j, v in spans.items()
    }


def bands(lines: Sequence[Sequence[Piece]]) -> list[float]:
    """The printed figure columns: figures' right edges grouped within `TABLE_BAND_GAP`, kept where
    at least `TABLE_BAND_MIN_LINES` figures print, as each group's mean edge."""
    edges = sorted(p.box[2] for line in lines for p in line if figure(p.text))
    groups: list[list[float]] = []
    for e in edges:
        if groups and e - groups[-1][-1] <= TABLE_BAND_GAP:
            groups[-1].append(e)
        else:
            groups.append([e])
    return [statistics.fmean(g) for g in groups if len(g) >= TABLE_BAND_MIN_LINES]
