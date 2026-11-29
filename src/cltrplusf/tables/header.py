"""Where a table's body begins: the lines above its first value line are its header, less the
section labels printed right above the body."""

from __future__ import annotations

import re
from collections.abc import Sequence

from cltrplusf.config import TABLE_BAND_GAP, TABLE_BAND_MIN_LINES, TABLE_PHRASE_GAP
from cltrplusf.printed import is_figure
from cltrplusf.tables.model import Piece

_SPACED_SEP = re.compile(r"(?<=\d)\s*,\s*(?=\d{2,3}(?!\d))")
_YEAR = re.compile(r"^(?:FY\s?)?(?:19|20)\d{2}(?:[-–/]\d{2,4})?$", re.I)
_MONTH = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", re.I)
_NUMERIC_DATE = re.compile(r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}")
_SMALL = re.compile(
    r"[(-]?\d{1,2}\)?(?:\s*-\s*\d{1,2})?"
)  # 3, (2), -1, 1-2: a column's number or range
_ASCENDING = re.compile(
    r"^(?:1?2?3?4?5?6?7?8?9?)$"
)  # 234567: column numbers printed close together
NUMBERING = re.compile(r"^\(?(?:\d{1,2}|[ivxlc]{1,5}|[IVXLC]{1,5}|[a-zA-Z])[.)]?\)?$")
HEADING_WORDS = re.compile(
    r"^(particulars|description|name|sr\.?|sl\.?|s\.?\s?no\.?|no\.?|term|category|currency|nature"
    r"|type|item|less|more|up|upto|within|beyond|not|over|between|due|unbilled)$",
    re.I,
)
DASH = re.compile(r"^[-–—]$")


def headerish(text: str, small_ok: bool = True) -> bool:
    """Whether a piece may sit in a header line: words, a year, a date, column numbers; a small
    number only when `small_ok`, which a line with a row label is not."""
    t = _SPACED_SEP.sub("", text).strip()
    if not is_figure(t):
        return True
    if _YEAR.match(text.strip()) or _MONTH.search(text) or _NUMERIC_DATE.fullmatch(t):
        return True
    if _column_numbers(text.strip()):
        return True
    return small_ok and bool(_SMALL.fullmatch(t))


def _column_numbers(text: str) -> bool:
    """Whether a piece is column numbers run together as printed, "234567": three or more digits,
    no separator, each one more than the last."""
    return (
        len(text) >= 3
        and text.isdigit()
        and all(int(b) == int(a) + 1 for a, b in zip(text, text[1:], strict=False))
    )


def value(piece: Piece) -> bool:
    """Whether a piece prints a value a row can hold, not a year, date or column number."""
    return not headerish(piece.text, small_ok=False)


def _row_label(line: Sequence[Piece], label_right: float) -> bool:
    head = [
        p.text
        for p in line
        if p.box[0] < label_right
        and not is_figure(_SPACED_SEP.sub("", p.text))
        and not NUMBERING.match(p.text)
    ]
    return bool(head) and not HEADING_WORDS.match(head[0])


def body_line(line: Sequence[Piece], label_right: float) -> bool:
    """Whether a line prints a value: a figure that is not a year, date or column number, or a
    labelled row whose values are all dashes."""
    labelled = _row_label(line, label_right)
    if any(not headerish(p.text, small_ok=not labelled) for p in line):
        return True
    right = [p.text for p in line if p.box[0] >= label_right]
    return labelled and bool(right) and all(DASH.match(t.strip()) for t in right)


def one_phrase(line: Sequence[Piece], label_right: float) -> bool:
    """Whether a line is one phrase set from the label column: no column-sized gap inside it, a
    hanging number ("5.", "(ii)") allowed its tab."""
    if line[0].box[0] > label_right:
        return False
    height = max(p.box[3] - p.box[1] for p in line) or 1.0
    rest = list(line[1:]) if len(line) > 1 and NUMBERING.match(line[0].text.strip()) else list(line)
    return all(
        b.box[0] - a.box[2] <= TABLE_PHRASE_GAP * height
        for a, b in zip(rest, rest[1:], strict=False)
    )


def _phrases(line: Sequence[Piece]) -> list[list[Piece]]:
    """A line's pieces in phrases: neighbours apart by at most `TABLE_PHRASE_GAP` line heights."""
    height = max((p.box[3] - p.box[1] for p in line), default=1.0) or 1.0
    out: list[list[Piece]] = []
    for p in sorted(line, key=lambda p: p.box[0]):
        if out and p.box[0] - out[-1][-1].box[2] <= TABLE_PHRASE_GAP * height:
            out[-1].append(p)
        else:
            out.append([p])
    return out


_JOINS = re.compile(r"^(?:to|and|&|at|[-–—])$", re.I)  # "33.79% to 36.25%", "₹ 549.31 at ..."
_SIGNS = re.compile(r"^(?:₹|Rs\.?|[A-Z]{3})$")


def _value_phrase(phrase: Sequence[Piece]) -> bool:
    """A phrase of values alone: values, dashes, currency signs, dates and years, and the words
    joining them."""
    return all(_value_part(p.text.strip()) for p in phrase)


def _value_part(text: str) -> bool:
    if is_figure(_SPACED_SEP.sub("", text)):
        return True  # a value, a date or a year
    return bool(_JOINS.match(text) or _SIGNS.match(text))


def label_right(lines: Sequence[Sequence[Piece]]) -> float | None:
    """The right edge of the label column: just left of the leftmost printed column of values, a
    column being figures of three digits or more, in phrases of values alone, whose right edges
    line up within `TABLE_BAND_GAP` on `TABLE_BAND_MIN_LINES` lines or more (else the leftmost
    such figure); None when none prints. A figure in a phrase with words (units held, a rate, a
    face value inside a label) is not a value column's."""
    found = sorted(
        (p.box[2], p.box[0])
        for line in lines
        for phrase in _phrases(line)
        if _value_phrase(phrase)
        for p in phrase
        if value(p) and len(re.sub(r"\D", "", p.text)) >= 3
    )
    if not found:
        return None
    groups: list[list[tuple[float, float]]] = []
    for right, left in found:
        if groups and right - groups[-1][-1][0] <= TABLE_BAND_GAP:
            groups[-1].append((right, left))
        else:
            groups.append([(right, left)])
    columns = [g for g in groups if len(g) >= TABLE_BAND_MIN_LINES]
    return min(left for g in (columns or groups) for _, left in g) - 1


def header_rows(lines: Sequence[Sequence[Piece]], label_right: float) -> int | None:
    """How many lines are header: those before the first body line, less the one-phrase label
    lines right above it. None when no line prints a value, a table of text."""
    n = next((i for i, line in enumerate(lines) if body_line(line, label_right)), None)
    if n is None:
        return None
    while n and one_phrase(lines[n - 1], label_right) and not _names_periods(lines[n - 1]):
        n -= 1
    return n


def _names_periods(line: Sequence[Piece]) -> bool:
    """Whether a line names two periods or more, as column headings do and a row label never."""
    return sum(_PERIOD.search(p.text.strip()) is not None for p in line) >= 2


_PERIOD = re.compile(
    r"^(?:as\s+at|year\s+ended|period\s+ended|quarter\s+ended)$|(?:19|20)\d\d\b|\bFY\s?\d\d", re.I
)


_PROSE = re.compile(r"^(?:to|and|from|till|until|or|of|between)$", re.I)


def _period_line(line: Sequence[Piece], label_right: float) -> bool:
    """A line of column headings naming at least two periods, and no prose: no joining word
    ("April 2025 to May 2029"), no full stop at its end."""
    periods = sum(_PERIOD.search(p.text.strip()) is not None for p in line)
    prose = any(_PROSE.match(p.text.strip()) for p in line) or line[-1].text.rstrip().endswith(".")
    return periods >= 2 and not prose and _heading_only(line, label_right)


def _heading_only(line: Sequence[Piece], label_right: float) -> bool:
    """A line printing only column headings: every piece reaching past the label column (a heading
    may be wider than the figures under it), no value."""
    return all(p.box[2] > label_right for p in line) and not body_line(line, label_right)


def block_heads(body: Sequence[Sequence[Piece]], label_right: float) -> list[tuple[int, int]]:
    """Header lines printed inside a table's body, each opening a block of rows, as (start, end)
    body line spans: a line of column headings naming at least two periods, with the heading
    lines right above and below it. Never the body's first or last line."""
    out: list[tuple[int, int]] = []
    i = 1
    while i < len(body) - 1:
        if not _period_line(body[i], label_right):
            i += 1
            continue
        start, end = i, i + 1
        floor = out[-1][1] if out else 1
        while start > floor and _heading_only(body[start - 1], label_right):
            start -= 1
        while end < len(body) and _heading_only(body[end], label_right):
            end += 1
        out.append((start, end))
        i = end
    return out
