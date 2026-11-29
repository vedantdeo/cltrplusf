"""A table's body lines made rows: a label wrapped over lines joined, whether it continues the row
above, runs into the row below, or wraps around its own values; never across a drawn rule, and in a
table ruled row by row, a ruled group's lines one row."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from cltrplusf.config import (
    TABLE_ROW_RULE_MIN,
    TABLE_ROW_RULE_REACH,
    TABLE_ROW_RULE_SHARE,
    TABLE_RULE_JOIN,
    TABLE_SAME_INDENT,
)
from cltrplusf.printed import number
from cltrplusf.tables.header import NUMBERING, headerish
from cltrplusf.tables.model import Piece, Row, Rule

Wrap = Literal["up", "down", "none"]
Gap = Literal["row", "cells", "none"]  # what is drawn between two lines (`ruled_gaps`)

CONNECTIVE = re.compile(
    r"(?:\b(?:of|and|or|to|for|in|on|at|by|from|with|the|than|other|under|including|towards"
    r"|between|less|net|(?-i:a|an))|[,(&/–-])$",  # "Class A" is not the article
    re.I,
)
_OPENER = re.compile(r"^[a-z(]")  # a line opening lowercase or with "(" carries a phrase on
_BULLET = re.compile(r"^[-–—•·*]$")
_NIL_WORDS = ("Nil", "NA", "N.A.", "…")


@dataclass(frozen=True)
class Line:
    """A body line as the wrap rule reads it."""

    text: str
    label: str
    text_x: float
    numbered: bool
    bold: bool
    values: bool


def holds_value(piece: Piece, label_right: float) -> bool:
    """Whether a piece is one of its row's values: right of the label column and a value, a dash
    or a nil word."""
    t = piece.text.strip()
    return piece.box[0] >= label_right and (
        not headerish(t, small_ok=False) or bool(_BULLET.match(t)) or t in _NIL_WORDS
    )


def read_line(line: Sequence[Piece], label_right: float) -> Line:
    """What the wrap rule needs of a line: its label, where its text starts, its style."""
    first = line[0].text
    text_x = next(
        (p.box[0] for p in line if not NUMBERING.match(p.text) and not _BULLET.match(p.text)),
        line[0].box[0],
    )
    return Line(
        text=" ".join(p.text for p in line),
        label=" ".join(p.text for p in line if not holds_value(p, label_right)),
        text_x=text_x,
        numbered=bool(NUMBERING.match(first) or _BULLET.match(first)),
        bold=sum(p.bold for p in line) > len(line) / 2,
        values=any(holds_value(p, label_right) for p in line),
    )


def _opens(line: Line) -> bool:
    return not line.numbered and bool(_OPENER.match(line.text))


def _unclosed(label: str) -> bool:
    return label.count("(") > label.count(")") or label.count("[") > label.count("]")


def _same_indent(a: Line, b: Line) -> bool:
    return abs(a.text_x - b.text_x) <= TABLE_SAME_INDENT


def wrap(lines: Sequence[Line], i: int) -> Wrap:
    """For a line printing only a label: whether it continues the row above (up), runs into the
    row below (down), or stands alone (none). Lines printing only values are passed over above."""
    me = lines[i]
    prev = next((lines[j] for j in range(i - 1, -1, -1) if lines[j].label), None)
    nxt = lines[i + 1] if i + 1 < len(lines) else None
    after = lines[i + 2] if i + 2 < len(lines) else None
    if prev and prev.bold == me.bold and me.text_x >= prev.text_x - 1 and not me.numbered:
        if _opens(me) or CONNECTIVE.search(prev.label) or _unclosed(prev.label):
            return "up"
    if (
        nxt
        and nxt.values
        and not nxt.label
        and after
        and after.label
        and not after.values
        and _same_indent(after, me)
        and not after.numbered
    ):
        if _opens(after) or CONNECTIVE.search(me.label) or _unclosed(me.label):
            return "down"  # the label, its values on a line of their own, the label's second line
    if nxt and nxt.label and nxt.bold == me.bold and _same_indent(nxt, me) and not nxt.numbered:
        if _opens(nxt) or CONNECTIVE.search(me.label) or _unclosed(me.label):
            return "down"
        if nxt.values and not me.bold and not me.label.endswith(":"):
            return "down"  # a plain label over a row at its own indent: that row's first line
    return "none"


def line_row(
    line: Line, pieces: Sequence[Piece], columns: Sequence[int], label_right: float, at: int
) -> Row:
    """One line as a row: its pieces in their columns, its values read, table line `at`."""
    cells: dict[int, str] = {}
    values: dict[int, tuple[float, int]] = {}
    for p, c in zip(pieces, columns, strict=True):
        cells[c] = f"{cells.get(c, '')} {p.text}".strip()
        if holds_value(p, label_right):
            read = number(p.text)
            if read is not None:
                values[c] = (read[0], read[1])
    return Row(line.label, cells, values, line.text_x, line.bold, [at])


def merge(into: Row, other: Row) -> None:
    """Another row's label, cells, values and lines joined onto `into`."""
    into.label = f"{into.label} {other.label}".strip()
    for c, t in other.cells.items():
        into.cells[c] = f"{into.cells.get(c, '')} {t}".strip()
    into.values.update(other.values)
    into.lines.extend(other.lines)


def ruled_gaps(lines: Sequence[Sequence[Piece]], rules: Sequence[Rule]) -> list[Gap]:
    """What is drawn between each two neighbouring lines: a rule reaching back to where their text
    starts parts them as rows ("row"); one starting further right parts only the cells above it
    ("cells")."""
    out: list[Gap] = []
    for a, b in zip(lines, lines[1:], strict=False):
        bottom, top = max(p.box[3] for p in a), min(p.box[1] for p in b)
        left = min(p.box[0] for p in (*a, *b))
        between = [
            r
            for r in rules
            if r.horizontal and bottom - TABLE_RULE_JOIN <= r.at <= top + TABLE_RULE_JOIN
        ]
        if any(r.start <= left + TABLE_ROW_RULE_REACH and r.end > left for r in between):
            out.append("row")
        else:
            out.append("cells" if between else "none")
    return out


def rows_of(
    body: Sequence[Sequence[Piece]],
    columns: Sequence[Sequence[int]],
    label_right: float,
    first: int = 0,
    ruled: Sequence[Gap] = (),
) -> list[Row]:
    """The body's lines as rows, wrapped labels joined but never across a rule parting rows
    (`ruled[i]`: what is drawn between lines i and i+1); `first` is the body's first line number,
    so each row records the table lines it came from. Where most ruled groups print one value
    line, each such group's label lines at that line's indent and weight join its row, across no
    rule at all (`_ruled_row`)."""
    if "row" not in ruled:
        return _rows(body, columns, label_right, first)
    read = [read_line(line, label_right) for line in body]
    cuts = [0, *(i + 1 for i, r in enumerate(ruled) if r == "row"), len(body)]
    groups = list(zip(cuts, cuts[1:], strict=False))
    valued = [sum(line.values for line in read[s:e]) for s, e in groups]
    priced = [v for v in valued if v]
    by_row = len(priced) >= TABLE_ROW_RULE_MIN and (
        sum(v == 1 for v in priced) >= TABLE_ROW_RULE_SHARE * len(priced)
    )
    rows: list[Row] = []
    for (s, e), v in zip(groups, valued, strict=True):
        if by_row and v == 1:
            parted = [g == "cells" for g in ruled[s : e - 1]]
            rows.extend(
                _ruled_row(body[s:e], columns[s:e], read[s:e], label_right, first + s, parted)
            )
        else:
            rows.extend(_rows(body[s:e], columns[s:e], label_right, first + s))
    return rows


def _joins(line: Line, row: Line, above: bool) -> bool:
    """Whether a label line in a ruled group carries on the row of its value line: at its weight,
    and at its indent or, a label hanging, left of it above or right of it below."""
    if line.bold != row.bold:
        return False
    hang = row.text_x - line.text_x if above else line.text_x - row.text_x
    return hang >= -TABLE_SAME_INDENT


def _ruled_row(
    body: Sequence[Sequence[Piece]],
    columns: Sequence[Sequence[int]],
    read: Sequence[Line],
    label_right: float,
    first: int,
    parted: Sequence[bool] = (),
) -> list[Row]:
    """A ruled group printing one value line, read as usual, then the label rows next to that
    line's row joined into it where their lines sit at its indent and weight (a value line printing
    no label: its nearest label line's), up to a numbered line, which opens a row, or a rule under
    some cells (`parted[i]`: one between lines i and i+1)."""
    rows = _rows(body, columns, label_right, first)
    k = next(i for i, line in enumerate(read) if line.values)
    near = sorted(range(len(read)), key=lambda i: (abs(i - k), i > k))
    like = read[next((i for i in near if read[i].label), k)]

    def joins(row: Row, above: bool) -> bool:
        return all(_joins(read[n - first], like, above) for n in row.lines)

    def opens(row: Row) -> bool:
        line = read[row.lines[0] - first]
        return line.numbered and bool(line.label)  # a lone figure is a value, not a serial number

    def apart(row: Row) -> bool:  # a rule drawn right above the row
        i = row.lines[0] - first - 1
        return i < len(parted) and parted[i]

    r = next(i for i, row in enumerate(rows) if first + k in row.lines)
    while r > 0 and not opens(rows[r]) and not apart(rows[r]) and joins(rows[r - 1], above=True):
        merge(rows[r - 1], rows.pop(r))
        r -= 1
    while r + 1 < len(rows) and not opens(rows[r + 1]) and not apart(rows[r + 1]):
        if not joins(rows[r + 1], above=False):
            break
        merge(rows[r], rows.pop(r + 1))
    return rows


def _rows(
    body: Sequence[Sequence[Piece]],
    columns: Sequence[Sequence[int]],
    label_right: float,
    first: int,
) -> list[Row]:
    read = [read_line(line, label_right) for line in body]
    rows: list[Row] = []
    carry: Row | None = None
    for i, (line, pieces, cols) in enumerate(zip(read, body, columns, strict=True)):
        how: Wrap = wrap(read, i) if not line.values and line.label else "none"
        row = line_row(line, pieces, cols, label_right, first + i)
        if how == "up" and rows and carry is None:
            merge(rows[-1], row)
            continue
        if carry is not None:
            merge(carry, row)
            row, carry = carry, None
        if how == "down":
            carry = row
            continue
        rows.append(row)
    if carry is not None:
        rows.append(carry)
    return rows
