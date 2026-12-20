"""`tables.rows` with drawn rules: no wrap across a rule, and in a table ruled row by row each ruled
group's label lines joined into its value row."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.tables.lines import read_words
from cltrplusf.tables.model import Piece, Rule
from cltrplusf.tables.rows import Gap, rows_of, ruled_gaps
from cltrplusf.testing import piece, printed_pdf

EDGE = 60.0  # where the label column ends in these tables

Spec = tuple[str, float, bool, float | None]  # label ("|" between pieces), its left, bold, value


def _body(spec: list[Spec]) -> tuple[list[list[Piece]], list[list[int]]]:
    """Lines 10 points apart: a label's pieces from its indent, a value in column 1."""
    body: list[list[Piece]] = []
    columns: list[list[int]] = []
    for i, (label, x, bold, value) in enumerate(spec):
        line: list[Piece] = []
        cols: list[int] = []
        for j, text in enumerate(label.split("|") if label else []):
            line.append(piece(text, x + 12 * j, x + 12 * j + 10, top=10.0 * i, bold=bold))
            cols.append(0)
        if value is not None:
            line.append(piece(f"{value:g}", 150, 165, top=10.0 * i, bold=bold))
            cols.append(1)
        body.append(line)
        columns.append(cols)
    return body, columns


def _ruled(n: int, after: set[int], cells: frozenset[int] = frozenset()) -> list[Gap]:
    return ["row" if i in after else "cells" if i in cells else "none" for i in range(n - 1)]


_SPLIT_WRAP: list[Spec] = [
    ("Expected return", 0, False, 10),
    ("Assumed Gains", 0, False, None),
    ("Interest Cost", 0, False, 20),
    ("Benefits Paid", 0, False, 30),
    ("Net", 0, False, 40),
]
_FOLLOWED = [("Bonds", 0.0, False, 20.0), ("Cash", 0.0, False, 30.0)]  # two more one-row groups


@pytest.mark.parametrize(
    ("spec", "after", "labels"),
    [
        pytest.param(
            _SPLIT_WRAP,
            {1, 2, 3},
            ["Expected return Assumed Gains", "Interest Cost", "Benefits Paid", "Net"],
            id="a label line below joins its value row in a row-ruled table",
        ),
        pytest.param(
            _SPLIT_WRAP,
            set[int](),
            ["Expected return", "Assumed Gains Interest Cost", "Benefits Paid", "Net"],
            id="without rules the same line runs into the row below",
        ),
        pytest.param(
            [("Assumed Gains", 0, False, None), ("Interest Cost", 0, False, 20)],
            {0},
            ["Assumed Gains", "Interest Cost"],
            id="a rule stops a wrap",
        ),
        pytest.param(
            [("Expected return", 0, False, 10), ("Assumed Gains", 0, False, None)]
            + [("Interest Cost", 0, False, 20)],
            {1},
            ["Expected return", "Assumed Gains", "Interest Cost"],
            id="too few ruled groups to read row by row",
        ),
        pytest.param(
            [("Expected return", 0, False, 10), ("Assumed Gains", 0, False, None)]
            + [(t, 0, True, v) for t, v in (("P", 1), ("Q", 2), ("R", 3), ("S", 4))]
            + [(t, 0, True, v) for t, v in (("T", 5), ("U", 6))],
            {1, 3, 5},
            ["Expected return", "Assumed Gains", "P", "Q", "R", "S", "T", "U"],
            id="most ruled groups printing several value lines: not row-ruled",
        ),
        pytest.param(
            [("Gains Head", 0, False, None), ("Alpha", 10, False, 10), ("Zeta", 10, False, 20)]
            + [*_FOLLOWED, ("Debt", 0, False, 40), ("Equity", 0, False, 50)],
            {2, 3, 4, 5},
            ["Gains Head", "Alpha", "Zeta", "Bonds", "Cash", "Debt", "Equity"],
            id="a ruled group printing two value lines is read as usual",
        ),
        pytest.param(
            [("Unquoted", 0, True, None), ("Axis Fund", 0, False, 10), *_FOLLOWED],
            {1, 2},
            ["Unquoted", "Axis Fund", "Bonds", "Cash"],
            id="a bold heading in a ruled group stays apart",
        ),
        pytest.param(
            [("a.Effect demographic", 0, False, None), ("assumptions", 10, False, 1.65)]
            + _FOLLOWED,
            {1, 2},
            ["a.Effect demographic assumptions", "Bonds", "Cash"],
            id="a label hanging left above its row joins",
        ),
        pytest.param(
            [("Detail", 20, False, None), ("Fund", 0, False, 10), *_FOLLOWED],
            {1, 2},
            ["Detail", "Fund", "Bonds", "Cash"],
            id="a line above at a deeper indent stays apart",
        ),
        pytest.param(
            [("Fund", 20, False, 10), ("Total", 0, False, None), *_FOLLOWED],
            {1, 2},
            ["Fund", "Total", "Bonds", "Cash"],
            id="a line below at a shallower indent stays apart",
        ),
        pytest.param(
            [("Fund", 0, False, 10), ("(b)|Other", 0, False, None), *_FOLLOWED],
            {1, 2},
            ["Fund", "(b) Other", "Bonds", "Cash"],
            id="a numbered line below opens a row of its own",
        ),
        pytest.param(
            [
                ("Net Liability", 0, False, None),
                ("", 0, False, 50),
                ("Other Assets", 0, False, None),
            ]
            + _FOLLOWED,
            {2, 3},
            ["Net Liability Other Assets", "Bonds", "Cash"],
            id="a value line printing no label joins the label lines around it",
        ),
    ],
)
def test_rows_of_with_rules(spec: list[Spec], after: set[int], labels: list[str]) -> None:
    body, columns = _body(spec)
    rows = rows_of(body, columns, EDGE, ruled=_ruled(len(body), after))
    assert [r.label for r in rows] == labels, [(r.label, r.lines) for r in rows]
    assert sorted(n for r in rows for n in r.lines) == list(range(len(body)))


def test_a_rule_under_some_cells_keeps_a_heading_below_out_of_the_row() -> None:
    spec: list[Spec] = [
        ("Inventories", 0, False, 29),
        ("Financial assets", 0, False, None),
        ("Investments", 0, False, 30),
        *_FOLLOWED,
    ]
    body, columns = _body(spec)
    labels = ["Inventories", "Financial assets", "Investments", "Bonds", "Cash"]
    parted = rows_of(body, columns, EDGE, ruled=_ruled(len(body), {1, 2, 3}, cells=frozenset({0})))
    assert [r.label for r in parted] == labels, [(r.label, r.lines) for r in parted]
    joined = rows_of(body, columns, EDGE, ruled=_ruled(len(body), {1, 2, 3}))
    assert [r.label for r in joined][0] == "Inventories Financial assets"  # no rule: it joins


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        pytest.param(Rule(True, 9, 0, 200), ["row"], id="between the lines"),
        pytest.param(Rule(True, 4, 0, 200), ["none"], id="through a line's text"),
        pytest.param(Rule(True, 19, 0, 200), ["none"], id="below the last line"),
        pytest.param(Rule(False, 9, 0, 200), ["none"], id="a vertical rule"),
        pytest.param(Rule(True, 9, 3, 200), ["row"], id="starting a little right of the text"),
        pytest.param(
            Rule(True, 9, 40, 200), ["cells"], id="starting right of the text: cells only"
        ),
        pytest.param(Rule(True, 9, -50, -5), ["cells"], id="ending before the text"),
    ],
)
def test_ruled_gaps(rule: Rule, expected: list[Gap]) -> None:
    lines = [[piece("Revenue", 0, 30, top=0)], [piece("Others", 0, 30, top=10)]]
    assert ruled_gaps(lines, [rule]) == expected


def test_a_table_read_from_a_page_splits_its_rows_at_drawn_rules(tmp_path: Path) -> None:
    from cltrplusf.tables import read_table
    from cltrplusf.tables.rules import read_rules

    printed = [
        (55.0, 700.0, "Particulars"),
        (200.0, 700.0, "2025"),
        (55.0, 685.0, "Expected return"),
        (200.0, 685.0, "10"),
        (55.0, 675.0, "Assumed Gains"),
        (55.0, 665.0, "Interest Cost"),
        (200.0, 665.0, "20"),
        (55.0, 655.0, "Benefits Paid"),
        (200.0, 655.0, "30"),
        (55.0, 645.0, "Net"),
        (200.0, 645.0, "40"),
    ]
    drawn = [f"0.5 w 50 {y} m 250 {y} l S" for y in (671.5, 661.5, 651.5)]
    path = printed_pdf(tmp_path / "t.pdf", printed, drawn=drawn)
    words = read_words(path, [1])[1]
    box = (45.0, 84.0, 260.0, 152.0)
    ruled = read_table(1, box, [], words, rules=read_rules(path, [1])[1])
    plain = read_table(1, box, [], words)
    assert ruled is not None and plain is not None
    assert [r.label for r in ruled.rows] == [
        "Expected return Assumed Gains",
        "Interest Cost",
        "Benefits Paid",
        "Net",
    ]
    assert [r.label for r in plain.rows][:2] == ["Expected return", "Assumed Gains Interest Cost"]


def test_a_rule_under_some_cells_leaves_a_wrapped_label_whole() -> None:
    spec: list[Spec] = [("Assumed Gains", 0, False, None), ("Interest Cost", 0, False, 20)]
    body, columns = _body(spec + _FOLLOWED)
    rows = rows_of(body, columns, EDGE, ruled=_ruled(len(body), {1, 2}, cells=frozenset({0})))
    labels = ["Assumed Gains Interest Cost", "Bonds", "Cash"]
    assert [r.label for r in rows] == labels, [r.lines for r in rows]
