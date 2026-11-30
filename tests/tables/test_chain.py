"""Tables read in one go (`tables.read.read_chain`): the outside state carrying the header of the
table above down to a table printing none, and the unit printed between them."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.tables import render
from cltrplusf.tables.model import Box, Table
from cltrplusf.tables.read import TableArgs, next_context, read_chain
from cltrplusf.tables.states import Context, aligned, inherits, unit_of
from cltrplusf.testing import piece, printed_pdf

UPPER = [
    (55.0, 700.0, "Particulars"),
    (200.0, 700.0, "2025"),
    (260.0, 700.0, "2024"),
    (55.0, 690.0, "Revenue"),
    (200.0, 690.0, "1,000"),
    (260.0, 690.0, "9,000"),
    (55.0, 680.0, "Other"),
    (200.0, 680.0, "5,000"),
    (260.0, 680.0, "4,000"),
]
BETWEEN = [(55.0, 640.0, "Note: the figures are audited."), (250.0, 630.0, "(Rs. in crore)")]
UPPER_BOX: Box = (45.0, 84.0, 300.0, 116.0)
LOWER_BOX: Box = (45.0, 165.0, 300.0, 186.0)


def _lower(x: float) -> list[tuple[float, float, str]]:
    return [
        (55.0, 620.0, "Cash"),
        (x, 620.0, "3,000"),
        (x + 60.0, 620.0, "2,000"),
        (55.0, 610.0, "Bank"),
        (x, 610.0, "1,000"),
        (x + 60.0, 610.0, "1,000"),
    ]


def _read(tmp_path: Path, lower_x: float, lower_page: int = 1) -> list[Table | None]:
    from cltrplusf import filed

    path = printed_pdf(tmp_path / "c.pdf", [*UPPER, *BETWEEN, *_lower(lower_x)])
    words = filed.read_words(path, [1])[1]
    return read_chain(
        [TableArgs(1, UPPER_BOX, [], words), TableArgs(lower_page, LOWER_BOX, [], words)]
    )


def _header(table: Table | None) -> list[str]:
    assert table is not None
    grid = render.grid(table)
    return [c.text for c in grid.cells if c.row < grid.header]


def test_a_table_printing_no_header_reads_under_the_header_above(tmp_path: Path) -> None:
    upper, lower = _read(tmp_path, 200.0)
    assert upper is not None and lower is not None
    assert (upper.inherited, lower.inherited) == (0, 1), lower.lines
    assert _header(lower) == _header(upper) == ["Particulars", "2025", "2024"]
    assert [r.label for r in lower.rows] == ["Cash", "Bank"]
    assert lower.unit == "(Rs. in crore)" and render.grid(lower).unit == "(Rs. in crore)"


@pytest.mark.parametrize(
    ("lower_x", "lower_page", "unit"),
    [
        pytest.param(
            120.0, 1, "(Rs. in crore)", id="its columns not under the ones above: its unit kept"
        ),
        pytest.param(200.0, 2, "", id="the table above on another page"),
    ],
)
def test_no_header_is_carried_down_when(
    tmp_path: Path, lower_x: float, lower_page: int, unit: str
) -> None:
    _, lower = _read(tmp_path, lower_x, lower_page)
    assert lower is not None
    assert lower.inherited == 0, lower.lines
    assert _header(lower) == [] and lower.unit == unit, lower.unit


@pytest.mark.parametrize(
    ("lower", "upper", "expected"),
    [
        pytest.param([208.0, 268.0], [208.0, 268.0], True, id="every column under one above"),
        pytest.param([208.0, 268.0, 330.0], [208.0, 268.0], True, id="all but one"),
        pytest.param([208.0, 330.0, 400.0], [208.0], False, id="one of three"),
        pytest.param([150.0, 330.0], [208.0, 268.0], False, id="none"),
        pytest.param([], [208.0], False, id="no value column"),
    ],
)
def test_aligned(lower: list[float], upper: list[float], expected: bool) -> None:
    assert aligned(lower, upper) is expected


def _context(page: int = 1) -> Context:
    head = ((piece("Particulars", 10, 60), piece("2025", 200, 224)),)
    return Context(page, 50.0, head, (224.0,), "(₹ in crore)")


@pytest.mark.parametrize(
    ("own_header", "context", "expected"),
    [
        pytest.param(0, _context(), True, id="no header of its own"),
        pytest.param(1, _context(), True, id="only a unit line of its own"),
        pytest.param(2, _context(), False, id="a heading of its own"),
        pytest.param(0, _context(page=2), False, id="the context from another page"),
        pytest.param(0, None, False, id="no table above"),
    ],
)
def test_inherits(own_header: int, context: Context | None, expected: bool) -> None:
    own = [
        [piece("(₹ in crore)", 200, 224)],
        [piece("As at", 200, 224)],
        [piece("Cash", 10, 40), piece("3,000", 200, 224)],
    ]
    if own_header == 0:
        own = own[2:]
    assert inherits(own, 100.0, own_header, context, 1) is expected


def test_the_context_passes_through_a_table_inheriting_and_restarts_at_one_with_a_header(
    tmp_path: Path,
) -> None:
    upper, lower = _read(tmp_path, 202.0)  # its columns 2 points off, still under the ones above
    first = next_context(upper, None, 1, UPPER_BOX)
    assert [p.text for p in first.header[0]] == ["Particulars", "2025", "2024"], first
    second = next_context(lower, first, 1, LOWER_BOX)
    assert (second.header, second.bottom, second.unit) == (first.header, 186.0, "(Rs. in crore)")
    assert second.rights == first.rights  # the columns it read under, not its own
    assert next_context(None, second, 2, LOWER_BOX).header == ()  # a new page: nothing carried


def test_unit_of_reads_the_first_unit_stated() -> None:
    lines = [
        [piece("Note", 10, 30)],
        [piece("(₹ in Crores)", 10, 60)],
        [piece("₹ in Million", 0, 9)],
    ]
    assert unit_of(lines) == "(₹ in Crores)" and unit_of(lines[:1]) == ""


def test_a_table_reading_under_the_header_above_takes_its_unit_when_none_prints_between(
    tmp_path: Path,
) -> None:
    from cltrplusf import filed
    from cltrplusf.tables.read import read_table

    path = printed_pdf(tmp_path / "u.pdf", [*UPPER, *_lower(200.0)])
    words = filed.read_words(path, [1])[1]
    upper = read_table(1, UPPER_BOX, [], words)
    carried = next_context(upper, None, 1, UPPER_BOX)
    context = Context(1, carried.bottom, carried.header, carried.rights, "(Rs. in crore)")
    lower = read_table(1, LOWER_BOX, [], words, context=context)
    assert lower is not None and lower.inherited == 1 and lower.unit == "(Rs. in crore)", lower
