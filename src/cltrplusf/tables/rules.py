"""The rules and shaded areas a page draws (`pages`), clipped to a table's box."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from cltrplusf.config import TABLE_RULE_JOIN
from cltrplusf.tables.header import gutter_floor
from cltrplusf.tables.model import Box, Piece, Rule


def within(rules: Iterable[Rule], box: Box, margin: float = 2.0) -> tuple[Rule, ...]:
    """The rules crossing a table's box, clipped to it: a horizontal rule whose height lies in the
    box, a vertical one whose x does."""
    left, top, right, bottom = box
    out: list[Rule] = []
    for r in rules:
        lo, hi = (left, right) if r.horizontal else (top, bottom)
        span = (top, bottom) if r.horizontal else (left, right)
        if span[0] - margin <= r.at <= span[1] + margin and r.end > lo and r.start < hi:
            out.append(Rule(r.horizontal, r.at, max(r.start, lo), min(r.end, hi)))
    return tuple(out)


def fills_within(fills: Iterable[Box], box: Box) -> tuple[Box, ...]:
    """The shaded areas overlapping a table's box, clipped to it."""
    left, top, right, bottom = box
    return tuple(
        (max(f[0], left), max(f[1], top), min(f[2], right), min(f[3], bottom))
        for f in fills
        if f[2] > left and f[0] < right and f[3] > top and f[1] < bottom
    )


def straightened(rules: Sequence[Rule], lines: Sequence[Sequence[Piece]]) -> tuple[Rule, ...]:
    """A table's drawn lines, the pieces of one vertical line a leaning scan draws at several x put
    at one: pieces closer than a column (`gutter_floor`), never side by side, with nothing of the
    table's printed `lines` between them; at the x crossing the least print."""
    pieces = [p for line in lines for p in line]
    floor = gutter_floor(lines)
    drawn: list[list[Rule]] = []  # the pieces of each line, left to right
    for r in sorted((r for r in rules if not r.horizontal), key=lambda r: r.at):
        near = bool(drawn) and r.at - drawn[-1][-1].at <= TABLE_RULE_JOIN
        if near:
            drawn[-1].append(r)
        else:
            drawn.append([r])
    leaning: list[list[Rule]] = []
    for line in drawn:
        if leaning and _one_line(leaning[-1], line, floor, pieces):
            leaning[-1].extend(line)
        else:
            leaning.append(list(line))
    out = [r for r in rules if r.horizontal]
    for line in leaning:
        if line[-1].at - line[0].at <= TABLE_RULE_JOIN:
            out.extend(line)
            continue
        x = _least_print(line[0].at, line[-1].at, pieces)
        out.extend(Rule(False, x, r.start, r.end) for r in line)
    return tuple(sorted(out, key=lambda r: (not r.horizontal, r.at, r.start)))


def _one_line(
    left: Sequence[Rule], right: Sequence[Rule], floor: float, pieces: Iterable[Piece]
) -> bool:
    """Whether two drawn lines, `left` first, are pieces of one that leans."""
    if right[0].at - left[-1].at >= floor:
        return False
    if any(
        min(a.end, b.end) - max(a.start, b.start) > TABLE_RULE_JOIN for a in left for b in right
    ):
        return False
    start, end = left[0].at - 0.5, right[-1].at + 0.5
    return not any(start <= p.box[0] and p.box[2] <= end for p in pieces)


def _least_print(start: float, end: float, pieces: Iterable[Piece]) -> float:
    """The x from `start` to `end` crossing the fewest pieces, nearest the middle on a tie."""
    near = [p.box for p in pieces if p.box[0] < end and p.box[2] > start]
    middle = (start + end) / 2
    edges = [x for b in near for x in (b[0], b[2]) if start < x < end]
    return min(
        [start, middle, end, *edges],
        key=lambda x: (sum(b[0] < x < b[2] for b in near), abs(x - middle)),
    )
