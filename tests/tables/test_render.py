"""`tables.render`: a read table as a `Grid` laid out as printed."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf import filed
from cltrplusf.tables import read_table
from cltrplusf.tables.model import Cell
from cltrplusf.tables.render import as_cells, grid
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
    words = filed.read_words(printed_pdf(tmp_path / "p.pdf", _PRIOR), [1])[1]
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
