"""`tables.text`: a table of text read flat by Docling's rows, and `read_table` choosing it."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.pages import read_words
from cltrplusf.tables import Cell, read_table
from cltrplusf.tables.model import Box
from cltrplusf.tables.text import docling_rows, header_lines, text_rows
from cltrplusf.testing import piece, printed_pdf


def _cell(row: int, col: int, top: float, bottom: float, header: bool = False) -> Cell:
    return Cell(
        "x", row, col, row + 1, col + 1, (col * 100.0, top, col * 100.0 + 90, bottom), header
    )


ROWS = [_cell(0, 0, 0, 10, header=True), _cell(1, 0, 20, 40), _cell(2, 0, 50, 60)]


@pytest.mark.parametrize(
    ("tops", "expected"),
    [
        pytest.param([1, 21, 31, 51], [0, 1, 1, 2], id="each line in the row holding its middle"),
        pytest.param([1, 39], [0, 1], id="between rows, the one whose edge is nearest"),
        pytest.param([51, 21], [2, 2], id="never a row above the line before's"),
    ],
)
def test_docling_rows(tops: list[float], expected: list[int]) -> None:
    lines = [[piece("w", 0, 10, top=t)] for t in tops]
    assert docling_rows(lines, ROWS) == expected


def test_a_cell_spanning_rows_draws_no_rows_band() -> None:
    spanning = Cell("x", 0, 1, 3, 2, (100.0, 0.0, 190.0, 60.0))
    lines = [[piece("w", 0, 10, top=t)] for t in (1, 21, 51)]
    assert docling_rows(lines, [*ROWS, spanning]) == [0, 1, 2]


def test_docling_rows_without_boxes_put_each_line_on_its_own() -> None:
    assert docling_rows([[piece("w", 0, 5)]] * 2, [Cell("x", 0, 0, 1, 1, None)]) == [-1, -1]


def test_header_lines_are_the_leading_lines_in_rows_of_headings_only() -> None:
    mixed = [*ROWS, Cell("y", 1, 1, 2, 2, None, header=True)]
    assert header_lines([0, 0, 1, 2], ROWS) == 2
    assert header_lines([0, 1, 1], mixed) == 1
    assert header_lines([1, 2], ROWS) == 0


def test_text_rows_join_a_docling_rows_lines_per_column() -> None:
    lines = [
        [piece("1.", 0, 8), piece("Equal", 30, 50), piece("All", 120, 130)],
        [piece("opportunity", 30, 70, top=12), piece("employees", 120, 160, top=12)],
        [
            piece("2.", 0, 8, top=24),
            piece("Leave", 30, 50, top=24),
            piece("182", 120, 135, top=24),
            piece("days", 137, 150, top=24),
        ],
    ]
    columns = [[0, 1, 2], [1, 2], [0, 1, 2, 2]]
    rows = text_rows(lines, columns, [1, 1, 2], label_right=25.0, first=4)
    assert [(r.label, r.cells, r.lines) for r in rows] == [
        ("Equal opportunity", {0: "1.", 1: "Equal opportunity", 2: "All employees"}, [4, 5]),
        ("Leave", {0: "2.", 1: "Leave", 2: "182 days"}, [6]),
    ]


def test_text_rows_without_docling_rows_take_a_row_per_line() -> None:
    lines = [[piece("Equal", 0, 20)], [piece("opportunity", 0, 40, top=12)]]
    assert [r.label for r in text_rows(lines, [[0], [0]], [-1, -1], 25.0)] == [
        "Equal",
        "opportunity",
    ]


def test_a_row_with_no_cell_of_words_has_no_label() -> None:
    [row] = text_rows([[piece("3.", 0, 8), piece("12", 30, 40)]], [[0, 1]], [1], 25.0)
    assert row.label == ""


_PRINTED = [  # (left, baseline, text) on a 792-point page: a policy table, one figure in it
    (55, 700, "Policy"),
    (200, 700, "Applies"),
    (55, 680, "Equal opportunity"),
    (200, 680, "All employees"),
    (55, 668, "employer policy"),
    (200, 668, "and probationers"),
    (55, 650, "Leave policy"),
    (200, 650, "All for 182 days"),
    (55, 635, "Code of conduct"),
    (200, 635, "Directors"),
]


def _top(baseline: float) -> Box:
    return (0.0, 792 - baseline - 8, 0.0, 792 - baseline + 2)


def _cells() -> list[Cell]:
    spans = [(0, 700, 700), (1, 680, 668), (2, 650, 650), (3, 635, 635)]
    out: list[Cell] = []
    for row, high, low in spans:
        for col, (left, right) in enumerate([(55, 150), (200, 300)]):
            box = (float(left), _top(high)[1], float(right), _top(low)[3])
            out.append(Cell("x", row, col, row + 1, col + 1, box, row == 0))
    return out


def test_read_table_reads_a_table_of_text_flat_by_doclings_rows(tmp_path: Path) -> None:
    words = read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED), [1])[1]
    table = read_table(1, (50, 80, 320, 170), _cells(), words)
    assert table is not None and table.kind == "text"
    assert [[p.text for p in line] for line in table.header] == [["Policy", "Applies"]]
    assert [(r.label, r.cells.get(1)) for r in table.rows] == [
        ("Equal opportunity employer policy", "All employees and probationers"),
        ("Leave policy", "All for 182 days"),
        ("Code of conduct", "Directors"),
    ]
    assert table.root.children == table.rows and table.blocks == [(0, 1)]
    held = " ".join(t for r in table.rows for t in r.cells.values())
    assert "182" in held


def test_a_table_printing_no_value_all_in_doclings_header_is_text(tmp_path: Path) -> None:
    words = read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED[:2]), [1])[1]
    header = [c for c in _cells() if c.row == 0]
    table = read_table(1, (50, 80, 320, 170), header, words)
    assert table is not None and (table.kind, table.header_lines, table.rows) == ("text", 1, [])


_SUMMING = [  # values on three of its seven body rows, and a total that adds up
    (55, 700, "Particulars"),
    (200, 700, "2025"),
    *[
        (55, 685 - 15 * i, name)
        for i, name in enumerate(["Leases:", "Grants:", "Loans:", "Funds:"])
    ],
    (55, 610, "Cash"),
    (200, 610, "10"),
    (55, 595, "Bank"),
    (200, 595, "20"),
    (55, 580, "Total"),
    (200, 580, "30"),
]


def test_a_table_whose_total_adds_up_is_figures_however_few_its_values(tmp_path: Path) -> None:
    words = read_words(printed_pdf(tmp_path / "p.pdf", _SUMMING), [1])[1]
    cells = []
    for row, baseline in enumerate(b for _, b, t in _SUMMING if _ == 55):
        top = 792 - baseline - 8
        for col, (left, right) in enumerate([(55, 150), (190, 240)]):
            cells.append(
                Cell("x", row, col, row + 1, col + 1, (left, top, right, top + 10), row == 0)
            )
    table = read_table(1, (50, 85, 260, 220), cells, words)
    assert table is not None and table.kind == "figures"
    assert sum(bool(r.values) for r in table.rows) * 2 < len(table.rows)


_HOLDINGS = [  # header lines over the value columns, which Docling did not mark as headings
    (200, 700, "As at"),
    (200, 688, "March 31,"),
    (200, 676, "2024"),
    (200, 664, "No. of shares"),
    (55, 650, "Ordinary shares:"),
    (55, 638, "Tata Sons"),
    (200, 638, "1,45,21,138"),
    (55, 626, "Preference shares:"),
    (55, 614, "Tata Sons"),
    (200, 614, "3,85,112"),
]


def test_header_lines_over_the_value_columns_do_not_make_a_table_text(tmp_path: Path) -> None:
    words = read_words(printed_pdf(tmp_path / "p.pdf", _HOLDINGS), [1])[1]
    cells = []
    for row, baseline in enumerate(sorted({b for _, b, _ in _HOLDINGS[4:]}, reverse=True)):
        top = 792 - baseline - 8
        for col, (left, right) in enumerate([(55, 150), (190, 260)]):
            cells.append(Cell("x", row, col, row + 1, col + 1, (left, top, right, top + 10)))
    table = read_table(1, (50, 85, 270, 190), cells, words)
    assert table is not None and (table.kind, table.header_lines) == ("figures", 4)


@pytest.mark.parametrize(
    ("values", "kind"),
    [
        pytest.param(["1,010", "2,020", "3,030", "on demand", "on call"], "figures", id="most"),
        pytest.param(["1,010", "2,020", "on demand", "on call", "monthly"], "text", id="too few"),
        pytest.param(
            ["1,010", "2,020", "to 3,030 staff", "in 4,040 towns", "for 5,050 days"],
            "text",
            id="a number among words is no figure",
        ),
        pytest.param(["1,010", "2,020", "NA", "N.A.", "n/a"], "text", id="nor is not applicable"),
        pytest.param(["1,010", "2,020", "Nil", "Nil", "Nil"], "figures", id="nil is a zero"),
        pytest.param(
            ["1,010", "2,020", "3,030 crore", "on demand", "on call"],
            "figures",
            id="a number with its scale is one",
        ),
        pytest.param(
            ["1,010", "2,020", "NA|to 3,030 staff", "NA|in 4,040 towns", "NA|for 5,050 days"],
            "text",
            id="not applicable beside a number among words",
        ),
    ],
)
def test_a_table_is_figures_by_its_rows_printing_one_alone(
    values: list[str], kind: str, tmp_path: Path
) -> None:
    heads = [(55, "Particulars"), (200, "Basis"), (290, "Reach")]
    printed: list[tuple[float, float, str]] = [(x, 700, t) for x, t in heads]
    cells = [Cell("x", 0, c, 1, c + 1, (x, 84, x + 90, 94), True) for c, x in enumerate((55, 190))]
    names = ("Cash", "Bank", "Loans", "Bonds", "Funds")
    for i, (name, value) in enumerate(zip(names, values, strict=True)):
        printed.append((55, 685 - 15 * i, name))
        printed += [(200 + 90 * c, 685 - 15 * i, t) for c, t in enumerate(value.split("|"))]
        top = 99.0 + 15 * i
        cells += [
            Cell("x", i + 1, c, i + 2, c + 1, (x, top, x + 90, top + 10))
            for c, x in enumerate((55, 190))
        ]
    words = read_words(printed_pdf(tmp_path / "p.pdf", printed), [1])[1]
    table = read_table(1, (50, 82, 400, 172), cells, words)
    assert table is not None and table.kind == kind, table
