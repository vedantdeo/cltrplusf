"""`tables.header` and `tables.rows`: where the body begins, and wrapped labels joined."""

from __future__ import annotations

import pytest

from cltrplusf.tables.header import (
    apart,
    block_heads,
    body_line,
    gutter_floor,
    header_rows,
    headerish,
    label_right,
    phrases,
    section_row,
)
from cltrplusf.tables.model import Piece
from cltrplusf.tables.rows import Line, read_line, rows_of, wrap
from cltrplusf.testing import piece

EDGE = 60.0  # where the label column ends in these tables


@pytest.mark.parametrize(
    ("text", "small_ok", "expected"),
    [
        ("Particulars", True, True),
        ("2025", False, True),
        ("FY 2024-25", False, True),
        ("March 31, 2025", False, True),
        ("31.03.2024", False, True),
        ("234567", False, True),
        ("3", True, True),
        ("1-2", True, True),
        ("3", False, False),
        ("1,234", True, False),
        pytest.param("1,900", False, False, id="a figure grouped like a year is no year"),
        ("(12.5)", True, False),
    ],
)
def test_headerish(text: str, small_ok: bool, expected: bool) -> None:
    assert headerish(text, small_ok) is expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param([piece("Revenue", 0, 40), piece("1,234", 80, 100)], True, id="a figure"),
        pytest.param(
            [piece("Provision", 0, 40), piece("85", 80, 90)],
            True,
            id="a small number under a row label",
        ),
        pytest.param(
            [piece("Particulars", 0, 40), piece("1", 80, 85), piece("year", 87, 100)],
            False,
            id="a small number under a column heading",
        ),
        pytest.param(
            [piece("Balance", 0, 40), piece("–", 80, 84), piece("–", 120, 124)],
            True,
            id="a labelled row of dashes",
        ),
        pytest.param([piece("2025", 80, 100), piece("2024", 120, 140)], False, id="years"),
        pytest.param([piece("1", 70, 75), piece("234567", 80, 120)], False, id="column numbers"),
    ],
)
def test_body_line(line: list[Piece], expected: bool) -> None:
    assert body_line(line, EDGE) is expected


def _phrase(*words: tuple[str, float, float]) -> list[Piece]:
    return [piece(t, left, right) for t, left, right in words]


_JUSTIFIED = _phrase(("Sales", 0, 20), ("tax", 29, 41), ("deferral", 50, 82))  # 9-point spaces


@pytest.mark.parametrize(
    ("line", "finding", "set_off", "expected"),
    [
        pytest.param(
            _phrase(("Trade", 0, 20), ("payables", 22, 50)),
            "header",
            False,
            True,
            id="one phrase in the label column",
        ),
        pytest.param(
            _phrase(("21.", 0, 8), ("Trade", 30, 50), ("payables", 52, 80)),
            "header",
            False,
            True,
            id="a hanging number's tab",
        ),
        pytest.param(
            _phrase(("A.", 0, 8), ("I.", 10, 16), ("Demand deposits", 40, 100)),
            "header",
            False,
            True,
            id="numbering marks printed together, set aside",
        ),
        pytest.param(
            _phrase(("64", 0, 8), ("2", 40, 44), ("resolved", 80, 110)),
            "header",
            False,
            False,
            id="figures printed apart are no numbering",
        ),
        pytest.param(
            _phrase(("Particulars", 0, 40), ("2025", 90, 110)),
            "header",
            False,
            False,
            id="a gap the width of a column",
        ),
        pytest.param(
            _phrase(("2025", 90, 110)),
            "header",
            False,
            False,
            id="starting right of the label column",
        ),
        pytest.param(
            _phrase(("Permanent", 90, 130), ("employees", 132, 170)),
            "header",
            True,
            True,
            id="right of the label column, in a band of its own",
        ),
        pytest.param(
            _phrase(("1", 0, 4), ("234567", 8, 40)),
            "header",
            True,
            False,
            id="column numbers, even in a band",
        ),
        pytest.param(
            _phrase(("As at 31 March 2026", 0, 45), ("As at 31 March 2025", 50, 95)),
            "header",
            False,
            False,
            id="period headings",
        ),
        pytest.param(
            _phrase(
                ("granted", 0, 28),
                ("from", 30, 45),
                ("April 2021", 47, 85),
                ("to", 87, 94),
                ("March 2026", 96, 135),
            ),
            "header",
            False,
            True,
            id="a sentence naming two periods",
        ),
        pytest.param(
            _JUSTIFIED, "header", False, True, id="a justified label, judged in line heights"
        ),
        pytest.param(
            _JUSTIFIED, "columns", False, False, id="a justified label, judged by the gutter floor"
        ),
        pytest.param(
            _phrase(("Other than", 120, 160), ("Permanent", 163, 200)),
            "columns",
            False,
            True,
            id="anywhere once the header is known",
        ),
        pytest.param(_phrase(("2", 200, 204)), "columns", False, True, id="a lone subscript"),
        pytest.param(
            _phrase(("2", 0, 4), ("Expansion", 40, 80)),
            "columns",
            False,
            False,
            id="a serial number printed apart is a column",
        ),
        pytest.param(
            _phrase(("ESOS", 0, 20), ("2022", 22, 40), ("(08-03-2026)", 42, 90)),
            "columns",
            False,
            True,
            id="two periods, once the header is known",
        ),
    ],
)
def test_section_row(line: list[Piece], finding: str, set_off: bool, expected: bool) -> None:
    if finding == "header":
        assert section_row(line, EDGE, set_off) is expected
    else:
        assert section_row(line, None, floor=gutter_floor([line])) is expected


@pytest.mark.parametrize(
    ("lines", "edge"),
    [
        pytest.param(
            [[piece("Provision", 15, 50), piece("2,211", 120, 140)]],
            119.0,
            id="just left of the first value",
        ),
        pytest.param(
            [
                [piece("Cost", 15, 30), piece("2,211", 120, 140)],
                [piece("Tax", 15, 30), piece("1,050", 100, 140)],
            ],
            99.0,
            id="the leftmost value on any line",
        ),
        pytest.param(
            [[piece("Note", 0, 20), piece("12", 60, 70)]], None, id="two digits are no value"
        ),
        pytest.param(
            [
                [
                    piece("58,000", 10, 40),
                    piece("7.77%", 45, 60),
                    piece("Bonds", 65, 90),
                    piece("–", 120, 125),
                    piece("581.89", 150, 175),
                ]
            ],
            149.0,
            id="figures in a phrase with words are not a value column's",
        ),
        pytest.param(
            [
                [
                    piece("Loan", 15, 30),
                    piece("2,211", 100, 140),
                    piece("Repaid in 12 instalments", 200, 300),
                ]
            ],
            99.0,
            id="a value apart from its words, a column of text after it",
        ),
        pytest.param(
            [[piece("Particulars", 0, 40), piece("2025", 90, 110)]], None, id="a year is no value"
        ),
        pytest.param(
            [
                [piece("Cost", 15, 30), piece("2,211", 100, 140)],
                [piece("Tax", 15, 30), piece("1,050", 110, 140)],
                [piece("401", 10, 25)],
            ],
            99.0,
            id="a stray figure is no column: the leftmost figures lined up on two lines",
        ),
        pytest.param(
            [
                [
                    piece("Price:", 15, 40),
                    piece("₹", 454, 458),
                    piece("549.31", 460, 485),
                    piece("at", 488, 495),
                    piece("01.07.2021", 497, 540),
                ],
                [
                    piece("₹", 454, 458),
                    piece("549.31", 460, 485),
                    piece("at", 488, 495),
                    piece("05.10.2020", 497, 540),
                ],
            ],
            459.0,
            id="a value with its currency, a date and a joining word",
        ),
        pytest.param(
            [
                [
                    piece("Volatility:", 15, 60),
                    piece("133.79%", 465, 500),
                    piece("to", 503, 510),
                    piece("136.25%", 513, 548),
                ]
            ],
            464.0,
            id="a range of values",
        ),
    ],
)
def test_label_right(lines: list[list[Piece]], edge: float | None) -> None:
    assert label_right(lines) == edge, lines


def _stacked(lines: list[list[Piece]]) -> list[list[Piece]]:
    """Lines one under the other, 12 points apart, as a page prints them."""
    return [
        [piece(p.text, p.box[0], p.box[2], 12.0 * i, p.bold) for p in line]
        for i, line in enumerate(lines)
    ]


_TABLE = [
    [piece("(₹ in crore)", 200, 240)],
    [piece("Particulars", 0, 40), piece("2025", 150, 170), piece("2024", 200, 220)],
    [piece("Secured", 0, 30, bold=True)],
    [
        piece("Term", 0, 20),
        piece("loans", 22, 45),
        piece("1,000", 150, 170),
        piece("900", 205, 220),
    ],
]


def test_header_rows_stop_at_the_first_value_line_less_its_section_label() -> None:
    assert header_rows(_stacked(_TABLE), EDGE) == 2


def test_header_rows_never_take_a_line_naming_two_periods_for_a_label() -> None:
    lines = [
        [piece("(₹ in crore)", 200, 240)],
        [piece("As at 31 March 2026", 20, 45), piece("As at 31 March 2025", 50, 75)],
        [piece("Contribution", 0, 40)],
        [piece("Pension", 0, 30), piece("1,090.08", 150, 170), piece("956.91", 200, 220)],
    ]
    assert header_rows(_stacked(lines), EDGE) == 2


@pytest.mark.parametrize(
    ("set_off", "expected"),
    [
        pytest.param([], 3, id="a centred line, nothing setting it off, stays header"),
        pytest.param(
            [False, False, True, False], 2, id="a centred line in a band of its own opens the body"
        ),
    ],
)
def test_header_rows_take_a_banded_line_for_a_section_wherever_it_prints(
    set_off: list[bool], expected: int
) -> None:
    lines = [
        [piece("(₹ in crore)", 200, 240)],
        [piece("Particulars", 0, 40), piece("2025", 150, 170), piece("2024", 200, 220)],
        [piece("Permanent", 100, 140), piece("employees", 142, 180)],
        [piece("Male", 0, 20), piece("1,000", 150, 170), piece("900", 205, 220)],
    ]
    assert header_rows(_stacked(lines), EDGE, set_off) == expected


def test_a_table_printing_no_value_has_no_header_to_find() -> None:
    assert header_rows([[piece("Name", 0, 20)], [piece("Director", 0, 30)]], EDGE) is None


def _line(
    label: str, x: float = 0.0, bold: bool = False, values: bool = False, numbered: bool = False
) -> Line:
    return Line(label + (" 100" if values else ""), label, x, numbered, bold, values)


@pytest.mark.parametrize(
    ("lines", "i", "expected"),
    [
        pytest.param(
            [_line("Other Financial Assets at Amortised", values=True), _line("cost")],
            1,
            "up",
            id="a lowercase second line",
        ),
        pytest.param(
            [_line("Total outstanding dues of", values=True), _line("Micro enterprises")],
            1,
            "up",
            id="the line above ends on a connective",
        ),
        pytest.param(
            [_line("Total for a", values=True), _line("Year")],
            1,
            "up",
            id="the line above ends on the article a",
        ),
        pytest.param(
            [_line("Preference shares Series A", values=True), _line("Debentures")],
            1,
            "none",
            id="a label ending in capital A is not the article",
        ),
        pytest.param(
            [_line("Equity shares Class A"), _line("Debentures")],
            0,
            "none",
            id="a label ending in capital A does not wrap down",
        ),
        pytest.param(
            [_line("Bonds (cumulative", values=True), _line("Redeemable)")],
            1,
            "up",
            id="the line above leaves a bracket open",
        ),
        pytest.param(
            [_line("National Bank for Agriculture and"), _line("Rural Development")],
            0,
            "down",
            id="ending on a connective",
        ),
        pytest.param(
            [_line("Investment in deposits"), _line("", values=True), _line("(original maturity)")],
            0,
            "down",
            id="wrapped around its own values",
        ),
        pytest.param(
            [_line("Commercial vehicle"), _line("Undertaking", values=True)],
            0,
            "down",
            id="a plain label over a row at its indent",
        ),
        pytest.param(
            [_line("Secured", bold=True), _line("Term loans", values=True)],
            0,
            "none",
            id="a bold section label",
        ),
        pytest.param(
            [_line("Secured:"), _line("Term loans", values=True)],
            0,
            "none",
            id="a label ending in a colon",
        ),
        pytest.param(
            [_line("Investments"), _line("Mutual funds", x=20, values=True)],
            0,
            "none",
            id="a row indented under it",
        ),
        pytest.param(
            [_line("Revenue", values=True), _line("(a) Others", numbered=True)],
            1,
            "none",
            id="a numbered line starts its own row",
        ),
    ],
)
def test_wrap(lines: list[Line], i: int, expected: str) -> None:
    assert wrap(lines, i) == expected


def test_read_line_splits_label_from_values() -> None:
    line = read_line(
        [
            piece("(a)", 0, 10),
            piece("Loans", 20, 40),
            piece("1,234", 150, 170),
            piece("–", 200, 204),
        ],
        EDGE,
    )
    assert (line.label, line.text_x, line.numbered, line.values) == ("(a) Loans", 20, True, True)


def test_rows_of_joins_wrapped_labels_and_keeps_every_cell() -> None:
    body = [
        [
            piece("Other", 0, 20),
            piece("Financial", 22, 50),
            piece("Assets", 52, 59),
            piece("741", 150, 165),
            piece("1,149", 200, 220),
        ],
        [piece("cost", 0, 20)],
        [piece("Others", 0, 30), piece("420", 150, 165), piece("399", 205, 220)],
    ]
    columns = [[0, 0, 0, 1, 2], [0], [0, 1, 2]]
    rows = rows_of(body, columns, EDGE, first=3)
    assert [(r.label, r.lines) for r in rows] == [
        ("Other Financial Assets cost", [3, 4]),
        ("Others", [5]),
    ]
    assert rows[0].cells == {0: "Other Financial Assets cost", 1: "741", 2: "1,149"}
    assert rows[0].values == {1: (741.0, 0), 2: (1149.0, 0)}


def test_rows_of_carries_a_label_down_into_its_row() -> None:
    body = [
        [piece("Commercial", 0, 40), piece("vehicle", 42, 59)],
        [piece("undertaking", 0, 50), piece("690", 150, 165)],
    ]
    [row] = rows_of(body, [[0, 0], [0, 1]], EDGE)
    assert (row.label, row.values, row.lines) == (
        "Commercial vehicle undertaking",
        {1: (690.0, 0)},
        [0, 1],
    )


def test_a_label_carried_down_takes_the_lowercase_line_below_not_the_row_above() -> None:
    body = [
        [piece("Revenue", 0, 30), piece("100", 150, 165)],
        [piece("National", 0, 30), piece("Bank", 32, 45), piece("and", 47, 58)],
        [piece("rural", 0, 20), piece("development", 22, 58)],
        [piece("Others", 0, 30), piece("5", 150, 155)],
    ]
    rows = rows_of(body, [[0, 1], [0, 0, 0], [0, 0], [0, 1]], EDGE)
    assert [r.label for r in rows] == ["Revenue", "National Bank and rural development", "Others"]


_ROW = [piece("Revenue", 0, 30), piece("1,000", 150, 170), piece("900", 205, 220)]
_AS_AT = [
    piece("As", 150, 158),
    piece("at", 160, 166),
    piece("As", 205, 213),
    piece("at", 215, 221),
]
_DATES = [piece("March 31, 2025", 40, 170), piece("March 31, 2024", 175, 220)]
_UNITS = [piece("(No.)", 150, 170), piece("(%)", 205, 220)]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            [_ROW, _AS_AT, _DATES, _UNITS, _ROW],
            [(1, 4)],
            id="a period line with the heading lines above and below it",
        ),
        pytest.param(
            [_ROW, [piece("2025", 150, 170), piece("2024", 205, 220)], _ROW],
            [(1, 2)],
            id="a line of years alone",
        ),
        pytest.param(
            [_ROW, [piece("Balance", 0, 30), piece("2025", 150, 170), piece("2024", 205, 220)]],
            [],
            id="years beside a row label",
        ),
        pytest.param([_ROW, [piece("2025", 150, 170)], _ROW], [], id="one period"),
        pytest.param(
            [_ROW, [piece("2025", 90, 110), piece("2024", 120, 140), piece("1,234", 150, 170)]],
            [],
            id="years printed beside a figure",
        ),
        pytest.param([_DATES, _ROW], [], id="never the body's first line"),
        pytest.param([_ROW, _DATES], [], id="never its last"),
        pytest.param(
            [
                _ROW,
                [
                    piece("April 2025", 150, 170),
                    piece("to", 172, 180),
                    piece("May", 182, 200),
                    piece("2029", 202, 220),
                ],
                _ROW,
            ],
            [],
            id="prose joining two dates",
        ),
        pytest.param(
            [_ROW, [piece("2024", 150, 170), piece("2025.", 205, 220)], _ROW],
            [],
            id="a sentence ending in a full stop",
        ),
        pytest.param([_ROW, _DATES, _ROW, _DATES, _ROW], [(1, 2), (3, 4)], id="two blocks"),
    ],
)
def test_block_heads(body: list[list[Piece]], expected: list[tuple[int, int]]) -> None:
    assert block_heads(body, EDGE) == expected


@pytest.mark.parametrize(
    ("walls", "join", "expected"),
    [
        pytest.param([], 6.0, False, id="close, nothing drawn between"),
        pytest.param([], 2.0, True, id="further apart than the join"),
        pytest.param([22.0], 6.0, True, id="a line drawn between them"),
        pytest.param([10.0], 6.0, False, id="a line drawn through the left piece is not between"),
    ],
)
def test_apart(walls: list[float], join: float, expected: bool) -> None:
    assert apart(piece("As at", 0, 20), piece("2025", 24, 40), join, walls) is expected


@pytest.mark.parametrize("walls", [[], [38.5]], ids=["nothing drawn", "a line drawn between"])
def test_phrases_part_at_a_drawn_line(walls: list[float]) -> None:
    line = [piece("As on", 0, 20), piece("date", 22, 37), piece("As on", 40, 60)]
    assert len(phrases(line, walls)) == 1 + len(walls)


@pytest.mark.parametrize("label_right", [EDGE, None], ids=["finding the header", "finding columns"])
def test_a_section_row_never_crosses_a_drawn_line(label_right: float | None) -> None:
    line = [piece("As on", 0, 20), piece("date", 22, 37), piece("As on", 40, 60)]
    assert section_row(line, label_right, floor=6.0)
    assert not section_row(line, label_right, floor=6.0, walls=[38.5])


@pytest.mark.parametrize("drawn", [[], [[], [], [72.5], []]], ids=["nothing drawn", "a line drawn"])
def test_header_rows_never_take_two_cells_for_a_section_label(drawn: list[list[float]]) -> None:
    lines = [
        [piece("(₹ in crore)", 200, 240)],
        [piece("Particulars", 0, 40), piece("2025", 150, 170), piece("2024", 200, 220)],
        [piece("As on", 45, 70), piece("As on", 75, 100)],
        [piece("Male", 0, 20), piece("1,000", 150, 170), piece("900", 205, 220)],
    ]
    assert header_rows(_stacked(lines), EDGE, drawn=drawn) == (2 if not drawn else 3)
