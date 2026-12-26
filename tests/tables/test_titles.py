"""A table's title (`tables.states.title_above`, `title_in`): an attribute only, never taken from
the table's lines or header."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.pages import read_words
from cltrplusf.tables.model import Box, Cell, Piece
from cltrplusf.tables.read import TableArgs, read_chain, read_table
from cltrplusf.tables.render import grid
from cltrplusf.tables.states import Context, Given, split_unit, title_above, title_in
from cltrplusf.testing import piece, printed_pdf

Spec = list[tuple[str, float]]
Printed = list[tuple[float, float, str]]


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


_BARE = PRINTED[1:]  # no title and no unit printed
_UNIT = (200.0, 700.0, "(Rs. in crore)")
_HERE = Given("Investments", "(Rs. in crore)")
_AWAY = Given("Elsewhere", "(Rs. in lakhs)")
_ROWS = [  # Docling's rows: two of headings, one of the body
    Cell("Investments", 0, 0, 1, 1, (55.0, 86.0, 90.0, 94.0), header=True),
    Cell("Particulars", 1, 0, 2, 1, (55.0, 96.0, 90.0, 104.0), header=True),
    Cell("Cash", 2, 0, 3, 1, (55.0, 106.0, 90.0, 114.0)),
]


@pytest.mark.parametrize(
    ("printed", "given", "expected"),
    [
        pytest.param(_BARE, None, ("", ""), id="nothing printed, nothing given"),
        pytest.param(_BARE, _HERE, ("Investments", "(Rs. in crore)"), id="both given"),
        pytest.param(
            [_UNIT, *PRINTED], _AWAY, ("Investments", "(Rs. in crore)"), id="the table's own win"
        ),
    ],
)
def test_a_given_title_and_unit_fill_in_only_what_is_not_read(
    tmp_path: Path, printed: Printed, given: Given | None, expected: tuple[str, str]
) -> None:
    words = read_words(printed_pdf(tmp_path / "t.pdf", printed), [1])[1]
    alone = read_table(1, INSIDE, _ROWS, words, given=given)
    [chained] = read_chain([TableArgs(1, INSIDE, _ROWS, words, given=given)])
    for table in (alone, chained):
        assert table is not None
        assert (table.title, table.unit) == expected


_LONE = [(x + 100.0, y, t) for x, y, t in _BARE]
_LONE_BOX: Box = (145.0, 95.0, 400.0, 116.0)


@pytest.mark.parametrize(
    ("x", "y", "context", "expected"),
    [
        pytest.param(155.0, 700.0, None, "Investments", id="just above"),
        pytest.param(155.0, 735.0, None, "Investments", id="higher, within reach"),
        pytest.param(155.0, 740.0, None, "", id="higher than the reach"),
        pytest.param(110.0, 700.0, None, "Investments", id="starting a little left of the box"),
        pytest.param(60.0, 700.0, None, "", id="far left of the box"),
        pytest.param(410.0, 700.0, None, "Investments", id="starting a little right of the box"),
        pytest.param(450.0, 700.0, None, "", id="far right of the box"),
        pytest.param(
            155.0, 700.0, Context(0, 700.0, (), (), ""), "Investments", id="last table a page back"
        ),
        pytest.param(
            155.0, 700.0, Context(1, 94.0, (), (), ""), "", id="part of the table right above"
        ),
    ],
)
def test_a_pages_first_table_takes_the_title_printed_near_above_its_box(
    tmp_path: Path, x: float, y: float, context: Context | None, expected: str
) -> None:
    path = printed_pdf(tmp_path / "t.pdf", [(x, y, "Investments"), *_LONE])
    table = read_table(1, _LONE_BOX, [], read_words(path, [1])[1], context=context)
    assert table is not None
    assert table.title == expected, table.title


@pytest.mark.parametrize(
    ("above", "expected"),
    [
        pytest.param("Balance Sheet", "Balance Sheet", id="a title above wins"),
        pytest.param("The figures are audited.", "Investments", id="prose above does not"),
    ],
)
def test_a_title_above_the_box_comes_before_one_in_the_header_and_one_given(
    tmp_path: Path, above: str, expected: str
) -> None:
    path = printed_pdf(tmp_path / "t.pdf", [(55.0, 712.0, above), *PRINTED])
    table = read_table(1, INSIDE, [], read_words(path, [1])[1], given=_AWAY)
    assert table is not None
    assert table.title == expected, table.title


def test_the_grid_carries_the_tables_title_and_unit(tmp_path: Path) -> None:
    words = read_words(printed_pdf(tmp_path / "t.pdf", _BARE), [1])[1]
    table = read_table(1, INSIDE, [], words, given=_HERE)
    assert table is not None
    laid = grid(table)
    assert (laid.title, laid.unit) == ("Investments", "(Rs. in crore)")
