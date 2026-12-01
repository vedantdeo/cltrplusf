"""A table's columns found from what its page draws and where its words print: drawn column lines
(vertical rules, breaks recurring in row rules) no body text crosses, then gutters no body line
crosses except inside a drawn cell of one figure column, a region holding two printed figure columns
split between them, the header's gaps splitting where the body barely crosses, and every piece
placed in a column; Docling's columns only checked against them."""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Sequence

from cltrplusf.config import (
    TABLE_COLUMN_BREAK_MIN,
    TABLE_COLUMN_RULE_SHARE,
    TABLE_GUTTER_MIN,
    TABLE_GUTTER_MIN_CHARS,
    TABLE_GUTTER_SHARE,
    TABLE_PHRASE_GAP,
    TABLE_RULE_JOIN,
    TABLE_SPAN_VETO_SHARE,
)
from cltrplusf.tables.bands import bands, docling_columns, figure
from cltrplusf.tables.header import NUMBERING, value
from cltrplusf.tables.model import Box, Cell, Extent, Piece, Rule
from cltrplusf.tables.phrases import spans
from cltrplusf.tables.states import unit_line


def _height(lines: Iterable[Sequence[Piece]]) -> float:
    heights = [p.box[3] - p.box[1] for line in lines for p in line]
    return statistics.median(heights) if heights else 1.0


def _char_width(lines: Iterable[Sequence[Piece]]) -> float:
    """The median printed character's width: each piece's width over its non-space characters."""
    widths = [
        (p.box[2] - p.box[0]) / n
        for line in lines
        for p in line
        if (n := len(p.text.replace(" ", "")))
    ]
    return statistics.median(widths) if widths else 1.0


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


def _header_gaps(line: Sequence[Piece]) -> list[Extent]:
    """The gaps between a header line's phrases: wider than `TABLE_PHRASE_GAP` line heights."""
    height = _height([line])
    ordered = sorted(line, key=lambda p: p.box[0])
    return [
        (a.box[2], b.box[0])
        for a, b in zip(ordered, ordered[1:], strict=False)
        if b.box[0] - a.box[2] > TABLE_PHRASE_GAP * height
    ]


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


def _split_bands(region: Extent, body: Sequence[Sequence[Piece]]) -> list[float]:
    """Where a region holding two printed figure columns or more splits: just left of a later
    column's leftmost figure (`_figure_gaps`)."""
    return [g[1] for g in _figure_gaps(region, body)]


def _candidates(part: Extent, body: Sequence[Sequence[Piece]]) -> list[Extent]:
    """A drawn part's candidate gutters, left to right: body gaps no body text crosses,
    `TABLE_GUTTER_MIN_CHARS` character widths or wider, and gaps between printed figure columns
    (`_figure_gaps`) no body text crosses, of any width; none against the part's edges, and none
    the part's bound phrases veto (`_vetoed`)."""
    a, b = part
    wide = TABLE_GUTTER_MIN_CHARS * _char_width(body)
    found = [g for g in _gaps(body, a, b, share=0.0) if g[1] - g[0] >= wide]
    found += [g for g in _figure_gaps(part, body) if not _crossings(body, *g)]
    inside = [[p for p in line if a <= p.box[0] and p.box[2] <= b] for line in body]
    bound = [spans(line, wide) for line in inside]
    return [
        g
        for g in sorted(found)
        if a < g[0] and g[1] < b and not _vetoed(g, inside, bound)  # margins are no gutters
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


def _crossed(body: Sequence[Sequence[Piece]], a: float, b: float) -> bool:
    """Whether a body piece prints across [a, b] (a point when a == b)."""
    return any(p.box[0] < b - 0.5 and p.box[2] > a + 0.5 for line in body for p in line)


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


def drawn_boundaries(
    rules: Sequence[Rule], body: Sequence[Sequence[Piece]], left: float, right: float
) -> list[Extent]:
    """Where the page draws a line between columns, left to right: a vertical rule running
    `TABLE_COLUMN_RULE_SHARE` of the body's height or more, or a break recurring in its row rules
    (`_breaks`), inside the table and crossed by no body text; overlapping ones as one."""
    top = min(p.box[1] for line in body for p in line)
    bottom = max(p.box[3] for line in body for p in line)
    tall = TABLE_COLUMN_RULE_SHARE * (bottom - top)
    found = [
        (r.at, r.at)
        for r in rules
        if not r.horizontal and min(r.end, bottom) - max(r.start, top) >= tall
    ]
    found += _breaks(rules)
    out: list[Extent] = []
    for a, b in sorted(found):
        if not (left + 1 < a and b < right - 1) or _crossed(body, a, b):
            continue
        if out and a <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _one_column(body: Sequence[Sequence[Piece]], a: float, b: float) -> bool:
    """Whether the body prints at most one figure column between a and b."""
    return len(bands([[p for p in line if a <= p.box[0] and p.box[2] <= b] for line in body])) <= 1


def _label_end(
    body: Sequence[Sequence[Piece]],
    drawn: Sequence[float],
    gutters: Iterable[float],
    label_right: float,
) -> float:
    """Where the label column ends: at the first drawn line left of `label_right` that most body
    lines' text starts left of; else at the last body gutter left of `label_right` (a drawn line
    left of the labels never), else at `label_right`."""
    starts = [
        next((p.box[0] for p in line if not NUMBERING.match(p.text)), line[0].box[0])
        for line in body
    ]
    for x in drawn:
        if x <= label_right + 1 and 2 * sum(s < x for s in starts) >= len(starts):
            return x
    return max((x for x in gutters if x <= label_right + 1), default=label_right)


def _spans(head: Sequence[Sequence[Piece]], k: int, piece: Piece, x: float) -> bool:
    """Whether header line k's piece spans the columns either side of x: lines below it print
    header text inside it on both sides."""
    below = [q for line in head[k + 1 :] for q in line]
    inside = [q for q in below if piece.box[0] - 0.5 <= q.box[0] and q.box[2] <= piece.box[2] + 0.5]
    return any(q.box[2] <= x for q in inside) and any(q.box[0] >= x for q in inside)


def cut_in(gap: Extent, head: Sequence[Sequence[Piece]], least: bool = False) -> float | None:
    """Where in a body gap, or on a drawn line, to cut: the point nearest its middle crossing no
    header text but a heading spanning the columns either side (`_spans`). When every point crosses
    some: with `least`, the point crossing fewest; else None."""
    a, b = gap
    edges = sorted({a, b, *(x for line in head for p in line for x in p.box[::2] if a < x < b)})
    points = [(x + y) / 2 for x, y in zip(edges, edges[1:], strict=False)] or [a]  # a drawn line

    def crossing(x: float) -> int:
        return sum(
            p.box[0] < x < p.box[2] and not _spans(head, k, p, x)
            for k, line in enumerate(head)
            for p in line
        )

    middle = (a + b) / 2
    best = min(points, key=lambda x: (crossing(x), abs(x - middle)))
    return best if least or crossing(best) == 0 else None


def _headed(
    cuts: Sequence[float], width: dict[float, float], heads: Sequence[Piece]
) -> list[float]:
    """The cuts less those at body gutters (`width`: each one's width) parting a column with no
    header text wholly inside it: such a column merges across its narrower gutter. The first cut
    (the label column's edge), the last (the table's) and drawn lines stay; no header, no check."""
    out = list(cuts)
    if not heads:
        return out

    def headed(a: float, b: float) -> bool:
        return any(a - 0.5 <= p.box[0] and p.box[2] <= b + 0.5 for p in heads)

    merged = True
    while merged:
        merged = False
        for j in range(len(out) - 1):
            if headed(out[j], out[j + 1]):
                continue
            sides = [k for k in (j, j + 1) if 0 < k < len(out) - 1 and out[k] in width]
            if sides:
                del out[min(sides, key=lambda k: width[out[k]])]
                merged = True
                break
    return out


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
    text, cutting no body text within its own height, or, drawn in the header alone, none below it
    down to the body's foot; one x per gap,
    lines bounding one gap (`_one_gap`, judged over all they draw, above the body too) cut at its
    middle."""
    left = min(p.box[0] for line in lines for p in line) + TABLE_RULE_JOIN
    right = max(p.box[2] for line in lines for p in line) - TABLE_RULE_JOIN
    top = min(p.box[1] for line in body for p in line)
    bottom = max(p.box[3] for line in body for p in line)
    drawn = segments(rules, lines)
    kept = sorted(
        (
            s
            for s in drawn
            if left < s.at < right
            and not cuts_text(
                s if s.end > top + TABLE_RULE_JOIN else Rule(False, s.at, s.start, bottom), body
            )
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
        if gaps and _one_gap(_along(gaps[-1], drawn), _along(g, drawn), lines):
            gaps[-1].extend(g)
        else:
            gaps.append(list(g))
    return [(gap[0].at + gap[-1].at) / 2 for gap in gaps]


def _along(group: Sequence[Rule], drawn: Sequence[Rule]) -> list[Rule]:
    """Every segment drawn along the lines of a group, the parts above the body too."""
    return [s for s in drawn if any(abs(s.at - r.at) <= TABLE_RULE_JOIN for r in group)]


def _one_gap(left: Sequence[Rule], right: Sequence[Rule], lines: Sequence[Sequence[Piece]]) -> bool:
    """Whether two drawn lines bound one gap: drawn side by side somewhere, and no piece printed
    between them, header or body, at a height where both are drawn."""
    a, b = max(r.at for r in left), min(r.at for r in right)

    def both(y: float) -> bool:
        return any(r.start <= y <= r.end for r in left) and any(
            r.start <= y <= r.end for r in right
        )

    beside = any(min(r.end, s.end) > max(r.start, s.start) for r in left for s in right)
    return beside and not any(
        p.box[0] < b and p.box[2] > a and both((p.box[1] + p.box[3]) / 2)
        for line in lines
        for p in line
    )


def _formalised(
    part: Extent,
    body: Sequence[Sequence[Piece]],
    head: Sequence[Sequence[Piece]],
    rules: Sequence[Rule],
) -> list[float]:
    """A drawn part's candidate gutters (`_candidates`) made column lines, left to right, each cut
    where the least header text crosses it (`cut_in`). The line climbs the header
    from the body, band by band (parted by horizontal rules crossing it), until text it would
    cross: it is made, up to the first band printing text wholly on each side of it in the part
    (a unit line no text); none, no line."""
    a, b = part
    out: list[float] = []
    for g0, g1 in _candidates(part, body):
        x = cut_in((g0, g1), head, least=True)
        if x is None:
            continue
        k = len(head)
        while k > 0 and not any(p.box[0] < x < p.box[2] for p in head[k - 1]):
            k -= 1
        across = sorted(r.at for r in rules if r.horizontal and r.start < x < r.end)
        bands: dict[int, list[Piece]] = {}
        for line in head[k:]:
            if line and not unit_line(line):
                bands.setdefault(sum(y < _middle(line) for y in across), []).extend(line)
        for n in sorted(bands, reverse=True):  # bottom up
            if any(a - 0.5 <= p.box[0] and p.box[2] <= x for p in bands[n]) and any(
                x <= p.box[0] and p.box[2] <= b + 0.5 for p in bands[n]
            ):
                out.append(x)
                break
    return out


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
) -> list[Extent]:
    """The table's columns, left to right, the label column first. Where the page draws column
    lines (`drawn_cuts`), they part the columns, with the body gutters in each part made lines
    (`_formalised`); else columns part at every line the
    page draws between them (`drawn_boundaries`) crossing no header text (`cut_in`) and at body
    gutters at least `TABLE_GUTTER_MIN`
    line heights wide (narrower ones where the header's last line also leaves a gap), less a
    gutter inside a drawn cell printing one figure column; each is split where it holds two printed
    figure columns; a gutter is cut where the least header text crosses it (`cut_in`), and not
    where it parts a column with no header text wholly inside it (`_headed`). The label
    column ends at the first drawn line its text starts left of, else at the last gutter left of
    `label_right`, or for a `flat` table of text at the first cut. Body lines are those from
    `header` on, less `skip` (header lines printed mid-table)."""
    skipped = set(skip)
    body = [line for i, line in enumerate(lines) if i >= header and i not in skipped]
    left = min([box[0], *(p.box[0] for line in lines for p in line)])
    right = max([box[2], *(p.box[2] for line in lines for p in line)])
    if not body:
        return [(left, right)] if flat else [(left, label_right), (label_right, right)]
    if cuts := drawn_cuts(rules, lines, body):  # experiment: drawn lines first, then gutters
        drawn_edges = [left, *cuts, right]
        head = lines[:header]
        edges = [left]
        for a, b in zip(drawn_edges, drawn_edges[1:], strict=False):
            edges.extend([*_formalised((a, b), body, head, rules), b])
        return [(a, b) for a, b in zip(edges, edges[1:], strict=False) if b > a]
    wide = TABLE_GUTTER_MIN * _height(body)
    hinted = _header_gaps(lines[header - 1]) if header else []
    head = lines[:header]
    drawn = [
        x
        for gap in drawn_boundaries(rules, body, left, right)
        if (x := cut_in(gap, head)) is not None
    ]
    cells = list(zip(drawn, drawn[1:], strict=False))
    width: dict[float, float] = {}
    for a, b in _gaps(body, left, right):
        if (
            left < a
            and b < right
            and (b - a >= wide or any(x < b and y > a for x, y in hinted))
            and not any(a <= d <= b for d in drawn)  # drawn already
            and not any(c < a and b < d and _one_column(body, c, d) for c, d in cells)
        ):
            x = cut_in((a, b), head, least=True)
            if x is not None:
                width[x] = b - a
    middles = sorted([*drawn, *width])
    if flat:
        end = middles[0] if middles else right
    else:
        end = _label_end(body, drawn, width, label_right)
    heads = [p for line in head for p in line]
    cuts = _headed([end, *(m for m in middles if m > end), right], width, heads)
    out: list[Extent] = [(left, end)]
    for a, b in zip(cuts, cuts[1:], strict=False):
        if b > a:
            edges = [a, *_split_bands((a, b), body), b]
            out.extend((x, y) for x, y in zip(edges, edges[1:], strict=False) if y > x)
    return out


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


def docling_disagrees(columns: Sequence[Extent], cells: Sequence[Cell]) -> bool:
    """Whether Docling found another number of columns than `columns` (none found is no claim)."""
    theirs = docling_columns(cells)
    return bool(theirs) and len(theirs) != len(columns)


def label_edge(lines: Sequence[Sequence[Piece]], box: Box) -> float:
    """For a table printing no value: the label column's right edge at the first gutter at least
    `TABLE_GUTTER_MIN` line heights wide, else the box's right edge."""
    right = max([box[2], *(p.box[2] for line in lines for p in line)])
    wide = TABLE_GUTTER_MIN * _height(lines)
    left = min([box[0], *(p.box[0] for line in lines for p in line)])
    found = [
        g for g in _gaps(lines, left, right) if g[1] - g[0] >= wide and left < g[0] < g[1] < right
    ]
    return (found[0][0] + found[0][1]) / 2 if found else right
