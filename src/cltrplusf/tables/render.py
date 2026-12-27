"""A read table printed back: as a grid of strings, one row per header line and per body row, in
print order, in the table's own columns (`columns.place`); and as a `Grid` laid out as printed."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

from cltrplusf.chunk import scale_of
from cltrplusf.config import TABLE_PHRASE_GAP, TABLE_RULE_JOIN
from cltrplusf.tables.columns import place, segments
from cltrplusf.tables.model import Grid, GridCell, Piece, Row, Rule, Table
from cltrplusf.tables.prior import PREVIOUS, year_back

Rows = tuple[tuple[str, ...], ...]

_DIGIT = re.compile(r"\d")


def _phrases(line: Sequence[Piece], homes: Sequence[int]) -> list[tuple[list[Piece], set[int]]]:
    """A header line's words joined into phrases, with the columns their words sit in: neighbours
    join across a gap under `TABLE_PHRASE_GAP` line heights, unless both hold a digit."""
    height = max((p.box[3] - p.box[1] for p in line), default=1.0) or 1.0
    out: list[tuple[list[Piece], set[int]]] = []
    for piece, home in sorted(zip(line, homes, strict=True), key=lambda pair: pair[0].box[0]):
        if out:
            words, at = out[-1]
            last = words[-1]
            near = piece.box[0] - last.box[2] <= TABLE_PHRASE_GAP * height
            if near and not (_DIGIT.search(last.text) and _DIGIT.search(piece.text)):
                words.append(piece)
                at.add(home)
                continue
        out.append(([piece], {home}))
    return out


def _line_row(
    line: Sequence[Piece],
    homes: Sequence[int],
    width: int,
    below: Sequence[tuple[Piece, int]] = (),
) -> tuple[str, ...]:
    """A header line as a row: each phrase printed whole in every column its words sit in, and a
    heading over subheadings (`below`: the header text under it, with its columns) in every
    column from its first subheading's to its last's, so it reads as one merged cell."""
    out: list[list[str]] = [[] for _ in range(width)]
    for words, at in _phrases(line, homes):
        lo, hi = min(p.box[0] for p in words) - 0.5, max(p.box[2] for p in words) + 0.5
        under = {j for q, j in below if lo <= q.box[0] and q.box[2] <= hi}
        if len(under) > 1:
            at = at | set(range(min(under), max(under) + 1))
        for j in sorted(at):
            out[j].append(" ".join(p.text for p in words))
    return tuple(" ".join(texts) for texts in out)


def _clusters(pieces: Sequence[Piece], gap: float) -> list[list[Piece]]:
    """Pieces grouped left to right where their x-ranges overlap or lie within `gap`."""
    out: list[list[Piece]] = []
    right = float("-inf")
    for p in sorted(pieces, key=lambda p: p.box[0]):
        if out and p.box[0] <= right + gap:
            out[-1].append(p)
        else:
            out.append([p])
            right = float("-inf")
        right = max(right, p.box[2])
    return out


def _bands(table: Table, head_segments: Sequence[Rule]) -> list[list[int]]:
    """The header's lines grouped into drawn rows: split at each horizontal rule, and each top or
    foot of a vertical segment, between them; the table's unit line (`_unit_line`) in none."""
    head = table.lines[: table.header_lines]
    top = min(p.box[1] for line in head for p in line)
    bottom = max(p.box[3] for line in head for p in line)
    ys = sorted(
        {r.at for r in table.rules if r.horizontal and top < r.at < bottom}
        | {y for s in head_segments for y in (s.start, s.end) if top < y < bottom}
    )
    out: dict[int, list[int]] = {}
    unit = _unit_line(table)
    for i, line in enumerate(head):
        if i == unit:
            continue
        middle = (min(p.box[1] for p in line) + max(p.box[3] for p in line)) / 2
        out.setdefault(sum(y < middle for y in ys), []).append(i)
    return [out[k] for k in sorted(out)]


def _drawn_head(table: Table, width: int) -> tuple[Rows, list[list[int]]] | None:
    """The header as drawn, when vertical segments reach into it: one row per drawn band
    (`_bands`), each band parted at the segments crossing it; a part's text one cell over every
    column under it, past the label columns its text does not reach, or, holding headings set
    apart (`TABLE_PHRASE_GAP`), each column under the nearest, and a heading no column took added
    to the nearest column's cell; with each position's cell, numbered (-1 for none). None when
    nothing is drawn there."""
    head = [line for line in table.lines[: table.header_lines] if line]
    if not head or not table.columns:
        return None
    left = min(p.box[0] for line in table.lines for p in line) + TABLE_RULE_JOIN
    right = max(p.box[2] for line in table.lines for p in line) - TABLE_RULE_JOIN
    top = min(p.box[1] for line in head for p in line)
    bottom = max(p.box[3] for line in head for p in line)
    drawn = [
        s
        for s in segments(table.rules, table.lines)
        if left < s.at < right and s.start < bottom and s.end > top
    ]
    if not drawn:
        return None
    columns = table.columns[:width]
    middles = [(a + b) / 2 for a, b in columns]
    first = next((j for j, (_, b) in enumerate(columns) if b > table.label_right), 0)
    rows: list[tuple[str, ...]] = []
    ids: list[list[int]] = []
    cell = 0
    for band in _bands(table, drawn):
        lines = [table.lines[i] for i in band]
        pieces = [p for line in lines for p in line]
        y0, y1 = min(p.box[1] for p in pieces), max(p.box[3] for p in pieces)
        cuts = [s.at for s in drawn if min(s.end, y1) - max(s.start, y0) >= 0.5 * (y1 - y0)]
        edges = [float("-inf"), *sorted(cuts), float("inf")]
        height = max(p.box[3] - p.box[1] for p in pieces) or 1.0
        order = {id(p): k for k, line in enumerate(lines) for p in line}
        out: list[list[tuple[float, str]]] = [[] for _ in range(width)]
        at = [-1] * width
        stray: list[tuple[float, str]] = []
        for a, b in zip(edges, edges[1:], strict=False):
            inside = [p for p in pieces if a < (p.box[0] + p.box[2]) / 2 <= b]
            groups = _clusters(inside, TABLE_PHRASE_GAP * height)
            if not groups:
                continue
            centres = [(min(p.box[0] for p in g) + max(p.box[2] for p in g)) / 2 for g in groups]
            texts = [
                " ".join(p.text for p in sorted(g, key=lambda p: (order[id(p)], p.box[0])))
                for g in groups
            ]
            under = [j for j, m in enumerate(middles) if a < m < b]
            if under:
                reached = [
                    j
                    for j in under
                    if any(columns[j][0] < p.box[2] and p.box[0] < columns[j][1] for p in inside)
                ]
                lo, hi = min(reached, default=under[0]), max(reached, default=under[-1])
                under = [j for j in under if j >= first or lo <= j <= hi]
            taken: set[int] = set()
            for j in under:
                k = min(range(len(groups)), key=lambda k: abs(centres[k] - middles[j]))
                out[j], at[j] = [(centres[k], texts[k])], cell + k
                taken.add(k)
            stray.extend((centres[k], texts[k]) for k in range(len(groups)) if k not in taken)
            cell += len(groups)
        for x, text in stray:  # a phrase no column took joins the nearest column's cell
            j = min(range(len(middles)), key=lambda j: abs(middles[j] - x))
            out[j].append((x, text))
            at[j], cell = cell, cell + 1
        rows.append(tuple(" ".join(t for _, t in sorted(texts)) for texts in out))
        ids.append(at)
    return tuple(rows), ids


def _unit_line(table: Table) -> int | None:
    """The header line left out as the table's unit (`Table.unit`): its one line stating a unit,
    when that line is the unit as read and nothing else. Units on several lines are the columns'."""
    head = table.lines[: table.header_lines]
    stating = [i for i, line in enumerate(head) if scale_of(" ".join(p.text for p in line))]
    if len(stating) != 1:
        return None
    i = stating[0]
    return i if " ".join(p.text for p in head[i]).strip() == table.unit else None


def _drawn_cells(rows: Rows, ids: Sequence[Sequence[int]]) -> list[GridCell]:
    """Drawn header rows as cells: positions of one numbered cell side by side as one span."""
    cells: list[GridCell] = []
    for r, (row, at) in enumerate(zip(rows, ids, strict=True)):
        c = 0
        while c < len(row):
            end = c + 1
            while at[c] >= 0 and end < len(row) and at[end] == at[c]:
                end += 1
            cells.append(GridCell(r, c, row[c], 1, end - c))
            c = end
    return cells


def _year_back(lines: Rows, width: int, total: int) -> Rows:
    """Header lines widened to `total` columns, column `width + j` heading column `j`'s previous
    year: its header a year back, or the header marked `(previous year)` on its last line when
    it names no year; nothing over the label column."""
    out: list[tuple[str, ...]] = [tuple(line) for line in lines]
    for j in range(total - width):
        texts = [line[j] if j else "" for line in lines]
        dated = any(t and year_back(t) != f"{t} {PREVIOUS}" for t in texts)
        for k, t in enumerate(texts):
            if dated:
                extra = year_back(t) if t and year_back(t) != f"{t} {PREVIOUS}" else t
            elif j and k == len(texts) - 1:
                extra = year_back(t)
            else:
                extra = ""
            out[k] = (*out[k], extra)
    return tuple(out)


def _title(row: Row) -> bool:
    """A row printing no value whose label holds every word of its cells: a title, printed whole."""
    if row.values or not row.cells.get(0, "").strip():
        return False
    words = Counter(w for text in row.cells.values() for w in text.split())
    return not words - Counter(row.label.split())


def grid_rows(table: Table) -> tuple[Rows, Rows]:
    """The table's header rows, less its unit line (`_unit_line`), and its body rows with each
    block's header lines where they print; a body row holds its label in column 0 and each cell in
    its own column. Columns past the printed ones hold previous years folded from brackets
    (`prior.fold`), headed a year back. The body rows of the boxes it continues into follow its
    own, their header printed once."""
    columns = place(table.lines, table.columns)
    width = 1 + max((c for line in columns for c in line), default=0)
    total = max([width] + [1 + max(r.cells, default=0) for r in table.rows])

    def rows(start: int, end: int) -> Rows:
        return tuple(
            _line_row(
                table.lines[i],
                columns[i],
                width,
                [
                    (p, j)
                    for k in range(i + 1, end)
                    for p, j in zip(table.lines[k], columns[k], strict=True)
                ],
            )
            for i in range(start, end)
        )

    drawn = _drawn_head(table, width)
    if drawn is not None:
        printed = drawn[0]
    else:
        unit = _unit_line(table)
        printed = tuple(r for i, r in enumerate(rows(0, table.header_lines)) if i != unit)
    head = _year_back(printed, width, total)
    placed_rows: list[tuple[int, tuple[str, ...]]] = []
    for start, end in table.blocks[1:]:
        lines = rows(start, end)
        lines = _year_back(lines, width, total)
        placed_rows.extend(zip(range(start, end), lines, strict=True))
    for row in table.rows:
        if table.kind == "figures" and _title(row):
            printed = (row.label, *[""] * (total - 1))  # a section or block title: words only
        else:
            printed = tuple(row.cells.get(j, "") for j in range(total))
        placed_rows.append((min(row.lines, default=table.header_lines), printed))
    body = tuple(printed for _, printed in sorted(placed_rows, key=lambda pair: pair[0]))
    said = Counter(w for r in head for w in _words(r))
    for part in table.parts:
        more = grid_rows(part)[1]
        while more and _words(more[0]) and Counter(_words(more[0])) <= said:
            more = more[1:]  # the header printed again, read as its first rows
        body += more
    wide = max((len(r) for r in (*head, *body)), default=0)
    return tuple(_padded(r, wide) for r in head), tuple(_padded(r, wide) for r in body)


def stacked_rows(tables: Sequence[Table]) -> tuple[Rows, Rows]:
    """The first table's rows (`grid_rows`), its body followed by each later table's title, unit,
    header and body rows, all as wide as the widest."""
    head, body = grid_rows(tables[0])
    for table in tables[1:]:
        said = tuple((text,) for text in (table.title, table.unit) if text)
        body = (*body, *said, *(row for rows in grid_rows(table) for row in rows))
    wide = max((len(r) for r in (*head, *body)), default=0)
    return tuple(_padded(r, wide) for r in head), tuple(_padded(r, wide) for r in body)


def _words(row: tuple[str, ...]) -> list[str]:
    return " ".join(row).casefold().split()


def _padded(row: tuple[str, ...], width: int) -> tuple[str, ...]:
    return row + ("",) * (width - len(row))


def _unfolded(table: Table, head: Rows, body: Rows) -> list[list[str]]:
    """The grid as printed: previous years folded into columns past the printed width
    (`prior.fold`) put back on a row of their own under their row; their headers dropped."""
    width = 1 + max((c for line in place(table.lines, table.columns) for c in line), default=0)
    out = [list(r[:width]) for r in head]
    for r in body:
        out.append(list(r[:width]))
        extra = list(r[width : 2 * width])  # column j's previous year sits at width + j
        if any(t.strip() for t in extra):
            out.append(extra + [""] * (width - len(extra)))
    return out


def as_cells(rows: Sequence[Sequence[str]], header: int) -> tuple[GridCell, ...]:
    """Grid rows as cells: in the first `header` rows, equal text side by side one spanning cell;
    every other position a cell of its own."""
    cells: list[GridCell] = []
    for r, row in enumerate(rows):
        c = 0
        while c < len(row):
            end = c + 1
            if r < header and row[c].strip():
                while end < len(row) and row[end] == row[c]:
                    end += 1
            cells.append(GridCell(r, c, row[c], 1, end - c))
            c = end
    return tuple(cells)


def grid(table: Table) -> Grid:
    """The table as printed (`grid_rows`, previous years unfolded), header text repeated over
    columns one spanning cell, with its unit and title."""
    head, body = grid_rows(table)
    cells = as_cells(_unfolded(table, head, body), len(head))
    drawn = _drawn_head(
        table, 1 + max((c for line in place(table.lines, table.columns) for c in line), default=0)
    )
    if drawn is not None:  # drawn cells keep apart, equal text or not
        cells = (*_drawn_cells(*drawn), *(c for c in cells if c.row >= len(head)))
    return Grid(cells, len(head), table.unit, table.title)
