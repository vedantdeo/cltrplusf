"""The rules and shaded areas a page draws (`pages`), clipped to a table's box."""

from __future__ import annotations

from collections.abc import Iterable

from cltrplusf.tables.model import Box, Rule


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
