"""The lines a page draws, placed on it as displayed: straight rules, and the edges of the
rectangles it fills or strokes (shaded cells, column bands, boxes), each run along one line joined
where its pieces touch, apart where they break; and the areas it shades. Curves (artwork) and
white fills left out."""

from __future__ import annotations

import ctypes
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from cltrplusf import line_rows
from cltrplusf.config import TABLE_FILL_MIN, TABLE_RULE_JOIN, TABLE_RULE_MIN, TABLE_RULE_THICK
from cltrplusf.filed import _opened
from cltrplusf.tables.model import Box, Rule


def _straight(obj: pdfium.PdfObject) -> bool:
    """Whether a path is drawn of straight segments only: a rule or a rectangle, not artwork."""
    count = pdfium_c.FPDFPath_CountSegments(obj.raw)
    for i in range(count):
        segment = pdfium_c.FPDFPath_GetPathSegment(obj.raw, i)
        if pdfium_c.FPDFPathSegment_GetType(segment) == pdfium_c.FPDF_SEGMENT_BEZIERTO:
            return False
    return count > 0


def _white(obj: pdfium.PdfObject) -> bool:
    """Whether a path only fills white: a background, drawing nothing a reader sees."""
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    pdfium_c.FPDFPath_GetDrawMode(obj.raw, fill, stroke)
    if stroke.value or not fill.value:
        return False
    return _fills_white(obj)


def _fills_white(obj: pdfium.PdfObject) -> bool:
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    pdfium_c.FPDFPageObj_GetFillColor(obj.raw, r, g, b, a)
    return min(r.value, g.value, b.value) >= 250


def subpaths(obj: pdfium.PdfObject) -> list[Box]:
    """The bounds of each shape a path draws (a move starts the next), in the space of its
    bounds: one path can fill several rectangles apart."""
    matrix = obj.get_matrix()
    out: list[Box] = []
    points: list[tuple[float, float]] = []
    x, y = ctypes.c_float(), ctypes.c_float()
    for i in range(pdfium_c.FPDFPath_CountSegments(obj.raw)):
        segment = pdfium_c.FPDFPath_GetPathSegment(obj.raw, i)
        pdfium_c.FPDFPathSegment_GetPoint(segment, x, y)
        if pdfium_c.FPDFPathSegment_GetType(segment) == pdfium_c.FPDF_SEGMENT_MOVETO and points:
            out.append(_bounds(points))
            points = []
        points.append(matrix.on_point(x.value, y.value))
    if points:
        out.append(_bounds(points))
    return out


def _bounds(points: Sequence[tuple[float, float]]) -> Box:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def edges(box: Box) -> list[Rule]:
    """The rules a drawn shape makes: a thin one is a rule along its longer side; a thicker one, an
    area, gives its four edges. Short pieces are kept here and dropped once joined (`joined`)."""
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    if width > TABLE_RULE_THICK and height > TABLE_RULE_THICK:
        return [
            Rule(True, top, left, right),
            Rule(True, bottom, left, right),
            Rule(False, left, top, bottom),
            Rule(False, right, top, bottom),
        ]
    if width >= height:
        return [Rule(True, (top + bottom) / 2, left, right)]
    return [Rule(False, (left + right) / 2, top, bottom)]


def joined(rules: Iterable[Rule]) -> tuple[Rule, ...]:
    """Rules along one line (within `TABLE_RULE_JOIN` of each other) whose pieces touch or overlap
    joined into one, apart where they break; a line shorter than `TABLE_RULE_MIN` once joined is a
    mark and dropped. Sorted by direction, position and start."""
    pieces, out = list(rules), list[Rule]()
    for horizontal in (True, False):
        along: list[list[Rule]] = []  # pieces grouped by position first, then each by start
        for r in sorted((r for r in pieces if r.horizontal == horizontal), key=lambda r: r.at):
            if along and r.at - along[-1][-1].at <= TABLE_RULE_JOIN:
                along[-1].append(r)
            else:
                along.append([r])
        for group in along:
            at = group[0].at
            run: list[Rule] = []
            for r in sorted(group, key=lambda r: r.start):
                if run and r.start <= run[-1].end + TABLE_RULE_JOIN:
                    run[-1] = Rule(horizontal, at, run[-1].start, max(run[-1].end, r.end))
                else:
                    run.append(Rule(horizontal, at, r.start, r.end))
            out.extend(r for r in run if r.end - r.start >= TABLE_RULE_MIN)
    return tuple(sorted(out, key=lambda r: (not r.horizontal, r.at, r.start)))


def _shapes(page: pdfium.PdfPage) -> Iterator[tuple[Box, bool]]:
    """Each straight shape a page draws in a colour other than white, as displayed, and whether
    it is shaded (filled in a colour other than white)."""
    left, bottom, right, top = line_rows.crop_box(page)
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH], max_depth=15):
        if not _straight(obj) or _white(obj):
            continue
        pdfium_c.FPDFPath_GetDrawMode(obj.raw, fill, stroke)
        shaded = bool(fill.value) and not _fills_white(obj)
        for x1, y1, x2, y2 in subpaths(obj):
            a, b, c, d = line_rows.displayed(
                (x1 - left, y1 - bottom, x2 - left, y2 - bottom),
                page.get_rotation(),
                right - left,
                top - bottom,
            )
            yield (min(a, c), min(b, d), max(a, c), max(b, d)), shaded


def read_rules(path: Path, pages: Sequence[int]) -> dict[int, tuple[Rule, ...]]:
    """Every rule drawn on these 1-based pages, as displayed (`filed._opened`: sideways pages
    upright, as Docling read them)."""
    pdf = _opened(path)
    try:
        return {p: joined(e for box, _ in _shapes(pdf[p - 1]) for e in edges(box)) for p in pages}
    finally:
        pdf.close()


def read_fills(path: Path, pages: Sequence[int]) -> dict[int, tuple[Box, ...]]:
    """Every shaded area of these 1-based pages, as displayed: a filled shape in a colour other
    than white, wider and taller than `TABLE_FILL_MIN` (thinner ones are rules)."""
    pdf = _opened(path)
    try:
        return {
            p: tuple(
                box
                for box, shaded in _shapes(pdf[p - 1])
                if shaded and box[2] - box[0] > TABLE_FILL_MIN and box[3] - box[1] > TABLE_FILL_MIN
            )
            for p in pages
        }
    finally:
        pdf.close()


def within(rules: Iterable[Rule], box: Box, margin: float = 2.0) -> tuple[Rule, ...]:
    """The rules crossing a table's box, clipped to it: a horizontal rule whose height lies in the
    box, a vertical one whose x does."""
    left, top, right, bottom = box
    out: list[Rule] = []
    for r in rules:
        lo, hi = (left, right) if r.horizontal else (top, bottom)
        span = (top, bottom) if r.horizontal else (left, right)
        if span[0] - margin <= r.at <= span[1] + margin and r.end > lo and r.start < hi:
            out.append(Rule(r.horizontal, r.at, max(r.start, lo), min(r.end, hi)))
    return tuple(out)


def fills_within(fills: Iterable[Box], box: Box) -> tuple[Box, ...]:
    """The shaded areas overlapping a table's box, clipped to it."""
    left, top, right, bottom = box
    return tuple(
        (max(f[0], left), max(f[1], top), min(f[2], right), min(f[3], bottom))
        for f in fills
        if f[2] > left and f[0] < right and f[3] > top and f[1] < bottom
    )
