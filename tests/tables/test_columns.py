"""`tables.columns`: a table's columns found from where its words print, and its pieces placed."""

from __future__ import annotations

import pytest

from cltrplusf.tables.columns import detect, docling_disagrees, label_edge, place
from cltrplusf.tables.model import Cell, Extent, Piece

_BOX = (40.0, 0.0, 300.0, 400.0)


def _p(text: str, left: float, right: float, top: float = 0.0) -> Piece:
    return Piece(text, (left, top, right, top + 10.0))


def _rows(n: int, *extra: list[Piece]) -> list[list[Piece]]:
    """A header line, then `n` body lines: a label, a figure ending at 150, one ending at 220."""
    head = [_p("Particulars", 50, 100), _p("2025", 130, 150), _p("2024", 200, 220)]
    body = [[_p(f"Item {k}", 50, 90), _p("1,234", 125, 150), _p("987", 205, 220)] for k in range(n)]
    return [head, *body, *extra]


def _count(columns: list[Extent]) -> int:
    return len(columns)


@pytest.mark.parametrize(
    ("lines", "label_right", "flat", "expected"),
    [
        pytest.param(_rows(10), 124.0, False, 3, id="a label and two figure columns"),
        pytest.param(
            _rows(10, [_p("Assets carried at fair value through", 50, 230)]),
            124.0,
            False,
            3,
            id="one line across the gutters does not merge columns",
        ),
        pytest.param(
            [
                [_p("Name", 50, 90), _p("Note", 120, 140), _p("Amount", 180, 220)],
                *[
                    [
                        _p(f"Item {k}", 50, 90),
                        _p("17619.87", 120, 150),
                        _p("see note", 140, 195) if k < 3 else _p("x", 290, 291),
                        _p("4,000", 196, 220),
                    ]
                    for k in range(10)
                ],
            ],
            119.0,
            False,
            4,
            id="two printed figure columns with words bridging them are split",
        ),
        pytest.param(
            [
                [_p("S.No.", 50, 60), _p("Particulars", 70, 120), _p("2025", 230, 250)],
                *[
                    [_p(f"{k}.", 50, 58), _p("Item", 70, 110), _p("1,234", 225, 250)]
                    for k in range(10)
                ],
            ],
            224.0,
            False,
            2,
            id="the label column ends at the gutter before the first value",
        ),
        pytest.param(
            [
                [_p("Name", 50, 90), _p("City", 150, 190)],
                *[[_p("Anita Rao", 50, 101), _p("Pune", 150, 180)] for _ in range(10)],
                [_p("Employees hired in the year and since", 50, 200)],
            ],
            40.0,
            True,
            2,
            id="one line across a gutter of words does not merge it",
        ),
        pytest.param(
            [
                [_p("Name", 50, 100), _p("City", 120, 160)],
                *[[_p("Anita Rao", 50, 101), _p("Pune", 104, 140)] for _ in range(10)],
            ],
            40.0,
            True,
            2,
            id="a narrow gutter splits where the header also leaves a gap",
        ),
        pytest.param(
            [
                [_p("Name and city", 50, 160)],
                *[[_p("Anita Rao", 50, 101), _p("Pune", 104, 140)] for _ in range(10)],
            ],
            40.0,
            True,
            1,
            id="a narrow gutter without a header gap does not split",
        ),
        pytest.param(
            [[_p("Particulars", 50, 100)], [_p("Item", 50, 90), _p("1,234", 125, 150)]],
            124.0,
            False,
            2,
            id="one body line: no printed figure column to split",
        ),
        pytest.param(
            [[_p("Particulars", 50, 100), _p("2025", 130, 150)]],
            124.0,
            False,
            2,
            id="no body line: the label column and one more",
        ),
    ],
)
def test_detect(lines: list[list[Piece]], label_right: float, flat: bool, expected: int) -> None:
    found = detect(lines, 1, _BOX, label_right, flat=flat)
    assert _count(found) == expected, found
    assert all(a < b for a, b in found), found
    assert all(x[1] == y[0] for x, y in zip(found, found[1:], strict=False)), "columns touch"


def test_header_lines_mid_table_are_left_out_of_the_gutters() -> None:
    lines = [[_p("Name", 50, 90), _p("City", 150, 190)]]
    lines += [[_p("Anita Rao", 50, 101), _p("Pune", 150, 180)] for _ in range(10)]
    lines[6:6] = [[_p("Employees hired in the year and since", 50, 200)]] * 2
    assert _count(detect(lines, 1, _BOX, 40.0, flat=True)) == 1, "two crossing lines merge"
    assert _count(detect(lines, 1, _BOX, 40.0, skip=[6, 7], flat=True)) == 2, "skipped, they do not"


_COLUMNS: list[Extent] = [(40.0, 110.0), (110.0, 170.0), (170.0, 300.0)]


@pytest.mark.parametrize(
    ("piece", "column"),
    [
        pytest.param(_p("Revenue", 50, 90), 0, id="a word in the label column"),
        pytest.param(_p("1,234", 150, 172), 2, id="a value by its right edge"),
        pytest.param(_p("2025", 150, 172), 1, id="a year by its overlap"),
        pytest.param(_p("Total", 100, 160), 1, id="a word by its largest overlap"),
        pytest.param(_p("x", 310, 320), 2, id="a piece outside every column: the nearest"),
    ],
)
def test_place(piece: Piece, column: int) -> None:
    assert place([[piece]], _COLUMNS) == [[column]], piece


def test_place_without_columns_puts_everything_in_the_first() -> None:
    assert place([[_p("a", 0, 1), _p("b", 5, 6)]], []) == [[0, 0]]


def _cell(col: int, left: float, right: float) -> Cell:
    return Cell("x", 0, col, 1, col + 1, (left, 0.0, right, 10.0))


@pytest.mark.parametrize(
    ("cells", "disagrees"),
    [
        pytest.param([], False, id="Docling found no columns: no claim"),
        pytest.param(
            [_cell(0, 40, 110), _cell(1, 110, 170), _cell(2, 170, 300)],
            False,
            id="as many columns",
        ),
        pytest.param([_cell(0, 40, 110), _cell(1, 110, 300)], True, id="fewer columns"),
    ],
)
def test_docling_disagrees(cells: list[Cell], disagrees: bool) -> None:
    assert docling_disagrees(_COLUMNS, cells) is disagrees


@pytest.mark.parametrize(
    ("lines", "edge"),
    [
        pytest.param(
            [[_p("Policy", 50, 80), _p("Applies", 200, 240)]] * 3,
            140.0,
            id="the first wide gutter",
        ),
        pytest.param([[_p("One long line of prose", 50, 240)]], 300.0, id="no gutter: the box"),
    ],
)
def test_label_edge(lines: list[list[Piece]], edge: float) -> None:
    assert label_edge(lines, _BOX) == edge, lines
