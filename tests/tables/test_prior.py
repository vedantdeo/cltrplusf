"""`tables.prior`: previous-year figures in brackets, where a document says so."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf import filed
from cltrplusf.tables import Cell, Row, read_table
from cltrplusf.tables.nest import adds_up
from cltrplusf.tables.prior import fold, states_prior_in_brackets, year_back
from cltrplusf.tables.render import grid_rows
from cltrplusf.testing import Grid, docling, printed_pdf


@pytest.mark.parametrize(
    ("text", "stated"),
    [
        ("Figures in brackets relate to previous year.", True),
        ("Previous year figures are indicated within brackets.", True),
        ("Amounts shown in parentheses pertain to the previous financial year", True),
        ("Previous year's figures are given in brackets", True),
        ("Figures in brackets are negative.", False),
        ("Previous year figures have been regrouped.", False),
    ],
)
def test_states_prior_in_brackets(text: str, stated: bool) -> None:
    assert states_prior_in_brackets(docling([["Annual report", text]])) is stated, text


@pytest.mark.parametrize(
    ("header", "back"),
    [
        ("31.03.2026", "31.03.2025"),
        ("As at 31 March 2026", "As at 31 March 2025"),
        ("FY26", "FY25"),
        ("FY 2025-26", "FY 2024-25"),
        ("2025/26", "2024/25"),
        ("31.03.26", "31.03.25"),
        ("Subsidiary", "Subsidiary (previous year)"),
    ],
)
def test_year_back(header: str, back: str) -> None:
    assert year_back(header) == back


def _row(cells: dict[int, str], values: dict[int, float]) -> Row:
    return Row(cells.get(0, ""), cells, {j: (v, 2) for j, v in values.items()}, 0.0, False, [0])


_DEPOSITS = _row({0: "Deposits", 1: "82.95", 2: "30.82"}, {1: 82.95, 2: 30.82})


@pytest.mark.parametrize(
    ("rows", "folded"),
    [
        pytest.param(
            [_DEPOSITS, _row({1: "(177.33)", 2: "(-)"}, {1: -177.33})],
            [({0: "Deposits", 1: "82.95", 2: "30.82", 4: "(177.33)", 5: "(-)"}, {4: 177.33})],
            id="a bracket line under a value row is its previous year, positive",
        ),
        pytest.param(
            [_row({1: "(Audited)", 2: "(Audited)"}, {}), _row({1: "(5.00)"}, {1: -5.0})],
            [({1: "(Audited)", 2: "(Audited)"}, {}), ({1: "(5.00)"}, {1: -5.0})],
            id="under a row printing no value it stays a row",
        ),
        pytest.param(
            [_row({0: "Advances", 1: "5.39"}, {1: 5.39}), _row({1: "(1.00)", 2: "(2.00)"}, {})],
            [({0: "Advances", 1: "5.39"}, {1: 5.39}), ({1: "(1.00)", 2: "(2.00)"}, {})],
            id="in a column the row above leaves empty it stays a row",
        ),
        pytest.param(
            [_DEPOSITS, _row({1: "(1.00)", 2: "4.00"}, {1: -1.0, 2: 4.0})],
            [
                ({0: "Deposits", 1: "82.95", 2: "30.82"}, {}),
                ({1: "(1.00)", 2: "4.00"}, {1: -1.0, 2: 4.0}),
            ],
            id="a line with an unbracketed figure stays a row",
        ),
        pytest.param(
            [_DEPOSITS, _row({0: "Less: tax", 1: "(1.00)"}, {1: -1.0})],
            [({0: "Deposits", 1: "82.95", 2: "30.82"}, {}), ({0: "Less: tax"}, {1: -1.0})],
            id="a labelled bracket line stays a row",
        ),
    ],
)
def test_fold(rows: list[Row], folded: list[tuple[dict[int, str], dict[int, float]]]) -> None:
    fresh = [_row(dict(r.cells), {j: v for j, (v, _) in r.values.items()}) for r in rows]
    out = fold(fresh, 3)
    assert len(out) == len(folded), [r.cells for r in out]
    for row, (cells, values) in zip(out, folded, strict=True):
        assert all(row.cells.get(j) == t for j, t in cells.items()), row.cells
        assert all(row.values[j][0] == v for j, v in values.items()), row.values


def _cell(text: str, row: int, col: int, box: tuple[float, float, float, float]) -> Cell:
    return Cell(text, row, col, row + 1, col + 1, box)


_PRINTED = [  # each row's previous year printed in brackets on the line under it
    (55, 700, "Particulars"),
    (200, 700, "Subsidiary"),
    (260, 700, "Associate"),
    (55, 680, "Deposits"),
    (200, 680, "10.00"),
    (260, 680, "20.00"),
    (200, 668, "(5.00)"),
    (260, 668, "(6.00)"),
    (55, 650, "Advances"),
    (200, 650, "30.00"),
    (260, 650, "40.00"),
    (200, 638, "(7.00)"),
    (260, 638, "(8.00)"),
    (55, 620, "Total"),
    (200, 620, "40.00"),
    (260, 620, "60.00"),
    (200, 608, "(12.00)"),
    (260, 608, "(14.00)"),
]


def _cells() -> list[Cell]:
    out = [_cell("Particulars", 0, 0, (55, 85, 90, 95))]
    for r, baseline in enumerate((680, 650, 620), start=1):
        top = 792 - baseline - 8
        for c, (left, right) in enumerate([(55, 150), (195, 235), (255, 295)]):
            out.append(_cell("x", r, c, (left, top, right, top + 22)))
    return out


def test_with_the_note_previous_years_are_columns_whose_totals_add_up(tmp_path: Path) -> None:
    words = filed.read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED), [1])[1]
    table = read_table(1, (50, 80, 300, 190), _cells(), words, prior_in_brackets=True)
    assert table is not None
    assert [r.label for r in table.rows] == ["Deposits", "Advances", "Total"]
    total = table.rows[-1]
    assert total.values == {1: (40.0, 2), 2: (60.0, 2), 4: (12.0, 2), 5: (14.0, 2)}, total.values

    def years(row: Row, columns: set[int]) -> Row:
        return _row(row.cells, {j: v for j, (v, _) in row.values.items() if j in columns})

    for columns in ({1, 2}, {4, 5}):
        parts = [years(r, columns) for r in table.rows[:2]]
        assert adds_up(parts, years(total, columns)) is True, columns
    head, body = grid_rows(table, _cells())
    assert head == (
        (
            "Particulars",
            "Subsidiary",
            "Associate",
            "",
            "Subsidiary (previous year)",
            "Associate (previous year)",
        ),
    ), head
    assert body[0] == ("Deposits", "10.00", "20.00", "", "(5.00)", "(6.00)"), body


def test_without_the_note_brackets_stay_rows_of_their_own(tmp_path: Path) -> None:
    words = filed.read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED), [1])[1]
    table = read_table(1, (50, 80, 300, 190), _cells(), words)
    assert table is not None
    assert sum(1 for r in table.rows if not r.label) == 3, [r.label for r in table.rows]
    assert all(max(r.cells, default=0) <= 2 for r in table.rows)


def test_a_document_stating_the_note_reads_its_tables_with_it(tmp_path: Path) -> None:
    from cltrplusf.tables import read_items

    path = printed_pdf(tmp_path / "p.pdf", _PRINTED)
    grid = Grid(rows=(("Particulars", "Subsidiary", "Associate"),), box=(50, 600, 300, 710))
    for note, rows in (("Figures in brackets relate to previous year.", 3), ("A note.", 6)):
        [table] = read_items(path, docling([[grid, note]]))
        assert table is not None
        assert len(table.rows) == rows, (note, [r.cells for r in table.rows])
