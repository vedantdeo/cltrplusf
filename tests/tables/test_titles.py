"""A table's title (`tables.states.title_above`, `title_in`): an attribute only, never taken from
the table's lines or header."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.tables.lines import read_words
from cltrplusf.tables.model import Box, Piece
from cltrplusf.tables.read import TableArgs, read_chain, read_table
from cltrplusf.tables.states import Context, split_unit, title_above, title_in
from cltrplusf.testing import piece, printed_pdf

Spec = list[tuple[str, float]]


def _line(spec: Spec, top: float = 0.0) -> list[Piece]:
    return [piece(t, x, x + 6.0 * len(t), top=top) for t, x in spec]


@pytest.mark.parametrize(
    ("above", "expected"),
    [
        pytest.param([[("Balance Sheet", 10.0)]], "Balance Sheet", id="a line right above"),
        pytest.param(
            [[("Balance Sheet", 10.0)], [("(Rs. in crore)", 200.0)]],
            "Balance Sheet",
            id="past the unit line under it",
        ),
        pytest.param(
            [[("Notes to the accounts", 10.0)], [("Investments", 10.0)], [("Quoted", 10.0)]],
            "Investments Quoted",
            id="two lines at most",
        ),
        pytest.param(
            [[("Balance Sheet", 10.0)], [("The figures are audited.", 10.0)]],
            "",
            id="a sentence is prose, not a title",
        ),
        pytest.param([[("*includes cash", 10.0)]], "", id="a footnote"),
        pytest.param([], "", id="nothing above"),
    ],
)
def test_title_above(above: list[Spec], expected: str) -> None:
    lines = [_line(spec, 10.0 * i) for i, spec in enumerate(above)]
    assert title_above(lines) == expected


@pytest.mark.parametrize(
    ("texts", "rest", "unit"),
    [
        (["Total Advances", "(Rs. in crore)"], ["Total Advances"], "(Rs. in crore)"),
        (["Total Advances"], ["Total Advances"], ""),
        (["(Rs. in crore)"], [], "(Rs. in crore)"),
    ],
)
def test_split_unit(texts: list[str], rest: list[str], unit: str) -> None:
    found, said = split_unit(_line([(t, 10.0 + 120 * i) for i, t in enumerate(texts)]))
    assert ([p.text for p in found], said) == (rest, unit)


@pytest.mark.parametrize(
    ("first", "expected"),
    [
        pytest.param(
            [("Total Advances", 10.0)], ("Total Advances", ""), id="one phrase, label column"
        ),
        pytest.param(
            [("Total Advances", 10.0), ("(Rs. in crore)", 150.0)],
            ("Total Advances", "(Rs. in crore)"),
            id="its unit beside it",
        ),
        pytest.param([("Particulars", 10.0)], None, id="a heading word"),
        pytest.param([("As at 2025", 200.0)], None, id="over the value columns"),
        pytest.param(
            [("Investments held at cost across the years", 10.0)],
            None,
            id="from the label column on over the value columns",
        ),
        pytest.param([("Revenue", 10.0), ("Others", 120.0)], None, id="two phrases"),
    ],
)
def test_title_in(first: Spec, expected: tuple[str, str] | None) -> None:
    own = [_line(first), _line([("Cash", 10.0), ("3,000", 200.0)], 12.0)]
    assert title_in(own, 100.0, 1) == expected
    assert title_in(own, 100.0, 0) is None  # no header: no title in it


PRINTED = [
    (55.0, 700.0, "Investments"),
    (55.0, 690.0, "Particulars"),
    (200.0, 690.0, "2025"),
    (55.0, 680.0, "Cash"),
    (200.0, 680.0, "3,000"),
]
INSIDE: Box = (45.0, 84.0, 300.0, 116.0)  # holds "Investments" too, as its header's first line
BELOW: Box = (45.0, 95.0, 300.0, 116.0)  # "Investments" printed above it


@pytest.mark.parametrize(
    ("box", "context"),
    [
        pytest.param(INSIDE, None, id="the header's first line, copied"),
        pytest.param(BELOW, Context(1, 80.0, (), (), ""), id="the line above the box"),
    ],
)
def test_a_title_is_an_attribute_and_leaves_the_tables_lines_and_header(
    tmp_path: Path, box: Box, context: Context | None
) -> None:

    path = printed_pdf(tmp_path / "t.pdf", PRINTED)
    words = read_words(path, [1])[1]
    titled = read_table(1, box, [], words, context=context)
    [plain] = read_chain([TableArgs(1, box, [], words)])
    assert titled is not None and plain is not None
    assert titled.title == "Investments", titled.title
    assert titled.lines == plain.lines and titled.header_lines == plain.header_lines
    if box == INSIDE:  # the header's first line stays in the table
        assert [p.text for p in titled.lines[0]] == ["Investments"], titled.lines
