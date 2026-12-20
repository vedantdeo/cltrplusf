"""`tables.render`: a read table as a `Grid` laid out as printed."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from cltrplusf.pages import read_words
from cltrplusf.tables import read_table
from cltrplusf.tables.model import Cell, Piece, Row, Rule, Table
from cltrplusf.tables.render import _drawn_head, as_cells, grid, grid_rows
from cltrplusf.testing import printed_pdf


@pytest.mark.parametrize(
    ("rows", "header", "spans"),
    [
        pytest.param(
            [["", "2025", "2025"], ["x", "1", "1"]],
            1,
            [1, 2, 1, 1, 1],
            id="a heading repeated is one span",
        ),
        pytest.param(
            [["", "2025", "2025"], ["x", "1", "1"]],
            0,
            [1, 1, 1, 1, 1, 1],
            id="body cells never merge",
        ),
        pytest.param([["", "", "A"]], 1, [1, 1, 1], id="empty header cells stay apart"),
    ],
)
def test_as_cells(rows: list[list[str]], header: int, spans: list[int]) -> None:
    assert [c.cols for c in as_cells(rows, header)] == spans


_PRIOR = [  # each row's previous year printed in brackets on the line under it
    (55, 700, "Particulars"),
    (200, 700, "Subsidiary"),
    (260, 700, "Associate"),
    (55, 680, "Deposits"),
    (200, 680, "10.00"),
    (260, 680, "20.00"),
    (200, 668, "(5.00)"),
    (260, 668, "(6.00)"),
    (55, 650, "Total"),
    (200, 650, "30.00"),
    (260, 650, "40.00"),
    (200, 638, "(7.00)"),
    (260, 638, "(8.00)"),
]


def test_previous_years_folded_into_columns_are_laid_out_as_printed(tmp_path: Path) -> None:
    words = read_words(printed_pdf(tmp_path / "p.pdf", _PRIOR), [1])[1]
    cells = [Cell("Particulars", 0, 0, 1, 1, (55, 85, 90, 95))]
    table = read_table(1, (50, 80, 300, 170), cells, words, prior_in_brackets=True)
    assert table is not None
    got = grid(table)
    rows: dict[int, list[str]] = {}
    for c in got.cells:
        rows.setdefault(c.row, []).append(c.text)
    assert got.header == 1
    assert list(rows.values()) == [
        ["Particulars", "Subsidiary", "Associate"],
        ["Deposits", "10.00", "20.00"],
        ["", "(5.00)", "(6.00)"],
        ["Total", "30.00", "40.00"],
        ["", "(7.00)", "(8.00)"],
    ], rows


_BODY = [
    Piece("Revenue", (50, 120, 90, 128)),
    Piece("10", (180, 120, 200, 128)),
    Piece("20", (280, 120, 300, 128)),
]


@pytest.mark.parametrize(
    ("head", "drawn_at", "expected"),
    [
        pytest.param(
            [
                Piece("Particulars", (50, 100, 95, 108)),
                Piece("2025", (180, 100, 200, 108)),
                Piece("2024", (280, 100, 300, 108)),
            ],
            [120, 225],
            ("Particulars", "2025", "2024"),
            id="one heading per part: each over its column",
        ),
        pytest.param(
            [
                Piece("Particulars", (50, 100, 95, 108)),
                Piece("Audited", (130, 100, 160, 108)),
                Piece("Restated", (185, 100, 215, 108)),
                Piece("2024", (280, 100, 300, 108)),
            ],
            [120, 225],
            ("Particulars", "Audited Restated", "2024"),
            id="two headings over one column: both kept",
        ),
        pytest.param(
            [
                Piece("Particulars", (50, 100, 95, 108)),
                Piece("Note", (122, 100, 138, 108)),
                Piece("2025", (180, 100, 200, 108)),
                Piece("2024", (280, 100, 300, 108)),
            ],
            [120, 140, 225],
            ("Particulars", "Note 2025", "2024"),
            id="a part with no column under it: its heading joins the nearest column",
        ),
        pytest.param(
            [
                Piece("Particulars", (50, 100, 95, 108)),
                Piece("Group", (210, 100, 240, 108)),
                Piece("2024", (280, 100, 300, 108)),
            ],
            [120, 225],
            ("Particulars", "Group", "2024"),
            id="a heading centred on a segment belongs to one side",
        ),
    ],
)
def test_drawn_head_drops_no_word(
    head: list[Piece], drawn_at: list[float], expected: tuple[str, ...]
) -> None:
    table = Table(
        page=1,
        box=(45, 95, 305, 130),
        lines=[head, _BODY],
        header_lines=1,
        label_right=100,
        rows=[],
        root=Row("", {}, {}, 0, False, []),
        columns=[(50, 100), (150, 200), (250, 300)],
        rules=tuple(Rule(False, x, 98, 130) for x in drawn_at),
    )
    drawn = _drawn_head(table, 3)
    assert drawn is not None
    rows, _ = drawn
    words = Counter(w for row in rows for text in row for w in text.split())
    assert words == Counter(w for p in head for w in p.text.split()), rows
    assert rows[0] == expected, rows


_UNIT = [
    Piece("(Rs", (250, 88, 265, 96)),
    Piece("in", (267, 88, 275, 96)),
    Piece("crore)", (277, 88, 300, 96)),
]
_HEAD = [
    Piece("Particulars", (50, 100, 95, 108)),
    Piece("2025", (180, 100, 200, 108)),
    Piece("2024", (280, 100, 300, 108)),
]


@pytest.mark.parametrize(
    ("lines", "unit", "drawn_at", "expected"),
    [
        pytest.param(
            [_UNIT, _HEAD],
            "(Rs in crore)",
            [],
            [("Particulars", "2025", "2024")],
            id="a line stating only the unit is no header row",
        ),
        pytest.param(
            [_UNIT, _HEAD],
            "",
            [],
            [("", "", "(Rs in crore)"), ("Particulars", "2025", "2024")],
            id="with no unit read, the line stays a row",
        ),
        pytest.param(
            [
                [
                    *(
                        Piece(p.text, (p.box[0] - 100, p.box[1], p.box[2] - 100, p.box[3]))
                        for p in _UNIT
                    ),
                    *_UNIT,
                ],
                _HEAD,
            ],
            "(Rs in crore)",
            [],
            [("", "(Rs in crore)", "(Rs in crore)"), ("Particulars", "2025", "2024")],
            id="a unit printed over each column stays the columns'",
        ),
        pytest.param(
            [[*_UNIT[:2], Piece("crore)*", (277, 88, 303, 96))], _HEAD],
            "(Rs in crore)",
            [],
            [("", "", "(Rs in crore)*"), ("Particulars", "2025", "2024")],
            id="a unit line printing more than the unit stays",
        ),
        pytest.param(
            [
                [
                    Piece(p.text, (p.box[0] - 100, p.box[1] - 12, p.box[2] - 100, p.box[3] - 12))
                    for p in _UNIT
                ],
                _UNIT,
                _HEAD,
            ],
            "(Rs in crore)",
            [],
            [("", "(Rs in crore)", ""), ("", "", "(Rs in crore)"), ("Particulars", "2025", "2024")],
            id="units on two lines are the columns'",
        ),
        pytest.param(
            [_UNIT, _HEAD],
            "(Rs in crore)",
            [120, 225],
            [("Particulars", "2025", "2024")],
            id="a drawn header leaves the unit's band out too",
        ),
    ],
)
def test_the_unit_is_the_table_s_not_a_header_row(
    lines: list[list[Piece]], unit: str, drawn_at: list[float], expected: list[tuple[str, ...]]
) -> None:
    table = Table(
        page=1,
        box=(45, 85, 305, 130),
        lines=[*lines, _BODY],
        header_lines=len(lines),
        label_right=100,
        rows=[],
        root=Row("", {}, {}, 0, False, []),
        columns=[(50, 100), (150, 200), (250, 300)],
        rules=tuple(Rule(False, x, 86, 130) for x in drawn_at),
        unit=unit,
    )
    head, _ = grid_rows(table)
    assert list(head) == expected, head
    assert grid(table).header == len(expected)
