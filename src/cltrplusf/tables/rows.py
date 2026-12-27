"""A table's body lines made rows: a row holds one entry per column, so one starts where a line is
drawn above it or a column prints a second figure (`row_starts`)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from cltrplusf.config import TABLE_ROW_RULE_SHARE, TABLE_RULE_JOIN
from cltrplusf.printed import nil_word, number
from cltrplusf.tables.header import (
    NUMBERING,
    headerish,
    phrases,
    section_row,
    unnumbered,
    value_phrase,
    walls,
)
from cltrplusf.tables.model import Piece, Row, Rule

_BULLET = re.compile(r"^[-–—•·*]$")


@dataclass(frozen=True)
class Line:
    """A body line as its row reads it: its label, where its text starts, its style, and whether
    it prints a value."""

    label: str
    text_x: float
    bold: bool
    values: bool


def holds_value(piece: Piece, label_right: float) -> bool:
    """Whether a piece is one of its row's values: right of the label column and a value, a dash
    or a nil word."""
    t = piece.text.strip()
    return piece.box[0] >= label_right and (
        not headerish(t, small_ok=False) or bool(_BULLET.match(t)) or nil_word(t) or t == "…"
    )


def read_line(line: Sequence[Piece], label_right: float) -> Line:
    """A printed line as its row reads it."""
    text_x = next(
        (p.box[0] for p in line if not NUMBERING.match(p.text) and not _BULLET.match(p.text)),
        line[0].box[0],
    )
    return Line(
        label=" ".join(p.text for p in line if not holds_value(p, label_right)),
        text_x=text_x,
        bold=sum(p.bold for p in line) > len(line) / 2,
        values=any(holds_value(p, label_right) for p in line),
    )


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
    into.titled = into.titled and other.titled


def ruled_gaps(lines: Sequence[Sequence[Piece]], rules: Sequence[Rule]) -> list[bool]:
    """Whether a line is drawn between each two neighbouring printed lines, across the table or
    under some of its cells."""
    out: list[bool] = []
    for a, b in zip(lines, lines[1:], strict=False):
        bottom, top = max(p.box[3] for p in a), min(p.box[1] for p in b)
        left = min(p.box[0] for p in (*a, *b))
        out.append(
            any(
                r.horizontal
                and r.end > left
                and bottom - TABLE_RULE_JOIN <= r.at <= top + TABLE_RULE_JOIN
                for r in rules
            )
        )
    return out


def rows_of(
    body: Sequence[Sequence[Piece]],
    columns: Sequence[Sequence[int]],
    label_right: float,
    first: int = 0,
    ruled: Sequence[bool] = (),
    docling: Sequence[int] = (),
    rules: Sequence[Rule] = (),
) -> list[Row]:
    """The body's lines as rows, parted where one starts (`row_starts`); `first` is the body's
    first line number, so each row records the table lines it came from; `rules` the lines drawn,
    none crossing a row that titles a section."""
    rows: list[Row] = []
    starts = row_starts(body, columns, label_right, ruled, docling)
    for i, (pieces, cols, new) in enumerate(zip(body, columns, starts, strict=True)):
        row = line_row(read_line(pieces, label_right), pieces, cols, label_right, first + i)
        row.titled = section_row(unnumbered(pieces), "body", walls=walls(pieces, rules))
        if new:
            rows.append(row)
            continue
        if not rows[-1].label and row.label:  # the label prints below its first values
            rows[-1].x, rows[-1].bold = row.x, row.bold
        merge(rows[-1], row)
    return rows


def row_starts(
    body: Sequence[Sequence[Piece]],
    columns: Sequence[Sequence[int]],
    label_right: float,
    ruled: Sequence[bool] = (),
    docling: Sequence[int] = (),
) -> list[bool]:
    """Whether a row starts at each line, by the first that answers: a line drawn above it
    (`ruled[i]`: one between lines i and i+1); no gutter above it, so the same row; a second figure
    in a column of the row; a table drawing a line under each row, so none here is the same row;
    Docling's row of each line (`docling`), a line in none (-1) a row of its own."""
    drawn = [*ruled, *[False] * (len(body) - 1 - len(ruled))]
    at = docling or [-1] * len(body)
    figures = [alone(line, cols, label_right) for line, cols in zip(body, columns, strict=True)]
    lined = _lined(figures, drawn)
    out: list[bool] = []
    held: set[int] = set()  # the columns the row so far prints a figure in
    foot: dict[int, float] = {}  # where the row so far ends in each column it prints in
    for i, line in enumerate(body):
        if i == 0 or drawn[i - 1]:
            new = True
        elif not _gutter(body[i - 1], foot, line, columns[i]):
            new = False
        elif held & figures[i]:
            new = True
        elif lined:
            new = False
        else:
            new = at[i] < 0 or at[i] != at[i - 1]
        held = figures[i] if new else held | figures[i]
        foot = {} if new else foot
        for p, c in zip(line, columns[i], strict=True):
            foot[c] = max(foot.get(c, p.box[3]), p.box[3])
        out.append(new)
    return out


def alone(line: Sequence[Piece], columns: Sequence[int], label_right: float) -> set[int]:
    """The columns a line prints a value in, standing in a phrase of values."""
    column = {id(p): c for p, c in zip(line, columns, strict=True)}
    return {
        column[id(p)]
        for phrase in phrases(line)
        if value_phrase(phrase)
        for p in phrase
        if holds_value(p, label_right)
    }


def _lined(figures: Sequence[set[int]], drawn: Sequence[bool]) -> bool:
    """Whether a table draws a line under each row, not only around its sections: no column
    prints two figures in `TABLE_ROW_RULE_SHARE` of the parts its drawn lines cut."""
    cuts = [0, *(i + 1 for i, d in enumerate(drawn) if d), len(figures)]
    parts = [figures[a:b] for a, b in zip(cuts, cuts[1:], strict=False)]
    single = sum(sum(map(len, part)) == len(set[int]().union(*part)) for part in parts)
    return len(parts) > 1 and single >= TABLE_ROW_RULE_SHARE * len(parts)


def _gutter(
    above: Sequence[Piece], foot: dict[int, float], line: Sequence[Piece], columns: Sequence[int]
) -> bool:
    """Whether a row may end above a line: space between it and the line above, or, in some
    column, between it and the row so far, ending there at `foot`."""
    if max(p.box[3] for p in above) <= min(p.box[1] for p in line):
        return True
    top: dict[int, float] = {}
    for p, c in zip(line, columns, strict=True):
        top[c] = min(top.get(c, p.box[1]), p.box[1])
    return any(c in foot and foot[c] <= y for c, y in top.items())
