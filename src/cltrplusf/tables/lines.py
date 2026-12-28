"""A table's printed lines: its words grouped into lines, joined into pieces, split at figures,
dates made whole, and each piece marked bold or not, and its style, from its characters."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from itertools import groupby

from cltrplusf.config import TABLE_LINE_GAP, TABLE_RAISED_LIFT, TABLE_RAISED_SIZE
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
_MARK = re.compile(r"(?:\d{1,2}|\(\d{1,2}\))+|[*#$@^®™†‡§]+")  # a footnote's number or symbols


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


def _raised(glyph: Glyph, size: float, middle: float) -> bool:
    return glyph[3] < TABLE_RAISED_SIZE * size and glyph[1] < middle - TABLE_RAISED_LIFT * size


def _sup(text: str, flags: Sequence[bool]) -> str:
    """Text with each run of raised characters that is a footnote mark (`_MARK`) wrapped as
    `<sup>…</sup>`; any other ("31st") stays plain."""
    out = ""
    for up, group in groupby(zip(text, flags, strict=True), key=lambda pair: pair[1]):
        run = "".join(ch for ch, _ in group)
        out += f"<sup>{run}</sup>" if up and _MARK.fullmatch(run) else run
    return out


def _marks_word(mark: Word, line: Sequence[Word], glyphs: Sequence[Glyph]) -> bool:
    """Whether a word is a footnote mark printed small and raised right after a word of the line."""
    text, box, _ = mark
    if not _MARK.fullmatch(text) or not (chars := _inside(box, glyphs)):
        return False
    for word in line:
        _, top, right, _ = word[1]
        after = -0.5 <= box[0] - right < box[3] - box[1] and top < box[3]
        if word is not mark and after and (host := _inside(word[1], glyphs)):
            size = sorted(g[3] for g in host)[len(host) // 2]
            middle = sorted(g[1] for g in host)[len(host) // 2]
            if all(_raised(g, size, middle) for g in chars):
                return True
    return False


def marks_joined(lines: Sequence[list[Word]], glyphs: Sequence[Glyph]) -> list[list[Word]]:
    """The lines with each footnote mark grouped too high put back on the line below, where the word
    it marks prints (`_marks_word`); a line of such marks alone goes."""
    out = [list(line) for line in lines]
    for upper, lower in zip(out, out[1:], strict=False):
        for word in list(upper):
            if not _marks_word(word, upper, glyphs) and _marks_word(word, lower, glyphs):
                upper.remove(word)
                lower.append(word)
    return [line for line in out if line]


def raised(line: Sequence[Word], glyphs: Sequence[Glyph]) -> list[Word]:
    """A printed line's words with the footnote marks printed small and raised above the line's
    middle marked `<sup>…</sup>`, left to right; a mark that is a word of its own joins the word it
    follows, printed close. A word whose characters do not all show among the glyphs stays as is."""
    line = sorted(line, key=lambda w: w[1][0])
    inside = [g for w in line for g in _inside(w[1], glyphs)]
    if not inside:
        return line
    size = sorted(g[3] for g in inside)[len(inside) // 2]
    full = sorted(g[1] for g in inside if g[3] >= TABLE_RAISED_SIZE * size)
    middle = full[len(full) // 2] if full else 0.0
    out: list[Word] = []
    for text, box, spaced in line:
        chars = sorted(_inside(box, glyphs), key=lambda g: g[0])
        if len(chars) != len(text) or not any(_raised(g, size, middle) for g in chars):
            out.append((text, box, spaced))
            continue
        marked = _sup(text, [_raised(g, size, middle) for g in chars])
        whole = (
            marked.startswith("<sup>") and marked.endswith("</sup>") and marked.count("<sup>") == 1
        )
        if whole and out and box[0] - out[-1][1][2] < box[3] - box[1]:
            before, (l0, t0, _, b0), _ = out[-1]
            out[-1] = (before + marked, (l0, min(t0, box[1]), box[2], max(b0, box[3])), spaced)
        else:
            out.append((marked, box, spaced))
    return out


def lines_in(box: Box, words: Sequence[Word], glyphs: Sequence[Glyph] = ()) -> list[list[Piece]]:
    """The printed lines whose words' middles fall inside the box, top to bottom, as pieces left
    to right, raised marks kept (`raised`); empty when no word does."""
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
    for line in marks_joined(found, glyphs):
        ordered = raised(line, glyphs)
        pieces = dates_joined(split_figures(joined(ordered, height)))
        out.append([Piece(t, b, bold(b, glyphs), style(b, glyphs)) for t, b in pieces])
    return out
