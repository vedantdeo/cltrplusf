"""What a PDF page prints and draws, placed on it as displayed (`preparse.opened`: sideways pages
upright, as Docling read them): its words, its characters with their weight, size and colour, the
rules it draws and the areas it shades. Curves (artwork) and white fills left out."""

from __future__ import annotations

import ctypes
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from cltrplusf.config import TABLE_FILL_MIN, TABLE_RULE_JOIN, TABLE_RULE_MIN, TABLE_RULE_THICK
from cltrplusf.geometry import (
    Box,
    Rule,
    Word,
    crop_box,
    displayer,
    on_display,
    page_words,
    shows,
)
from cltrplusf.preparse import opened

Glyph = tuple[float, float, bool, float, int]  # middle as displayed, bold, size (pt), 0xRRGGBB

_BOLD_NAMES = ("bold", "black", "heavy", "semibold", "demi")


def read_words(path: Path, pages: Sequence[int]) -> dict[int, list[Word]]:
    """The words of these 1-based pages of a PDF, placed on each page as displayed, boxes rounded
    to a hundredth of a point."""
    pdf = opened(path)
    try:
        out: dict[int, list[Word]] = {}
        for page_no in pages:
            page = pdf[page_no - 1]
            left, bottom, right, top = crop_box(page)
            placed = on_display(page_words(page), page.get_rotation(), right - left, top - bottom)
            out[page_no] = [
                (text, (round(a, 2), round(b, 2), round(c, 2), round(d, 2)), spaced)
                for text, (a, b, c, d), spaced in placed
            ]
        return out
    finally:
        pdf.close()


def _font_name(text: pdfium.PdfTextPage, i: int) -> str:
    buf = ctypes.create_string_buffer(256)
    flags = ctypes.c_int(0)
    n = pdfium_c.FPDFText_GetFontInfo(text.raw, i, buf, 256, ctypes.byref(flags))
    return buf.value.decode("latin-1", "replace") if n else ""


def read_glyphs(path: Path, pages: Sequence[int]) -> dict[int, list[Glyph]]:
    """Every printed character these 1-based pages show: where it sits, whether its font is bold (by
    weight, or by a bold name when the weight is unset), its size (its box's height, to the half
    point: pdfium's font size is before the text matrix scales it) and its fill colour."""
    pdf = opened(path)
    out: dict[int, list[Glyph]] = {}
    try:
        for p in pages:
            page = pdf[p - 1]
            shown, seen = displayer(page), shows(page)
            text = page.get_textpage()
            red, green, blue, alpha = (ctypes.c_uint() for _ in range(4))
            try:
                glyphs: list[Glyph] = []
                for i in range(text.count_chars()):
                    if chr(pdfium_c.FPDFText_GetUnicode(text.raw, i)).isspace():
                        continue
                    if not seen(text.get_charbox(i)):
                        continue
                    a, b, c, d = shown(text.get_charbox(i))
                    name = _font_name(text, i).lower()
                    weight = pdfium_c.FPDFText_GetFontWeight(text.raw, i)
                    bold = weight >= 600 or any(k in name for k in _BOLD_NAMES)
                    _, ly1, _, ly2 = text.get_charbox(i, loose=True)
                    size = round(abs(ly2 - ly1) * 2) / 2
                    pdfium_c.FPDFText_GetFillColor(text.raw, i, red, green, blue, alpha)
                    colour = (red.value << 16) | (green.value << 8) | blue.value
                    glyphs.append(((a + c) / 2, (b + d) / 2, bold, size, colour))
                out[p] = glyphs
            finally:
                text.close()
    finally:
        pdf.close()
    return out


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
    """Each straight shape a page draws in a colour other than white, as displayed and cut at the
    page's edges, and whether it is shaded (filled in a colour other than white)."""
    shown = displayer(page)
    width, height = page.get_size()
    fill, stroke = ctypes.c_int(), ctypes.c_int()
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH], max_depth=15):
        if not _straight(obj) or _white(obj):
            continue
        pdfium_c.FPDFPath_GetDrawMode(obj.raw, fill, stroke)
        shaded = bool(fill.value) and not _fills_white(obj)
        for x1, y1, x2, y2 in subpaths(obj):
            a, b, c, d = shown((x1, y1, x2, y2))
            left, top = max(min(a, c), 0.0), max(min(b, d), 0.0)
            right, bottom = min(max(a, c), width), min(max(b, d), height)
            if left <= right and top <= bottom:
                yield (left, top, right, bottom), shaded


def read_rules(path: Path, pages: Sequence[int]) -> dict[int, tuple[Rule, ...]]:
    """Every rule drawn on these 1-based pages, as displayed (`preparse.opened`: sideways pages
    upright, as Docling read them)."""
    pdf = opened(path)
    try:
        return {p: joined(e for box, _ in _shapes(pdf[p - 1]) for e in edges(box)) for p in pages}
    finally:
        pdf.close()


def read_fills(path: Path, pages: Sequence[int]) -> dict[int, tuple[Box, ...]]:
    """Every shaded area of these 1-based pages, as displayed: a filled shape in a colour other
    than white, wider and taller than `TABLE_FILL_MIN` (thinner ones are rules)."""
    pdf = opened(path)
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
