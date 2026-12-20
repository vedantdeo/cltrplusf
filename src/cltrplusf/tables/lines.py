"""A table's printed lines: its words grouped into lines, joined into pieces, split at figures,
dates made whole, and each piece marked bold or not, and its style, from its characters."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

from cltrplusf.config import TABLE_LINE_GAP
from cltrplusf.geometry import (
    Word,
    joined,
    printed_lines,
)
from cltrplusf.pages import Glyph
from cltrplusf.printed import split_figures
from cltrplusf.tables.model import Box, Piece, Style

_DAY = re.compile(r"^\d{1,2}(?:st|nd|rd|th)?,?$", re.I)
_MONTH = re.compile(r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?$", re.I)
_YEAR = re.compile(r"^(?:19|20)\d{2}[,.]?$")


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
