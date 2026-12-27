"""A table's columns found from what its page draws and where its words print: drawn column lines
part it, and in each part candidate gutters (body gaps, gaps between figure columns, breaks in row
rules) are made lines where the header accepts them; every piece placed in a column; Docling's
columns only checked against them."""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Sequence

from cltrplusf.config import (
    TABLE_COLUMN_BREAK_MIN,
    TABLE_GUTTER_SHARE,
    TABLE_HEADER_RANGE_MIN_CHARS,
    TABLE_LABEL_GUTTER_MIN,
    TABLE_RULE_JOIN,
    TABLE_SERIAL_MIN_LINES,
    TABLE_SPAN_VETO_SHARE,
)
from cltrplusf.tables.bands import bands, docling_columns, figure
from cltrplusf.tables.header import (
    NUMBERING,
    char_width,
    gutter_floor,
    section_row,
    unit_line,
    value,
    walls,
)
from cltrplusf.tables.model import Box, Cell, Departure, Extent, Piece, Rule
from cltrplusf.tables.phrases import spans

DOCLING_DEPARTURES: dict[str, str] = {  # column lines we leave out by decision, by name
    "serial-unheaded": "a serial column with no heading of its own joins its labels (2026-12-22)",
}


def _height(lines: Iterable[Sequence[Piece]]) -> float:
    heights = [p.box[3] - p.box[1] for line in lines for p in line]
    return statistics.median(heights) if heights else 1.0


def _crossings(lines: Sequence[Sequence[Piece]], left: float, right: float) -> int:
    """How many of `lines` print a piece across the open interval (left, right)."""
    return sum(any(p.box[0] < right and p.box[2] > left for p in line) for line in lines)


def _gaps(
    lines: Sequence[Sequence[Piece]], left: float, right: float, share: float = TABLE_GUTTER_SHARE
) -> list[Extent]:
    """The x-ranges in [left, right] that at most `share` of `lines` print across, left to
    right."""
    allowed = int(share * len(lines))
    edges = sorted(
        {left, right, *(x for line in lines for p in line for x in (p.box[0], p.box[2]))}
    )
    edges = [x for x in edges if left <= x <= right]
    out: list[Extent] = []
    for a, b in zip(edges, edges[1:], strict=False):
        if b > a and _crossings(lines, a, b) <= allowed:
            if out and out[-1][1] == a:
                out[-1] = (out[-1][0], b)
            else:
                out.append((a, b))
    return out


def _figure_gaps(region: Extent, body: Sequence[Sequence[Piece]]) -> list[Extent]:
    """The gaps between neighbouring printed figure columns in a region, left to right: from the
    earlier column's rightmost figure end to the later's leftmost figure start, where all of the
    later's figures start right of the earlier's."""
    inside = [[p for p in line if region[0] <= p.box[0] and p.box[2] <= region[1]] for line in body]
    found = bands(inside)
    if len(found) < 2:
        return []
    figures = [p for line in inside for p in line if figure(p.text)]
    by_band: dict[float, list[Piece]] = {}
    for p in figures:
        by_band.setdefault(min(found, key=lambda x: abs(p.box[2] - x)), []).append(p)
    out: list[Extent] = []
    for e, f in zip(found, found[1:], strict=False):
        before, after = by_band.get(e, []), by_band.get(f, [])
        start = min((p.box[0] for p in after), default=f)
        if before and start > (end := max(p.box[2] for p in before)):
            out.append((end, start))
    return out


def _candidates(
    part: Extent, body: Sequence[Sequence[Piece]], rules: Sequence[Rule], join: float
) -> list[Extent]:
    """A part's candidate gutters, left to right, overlapping ones as one: body gaps
    `TABLE_GUTTER_MIN_CHARS` character widths or wider, gaps between printed figure columns
    (`_figure_gaps`) of any width, and breaks recurring in row rules (`_breaks`); each crossed by
    at most `TABLE_GUTTER_SHARE` of the voting body lines (`_voters`), none against the part's
    edges, and none the part's bound phrases veto (`_vetoed`)."""
    a, b = part
    wide = gutter_floor(body)
    body = _voters(body, join, rules)
    allowed = int(TABLE_GUTTER_SHARE * len(body))
    found = [g for g in _gaps(body, a, b) if g[1] - g[0] >= wide]
    found += [
        g for g in [*_figure_gaps(part, body), *_breaks(rules)] if _crossings(body, *g) <= allowed
    ]
    merged: list[Extent] = []
    for g0, g1 in sorted(g for g in found if a < g[0] and g[1] < b):  # margins are no gutters
        if merged and g0 <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], g1))
        else:
            merged.append((g0, g1))
    inside = [[p for p in line if a <= p.box[0] and p.box[2] <= b] for line in body]
    bound = [spans(line, wide, walls(line, rules)) for line in inside]
    return [g for g in merged if not _vetoed(g, inside, bound)]


def _voters(
    body: Sequence[Sequence[Piece]], join: float, rules: Sequence[Rule] = ()
) -> list[Sequence[Piece]]:
    """The body lines that can block a column line: all but its section rows (`section_row`), which
    lines pass through; under a header already found, a section row may print anywhere."""
    return [
        line for line in body if not section_row(line, None, floor=join, walls=walls(line, rules))
    ]


def _vetoed(
    gap: Extent, inside: Sequence[Sequence[Piece]], bound: Sequence[Sequence[Extent]]
) -> bool:
    """Whether bound phrases veto a gap: of the lines printing on both sides of it, at least
    `TABLE_SPAN_VETO_SHARE` print a phrase across it."""
    g0, g1 = gap
    votes = binding = 0
    for line, phrases in zip(inside, bound, strict=True):
        if any(p.box[2] <= g0 for p in line) and any(p.box[0] >= g1 for p in line):
            votes += 1
            binding += any(s0 < g1 and s1 > g0 for s0, s1 in phrases)
    return binding > 0 and binding >= TABLE_SPAN_VETO_SHARE * votes


def _breaks(rules: Sequence[Rule]) -> list[Extent]:
    """The x-ranges between pieces of one row rule recurring on `TABLE_COLUMN_BREAK_MIN` rules or
    more, as the range all of them share."""
    rows: dict[float, list[Rule]] = {}
    for r in rules:
        if r.horizontal:
            rows.setdefault(round(r.at, 1), []).append(r)
    found: list[list[float]] = []  # start, end, recurrences
    for pieces in rows.values():
        pieces.sort(key=lambda r: r.start)
        for a, b in zip(pieces, pieces[1:], strict=False):
            if b.start <= a.end:
                continue
            same = next((f for f in found if a.end < f[1] and b.start > f[0]), None)
            if same is None:
                found.append([a.end, b.start, 1])
            else:
                same[0], same[1], same[2] = max(same[0], a.end), min(same[1], b.start), same[2] + 1
    return [(a, b) for a, b, n in found if n >= TABLE_COLUMN_BREAK_MIN]


def label_end(columns: Sequence[Extent], serials: bool) -> float:
    """Where the labels end: at the right of the first column, or of the second where the first
    holds serial numbers alone (`serials`)."""
    return columns[1 if serials else 0][1]


def _label_end(gutters: Iterable[float], label_right: float) -> float:
    """Where the label column of a table the page draws no column lines in ends: at the last
    gutter left of `label_right`, else at `label_right`."""
    return max((x for x in gutters if x <= label_right + 1), default=label_right)


def segments(rules: Iterable[Rule], lines: Sequence[Sequence[Piece]]) -> list[Rule]:
    """The vertical rules (ink, or a shaded area's edge) as segments, left to right: pieces along
    one x (within `TABLE_RULE_JOIN`) joined across a break shorter than the row pitch (`pitch`)
    that no printed piece crosses there."""
    pieces = [p for line in lines for p in line]
    step = pitch(lines)
    along: list[list[Rule]] = []
    for r in sorted((r for r in rules if not r.horizontal), key=lambda r: r.at):
        if along and r.at - along[-1][-1].at <= TABLE_RULE_JOIN:
            along[-1].append(r)
        else:
            along.append([r])
    out: list[Rule] = []
    for group in along:
        x = group[0].at
        run: list[Rule] = []
        for r in sorted(group, key=lambda r: r.start):
            gap = r.start - run[-1].end if run else 0.0
            if run and (
                gap <= TABLE_RULE_JOIN
                or (gap < step and not _printed_across(x, run[-1].end, r.start, pieces))
            ):
                run[-1] = Rule(False, x, run[-1].start, max(run[-1].end, r.end))
            else:
                run.append(Rule(False, x, r.start, r.end))
        out.extend(run)
    return sorted(out, key=lambda r: (r.at, r.start))


def pitch(lines: Sequence[Sequence[Piece]]) -> float:
    """The row pitch: the median distance from one printed line's top to the next's; 0 for fewer
    than two lines."""
    tops = sorted(min(p.box[1] for p in line) for line in lines if line)
    steps = [b - a for a, b in zip(tops, tops[1:], strict=False)]
    return statistics.median(steps) if steps else 0.0


def _printed_across(x: float, top: float, bottom: float, pieces: Iterable[Piece]) -> bool:
    """Whether a piece printed across x reaches between `top` and `bottom`."""
    return any(
        p.box[0] < x - 0.5 and p.box[2] > x + 0.5 and p.box[1] < bottom and p.box[3] > top
        for p in pieces
    )


def cuts_text(segment: Rule, lines: Iterable[Sequence[Piece]]) -> bool:
    """Whether a segment cuts through a piece printed within its own height."""
    x = segment.at
    return any(
        segment.start <= (p.box[1] + p.box[3]) / 2 <= segment.end
        and p.box[0] < x - 0.5
        and p.box[2] > x + 0.5
        for line in lines
        for p in line
    )


def drawn_cuts(
    rules: Sequence[Rule], lines: Sequence[Sequence[Piece]], body: Sequence[Sequence[Piece]]
) -> list[float]:
    """Where drawn segments part the body's columns: each strictly inside the table's printed
    text, cutting no body line that votes (`_voters`) within its own height, or, drawn in the
    header alone, none below it down to the body's foot; one x per gap, lines bounding one gap
    (`_one_gap`) cut at its middle."""
    left = min(p.box[0] for line in lines for p in line) + TABLE_RULE_JOIN
    right = max(p.box[2] for line in lines for p in line) - TABLE_RULE_JOIN
    top = min(p.box[1] for line in body for p in line)
    bottom = max(p.box[3] for line in body for p in line)
    voters = _voters(body, gutter_floor(lines), rules)
    drawn = segments(rules, lines)
    kept = sorted(
        (
            s
            for s in drawn
            if left < s.at < right
            and _parts(s.at, lines)
            and not cuts_text(_reach(s, top, bottom), voters)
        ),
        key=lambda s: s.at,
    )
    groups: list[list[Rule]] = []
    for s in kept:
        if groups and s.at - groups[-1][0].at <= TABLE_RULE_JOIN:
            groups[-1].append(s)
        else:
            groups.append([s])
    gaps: list[list[Rule]] = []  # each the lines bounding one gap, left to right
    for g in groups:
        if gaps and _one_gap(_along(gaps[-1], drawn), _along(g, drawn), lines, top, bottom):
            gaps[-1].extend(g)
        else:
            gaps.append(list(g))
    return [(gap[0].at + gap[-1].at) / 2 for gap in gaps]


def _parts(x: float, lines: Sequence[Sequence[Piece]]) -> bool:
    """Whether some piece prints wholly on each side of a drawn line: else it is the border."""
    pieces = [p.box for line in lines for p in line]
    return any(b[2] <= x for b in pieces) and any(b[0] >= x for b in pieces)


def _along(group: Sequence[Rule], drawn: Sequence[Rule]) -> list[Rule]:
    """Every segment drawn along the lines of a group, the parts above the body too."""
    return [s for s in drawn if any(abs(s.at - r.at) <= TABLE_RULE_JOIN for r in group)]


def _one_gap(
    left: Sequence[Rule],
    right: Sequence[Rule],
    lines: Sequence[Sequence[Piece]],
    top: float,
    bottom: float,
) -> bool:
    """Whether two drawn lines bound one gap: drawn side by side somewhere, and no piece printed
    between them in the sliver both reach (`_sliver`); a piece printed across both is not."""
    a, b = max(r.at for r in left), min(r.at for r in right)
    beside = any(min(r.end, s.end) > max(r.start, s.start) for r in left for s in right)
    (t0, t1), (u0, u1) = _sliver(a, left, lines, top, bottom), _sliver(b, right, lines, top, bottom)
    high, low = max(t0, u0), min(t1, u1)
    return beside and not any(
        p.box[0] < b
        and p.box[2] > a
        and not (p.box[0] <= a and p.box[2] >= b)
        and p.box[1] < low
        and p.box[3] > high
        for line in lines
        for p in line
    )


def _sliver(
    x: float, drawn: Sequence[Rule], lines: Sequence[Sequence[Piece]], top: float, bottom: float
) -> Extent:
    """How far a drawn line at x reaches, top to bottom: up from where it is drawn to the first
    line above printing across x, else the table's top; down as formalised (`_reach`)."""
    start = min(s.start for s in drawn)
    end = max(_reach(s, top, bottom).end for s in drawn)
    crossing = [
        max(p.box[3] for p in line)
        for line in lines
        if line
        and max(p.box[3] for p in line) <= start + 0.5
        and any(p.box[0] < x - 0.5 and p.box[2] > x + 0.5 for p in line)
    ]
    first = min(p.box[1] for line in lines for p in line)
    return max(crossing, default=first), end


def _reach(segment: Rule, top: float, bottom: float) -> Rule:
    """The height a drawn segment is formalised over: its own, or drawn in the header alone (ending
    above the body's `top`), carried down to the body's `bottom`."""
    if segment.end > top + TABLE_RULE_JOIN:
        return segment
    return Rule(False, segment.at, segment.start, bottom)


def _formalised(
    part: Extent,
    body: Sequence[Sequence[Piece]],
    head: Sequence[Sequence[Piece]],
    rules: Sequence[Rule],
    join: float,
    labels: bool = False,
) -> list[float]:
    """A part's candidate gutters (`_candidates`) made column lines, left to right: at each one's
    middle in a table with no header, else where the header lets a line through (`_cut`), or, in
    the part holding the `labels`, where they end under no heading (`_unheaded`)."""
    least = TABLE_HEADER_RANGE_MIN_CHARS * char_width(body)
    out: list[float] = []
    for gap in _candidates(part, body, rules, join):
        x = (gap[0] + gap[1]) / 2 if not head else _cut(gap, part, head, rules, least)
        if x is None and labels:
            x = _unheaded(gap, part, body, head, least)
        if x is not None:
            out.append(x)
    return out


def _cut(
    gap: Extent,
    part: Extent,
    head: Sequence[Sequence[Piece]],
    rules: Sequence[Rule],
    least: float,
) -> float | None:
    """Where in a gutter the header lets a line through: the gap parted at header pieces' edges,
    neighbouring stretches a line climbs from (`_climbs`) joined into ranges, those narrower than
    `least` dropped unless the whole gap; the middle of the widest, nearest the gap's middle on a
    tie. None when no range is left."""
    ranges: list[list[float]] = []
    joined = False
    for x0, x1 in _stretches(gap, [p for line in head for p in line]):
        climbs = _climbs((x0 + x1) / 2, part, head, rules)
        if climbs and joined:
            ranges[-1][1] = x1
        elif climbs:
            ranges.append([x0, x1])
        joined = climbs
    return _widest([(r0, r1) for r0, r1 in ranges], gap, least)


def _unheaded(
    gap: Extent,
    part: Extent,
    body: Sequence[Sequence[Piece]],
    head: Sequence[Sequence[Piece]],
    least: float,
) -> float | None:
    """Where in a gutter labels printed under no heading end: the middle of its widest stretch no
    header piece crosses. None unless words, not only numbering, print left of the gutter with no
    header piece over them, and one prints over the column right of it (a unit line no heading)."""
    a, b = gap
    heads = [p for line in head if not unit_line(line) for p in line]
    worded = any(
        p.box[2] <= a and any(c.isalpha() for c in p.text) and not NUMBERING.match(p.text)
        for line in body
        for p in line
    )
    over = any(b < p.box[2] <= part[1] + 0.5 for p in heads)
    if not worded or not over or any(p.box[2] <= a for p in heads):
        return None
    free = [
        (x0, x1)
        for x0, x1 in _stretches(gap, heads)
        if not any(p.box[0] < (x0 + x1) / 2 < p.box[2] for p in heads)
    ]
    return _widest(free, gap, least)


def _stretches(gap: Extent, pieces: Iterable[Piece]) -> list[Extent]:
    """A gutter parted at the edges of the pieces printing in it, left to right."""
    a, b = gap
    edges = sorted({a, b, *(x for p in pieces for x in p.box[::2] if a < x < b)})
    return list(zip(edges, edges[1:], strict=False))


def _widest(ranges: Iterable[Extent], gap: Extent, least: float) -> float | None:
    """The middle of the widest range in a gutter, nearest the gutter's middle on a tie; none
    narrower than `least` counts unless the whole gutter."""
    kept = [r for r in ranges if r[1] - r[0] >= least or r == gap]
    if not kept:
        return None
    middle = (gap[0] + gap[1]) / 2
    r0, r1 = min(kept, key=lambda r: (r[0] - r[1], abs((r[0] + r[1]) / 2 - middle)))
    return (r0 + r1) / 2


def _climbs(x: float, part: Extent, head: Sequence[Sequence[Piece]], rules: Sequence[Rule]) -> bool:
    """Whether a line at x is accepted by the header: climbing it from the body, band by band
    (parted by horizontal rules crossing x), up to text it would cross, some band prints text
    wholly on each side of x in the part (a unit line no text)."""
    a, b = part
    k = len(head)
    while k > 0 and not any(p.box[0] < x < p.box[2] for p in head[k - 1]):
        k -= 1
    across = sorted(r.at for r in rules if r.horizontal and r.start < x < r.end)
    bands: dict[int, list[Piece]] = {}
    for line in head[k:]:
        if line and not unit_line(line):
            bands.setdefault(sum(y < _middle(line) for y in across), []).extend(line)
    return any(
        any(a - 0.5 <= p.box[0] and p.box[2] <= x for p in band)
        and any(x <= p.box[0] and p.box[2] <= b + 0.5 for p in band)
        for band in bands.values()
    )


def _middle(line: Sequence[Piece]) -> float:
    return (min(p.box[1] for p in line) + max(p.box[3] for p in line)) / 2


def detect(
    lines: Sequence[Sequence[Piece]],
    header: int,
    box: Box,
    label_right: float,
    skip: Iterable[int] = (),
    flat: bool = False,
    rules: Sequence[Rule] = (),
    serials: bool | None = None,
) -> list[Extent]:
    """The table's columns (`detect_departing`), without the lines left out by decision."""
    return detect_departing(lines, header, box, label_right, skip, flat, rules, serials)[0]


def detect_departing(
    lines: Sequence[Sequence[Piece]],
    header: int,
    box: Box,
    label_right: float,
    skip: Iterable[int] = (),
    flat: bool = False,
    rules: Sequence[Rule] = (),
    serials: bool | None = None,
) -> tuple[list[Extent], tuple[Departure, ...], bool]:
    """The table's columns, left to right, the label column first; the departures; and the
    whether its first column holds serial numbers, its labels in the
    next. The lines the page draws (`drawn_cuts`) part the table; in each part,
    candidate gutters the header accepts are made lines
    (`_formalised`). The label column ends at the first cut where the page draws column lines, else
    at `_label_end`, or for a `flat` table of text at the first cut. A serial-number column
    (`_serial_gap`) is its own column under a heading of its own (`_headed`), else the labels'; with
    `serials`, as it says instead.
    Body lines are those from `header` on, less `skip` (header lines printed mid-table)."""
    skipped = set(skip)
    body = [line for i, line in enumerate(lines) if i >= header and i not in skipped]
    left = min([box[0], *(p.box[0] for line in lines for p in line)])
    right = max([box[2], *(p.box[2] for line in lines for p in line)])
    if not body:
        return (
            ([(left, right)] if flat else [(left, label_right), (label_right, right)]),
            (),
            False,
        )
    head = lines[:header]
    drawn = drawn_cuts(rules, lines, body)
    join = gutter_floor(lines)
    edges = [left, *drawn, right]
    made = [
        x
        for a, b in zip(edges, edges[1:], strict=False)
        for x in _formalised((a, b), body, head, rules, join, labels=a == left)
    ]
    cuts = sorted({*drawn, *made})
    gap = _serial_gap((left, edges[1]), body, rules, join, drawn)
    serial: float | None = None
    departed: tuple[Departure, ...] = ()
    if gap is not None:
        g0, g1 = gap
        drawn = [x for x in drawn if not g0 <= x <= g1]
        made = [x for x in made if not g0 <= x <= g1]
        cuts = [x for x in cuts if not g0 <= x <= g1]
        x = _cut(gap, (left, edges[1]), head, rules, 0.0)
        x = (g0 + g1) / 2 if x is None else x
        apart = _headed(x, left, head) if serials is None else serials
        serial = x if apart else None
        departed = () if serial is not None else (Departure("serial-unheaded", x),)
    if flat:
        end = cuts[0] if cuts else right
    elif drawn:
        end = left  # every cut kept: the first part is the label column
    else:
        end = _label_end(made, label_right)
    if gap is not None and end <= gap[1]:
        end = min((x for x in cuts if x > gap[1]), default=right)  # the labels run past the serials
    starts = [left] if serial is None else [left, serial]
    bounds = [*starts, end, *(x for x in cuts if x > end), right]
    spans = [(a, b) for a, b in zip(bounds, bounds[1:], strict=False) if b > a]
    return spans, departed, serial is not None


def _serial_gap(
    part: Extent,
    body: Sequence[Sequence[Piece]],
    rules: Sequence[Rule],
    join: float,
    drawn: Sequence[float] = (),
) -> Extent | None:
    """The gutter right of a serial-number column: the first part's first candidate gutter, else
    the first drawn line, left of which body lines print only numbering marks, on
    `TABLE_SERIAL_MIN_LINES` lines or more, and some line words right of it. None when the table
    prints no such column."""
    found = _candidates(part, body, rules, join) or [(x, x) for x in drawn[:1]]
    if not found:
        return None
    g0, g1 = found[0]
    lefts = [[p for p in line if p.box[2] <= g0] for line in body]
    marked = [line for line, ps in zip(body, lefts, strict=True) if ps]
    if len(marked) < TABLE_SERIAL_MIN_LINES or not all(
        len(ps) == 1 and NUMBERING.match(ps[0].text) for ps in lefts if ps
    ):
        return None
    firsts = [min((p for p in line if p.box[0] >= g1), key=_x0, default=None) for line in marked]
    worded = any(p is not None and any(c.isalpha() for c in p.text) for p in firsts)
    return (g0, g1) if worded else None


def _headed(x: float, left: float, head: Sequence[Sequence[Piece]]) -> bool:
    """Whether the header prints a heading of its own over a serial column cut at x: a piece
    wholly left of x, not itself a numbering mark, a unit line not counted."""
    return any(
        not unit_line(line)
        and any(
            left - 0.5 <= p.box[0] and p.box[2] <= x and not NUMBERING.match(p.text) for p in line
        )
        for line in head
    )


def _x0(piece: Piece) -> float:
    return piece.box[0]


def _column(piece: Piece, columns: Sequence[Extent]) -> int:
    """A value's column holds its right edge; any other piece's overlaps it most, or lies nearest
    (a date or a year in a header is set over its column, not aligned to it)."""
    if value(piece):
        x = piece.box[2]
        for j, (a, b) in enumerate(columns):
            if a < x <= b:
                return j
    overlap = [min(piece.box[2], b) - max(piece.box[0], a) for a, b in columns]
    return max(range(len(columns)), key=lambda j: overlap[j])


def place(lines: Sequence[Sequence[Piece]], columns: Sequence[Extent]) -> list[list[int]]:
    """For each line, the column of each of its pieces; column 0 when no column is found."""
    if not columns:
        return [[0] * len(line) for line in lines]
    return [[_column(p, columns) for p in line] for line in lines]


def docling_departed(cells: Sequence[Cell], departures: Iterable[Departure] = ()) -> int:
    """How many of Docling's column lines our `departures` leave out: each departure's x lying
    between two neighbouring Docling columns."""
    found = docling_columns(cells)
    theirs = [found[j] for j in sorted(found)]
    gaps = [(a[1], b[0]) for a, b in zip(theirs, theirs[1:], strict=False)]
    return sum(any(g0 <= d.at <= g1 for g0, g1 in gaps) for d in departures)


def docling_disagrees(
    columns: Sequence[Extent], cells: Sequence[Cell], departures: Iterable[Departure] = ()
) -> bool:
    """Whether Docling found another number of columns than `columns` (none found is no claim),
    its lines our `departures` leave out not counted (`docling_departed`)."""
    theirs = docling_columns(cells)
    return bool(theirs) and len(theirs) - docling_departed(cells, departures) != len(columns)


def label_edge(lines: Sequence[Sequence[Piece]], box: Box) -> float:
    """For a table printing no value: the label column's right edge at the first gutter at least
    `TABLE_LABEL_GUTTER_MIN` line heights wide, else the box's right edge."""
    right = max([box[2], *(p.box[2] for line in lines for p in line)])
    wide = TABLE_LABEL_GUTTER_MIN * _height(lines)
    left = min([box[0], *(p.box[0] for line in lines for p in line)])
    found = [
        g for g in _gaps(lines, left, right) if g[1] - g[0] >= wide and left < g[0] < g[1] < right
    ]
    return (found[0][0] + found[0][1]) / 2 if found else right
