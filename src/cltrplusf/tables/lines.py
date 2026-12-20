"""A table's printed lines: its words grouped into lines, joined into pieces, split at figures,
dates made whole, and each piece marked bold or not, and its style, from its characters."""

from __future__ import annotations

import ctypes
import re
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from cltrplusf.config import TABLE_LINE_GAP
from cltrplusf.geometry import (
    Word,
    crop_box,
    displayer,
    joined,
    on_display,
    page_words,
    printed_lines,
)
from cltrplusf.preparse import opened
from cltrplusf.printed import split_figures
from cltrplusf.tables.model import Box, Piece, Style

Glyph = tuple[float, float, bool, float, int]  # middle as displayed, bold, size (pt), 0xRRGGBB

_DAY = re.compile(r"^\d{1,2}(?:st|nd|rd|th)?,?$", re.I)
_MONTH = re.compile(r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?$", re.I)
_YEAR = re.compile(r"^(?:19|20)\d{2}[,.]?$")
_BOLD_NAMES = ("bold", "black", "heavy", "semibold", "demi")


def _font_name(text: pdfium.PdfTextPage, i: int) -> str:
    buf = ctypes.create_string_buffer(256)
    flags = ctypes.c_int(0)
    n = pdfium_c.FPDFText_GetFontInfo(text.raw, i, buf, 256, ctypes.byref(flags))
    return buf.value.decode("latin-1", "replace") if n else ""


def read_glyphs(path: Path, pages: Sequence[int]) -> dict[int, list[Glyph]]:
    """Every printed character of these 1-based pages: where it sits, whether its font is bold (by
    weight, or by a bold name when the weight is unset), its size (its box's height, to the half
    point: pdfium's font size is before the text matrix scales it) and its fill colour."""
    pdf = opened(path)
    out: dict[int, list[Glyph]] = {}
    try:
        for p in pages:
            page = pdf[p - 1]
            shown = displayer(page)
            text = page.get_textpage()
            red, green, blue, alpha = (ctypes.c_uint() for _ in range(4))
            try:
                glyphs: list[Glyph] = []
                for i in range(text.count_chars()):
                    if chr(pdfium_c.FPDFText_GetUnicode(text.raw, i)).isspace():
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


def _inside(box: Box, glyphs: Sequence[Glyph]) -> list[Glyph]:
    return [
        g
        for g in glyphs
        if box[0] - 0.5 <= g[0] <= box[2] + 0.5 and box[1] - 0.5 <= g[1] <= box[3] + 0.5
    ]


def bold(box: Box, glyphs: Sequence[Glyph]) -> bool:
    """Whether most characters inside the box are bold."""
    inside = Counter(g[2] for g in _inside(box, glyphs))
    return inside.most_common(1)[0][0] if inside else False


def style(box: Box, glyphs: Sequence[Glyph]) -> Style | None:
    """The style most characters inside the box print in; None when none lies inside."""
    inside = Counter((g[3], g[4], g[2]) for g in _inside(box, glyphs))
    return inside.most_common(1)[0][0] if inside else None


def dates_joined(pieces: Sequence[tuple[str, Box]]) -> list[tuple[str, Box]]:
    """Month, day and year pieces printed side by side made one piece ("March 31, 2025")."""
    out: list[tuple[str, Box]] = []
    i = 0
    while i < len(pieces):
        j = i
        kinds: list[str] = []
        while j < len(pieces) and len(kinds) < 3:
            t = pieces[j][0].strip()
            k = "m" if _MONTH.match(t) else "d" if _DAY.match(t) else "y" if _YEAR.match(t) else ""
            if not k or k in kinds:
                break
            kinds.append(k)
            j += 1
        if len(kinds) >= 2 and "m" in kinds and kinds != ["y", "m"]:
            group = pieces[i:j]
            box = (
                min(g[1][0] for g in group),
                min(g[1][1] for g in group),
                max(g[1][2] for g in group),
                max(g[1][3] for g in group),
            )
            out.append((" ".join(g[0] for g in group), box))
            i = j
        else:
            out.append(pieces[i])
            i += 1
    return out


def lines_in(box: Box, words: Sequence[Word], glyphs: Sequence[Glyph] = ()) -> list[list[Piece]]:
    """The printed lines whose words' middles fall inside the box, top to bottom, as pieces left
    to right; empty when no word does."""
    within = [
        w
        for w in words
        if box[0] - 1 <= (w[1][0] + w[1][2]) / 2 <= box[2] + 1
        and box[1] - 1 <= (w[1][1] + w[1][3]) / 2 <= box[3] + 1
    ]
    if not within:
        return []
    found, height = printed_lines(within, TABLE_LINE_GAP)
    out: list[list[Piece]] = []
    for line in found:
        ordered = sorted(line, key=lambda w: w[1][0])
        pieces = dates_joined(split_figures(joined(ordered, height)))
        out.append([Piece(t, b, bold(b, glyphs), style(b, glyphs)) for t, b in pieces])
    return out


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
