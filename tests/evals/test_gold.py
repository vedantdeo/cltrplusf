"""`evals/gold.py`: gold grids kept in one canonical order, a reading turned into cells as
printed, and the adjusted GriTS content score."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from gold import (
    GOLD,
    Gold,
    GoldCell,
    adjusted,
    adjusted_reward,
    as_cells,
    read_gold,
    reading_cells,
    unit_score,
    write_gold,
)
from grits import Cell

from cltrplusf import filed
from cltrplusf.tables import read_table
from cltrplusf.tables.model import Cell as DoclingCell
from cltrplusf.testing import printed_pdf


@pytest.mark.parametrize(
    ("a", "b", "reward"),
    [
        pytest.param("1.12", "112", 0.0, id="a figure misread scores nothing"),
        pytest.param("(400)", "400", 0.0, id="a sign lost scores nothing"),
        pytest.param("(2.8)", "-2.8", 1.0, id="brackets and a minus are one sign"),
        pytest.param("2 ,121.80", "2,121.80", 1.0, id="a spaced thousands separator"),
        pytest.param("Cash – in hand", "Cash - in hand", 1.0, id="one dash"),
        pytest.param("Note  5", "Note 5", 1.0, id="spaces collapsed"),
        pytest.param("Revenue 2", "Revenue", 0.0, id="a figure on one side only"),
        pytest.param("Revenue", "Revenues", 0.9333333333333333, id="words by LCS"),
    ],
)
def test_adjusted_reward(a: str, b: str, reward: float) -> None:
    assert adjusted_reward(a, b) == pytest.approx(reward), (a, b)


def _cells(rows: list[list[str]]) -> list[Cell]:
    out: list[Cell] = []
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            out.append({"row_nums": [r], "column_nums": [c], "cell_text": text})
    return out


_HEAD = [["", "2025", "2025"], ["Particulars", "A", "B"]]
_BODY = [["Revenue", "1,000", "900"], ["Cost", "(400)", "350"]]


def _spanned() -> list[Cell]:
    """The same table with "2025" printed once over both its columns."""
    cells = _cells([["", "2025"], *_HEAD[1:], *_BODY])
    cells[1] = {"row_nums": [0], "column_nums": [1, 2], "cell_text": "2025"}
    return cells


@pytest.mark.parametrize(
    ("pred", "pred_header", "expected"),
    [
        pytest.param(_cells(_HEAD + _BODY), 2, 1.0, id="the same table"),
        pytest.param(_spanned(), 2, 1.0, id="a heading printed once over its span"),
        pytest.param(
            _cells([["", "2025", ""], *_HEAD[1:], *_BODY]),
            2,
            0.888889,
            id="a heading over one of its two columns loses that column's label",
        ),
        pytest.param(
            _cells([[*r, ""] for r in _HEAD + _BODY]), 2, 1.0, id="an empty column is layout"
        ),
        pytest.param(_cells(_HEAD + [["", "", ""]] + _BODY), 2, 1.0, id="an empty row is layout"),
        pytest.param(
            _cells(_HEAD + [["Revenue", "100", "900"], _BODY[1]]),
            2,
            0.888889,
            id="a misread figure costs its whole cell",
        ),
    ],
)
def test_adjusted(pred: list[Cell], pred_header: int, expected: float) -> None:
    got = adjusted(_cells(_HEAD + _BODY), 2, pred, pred_header)
    assert round(got, 6) == expected, pred


_PRIOR = [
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


def test_previous_years_folded_into_columns_are_scored_as_printed(tmp_path: Path) -> None:
    words = filed.read_words(printed_pdf(tmp_path / "p.pdf", _PRIOR), [1])[1]
    cells = [DoclingCell("Particulars", 0, 0, 1, 1, (55, 85, 90, 95))]
    table = read_table(1, (50, 80, 300, 170), cells, words, prior_in_brackets=True)
    assert table is not None
    got, header = reading_cells(table)
    rows: dict[int, list[str]] = {}
    for c in got:
        rows.setdefault(c["row_nums"][0], []).append(c["cell_text"])
    assert header == 1
    assert list(rows.values()) == [
        ["Particulars", "Subsidiary", "Associate"],
        ["Deposits", "10.00", "20.00"],
        ["", "(5.00)", "(6.00)"],
        ["Total", "30.00", "40.00"],
        ["", "(7.00)", "(8.00)"],
    ], rows


@pytest.mark.parametrize(
    ("rows", "header", "spans"),
    [
        pytest.param(
            [["", "2025", "2025"], ["x", "1", "1"]],
            1,
            [[0], [1, 2], [0], [1], [2]],
            id="a heading repeated is one span",
        ),
        pytest.param(
            [["", "2025", "2025"], ["x", "1", "1"]],
            0,
            [[0], [1], [2], [0], [1], [2]],
            id="body cells never merge",
        ),
        pytest.param([["", "", "A"]], 1, [[0], [1], [2]], id="empty header cells stay apart"),
    ],
)
def test_as_cells(rows: list[list[str]], header: int, spans: list[list[int]]) -> None:
    assert [c["column_nums"] for c in as_cells(rows, header)] == spans


def test_the_gold_file_is_written_in_one_canonical_order(tmp_path: Path) -> None:
    path = tmp_path / "grids.json"
    later = Gold("b.pdf", 2, 0, "tune", 1, (GoldCell(1, 0, "x"), GoldCell(0, 1, "y")))
    first = Gold("a.pdf", 9, 1, "holdout", 0, ())
    write_gold([later, first], path)
    body = json.loads(path.read_text())
    assert [t["name"] for t in body["tables"]] == ["a.pdf", "b.pdf"]
    assert [(c["row"], c["col"]) for c in body["tables"][1]["cells"]] == [(0, 1), (1, 0)]
    assert list(body["tables"][1]["cells"][0]) == ["row", "col", "rows", "cols", "text"]
    assert read_gold(path) == [
        first,
        Gold("b.pdf", 2, 0, "tune", 1, (GoldCell(0, 1, "y"), GoldCell(1, 0, "x"))),
    ]


def test_the_gold_file_on_disk_is_in_canonical_order(tmp_path: Path) -> None:
    if not GOLD.exists():
        pytest.skip("no gold grids yet")
    copy = tmp_path / "grids.json"
    write_gold(read_gold(GOLD), copy)
    assert copy.read_text() == GOLD.read_text(), "grids.json is not in canonical order"


@pytest.mark.parametrize(
    ("true", "read", "expected"),
    [
        pytest.param("(₹ in crore)", "(₹ in crore)", 1.0, id="the unit as printed"),
        pytest.param("(₹ in crore)", "(₹  in crore)", 1.0, id="spacing aside"),
        pytest.param("(₹ in crore)", "(₹ in lakh)", 0.0, id="another unit"),
        pytest.param("(₹ in crore)", "", 0.0, id="no unit read"),
        pytest.param("", "(₹ in crore)", None, id="a table stating none is not scored"),
    ],
)
def test_unit_score(true: str, read: str, expected: float | None) -> None:
    assert unit_score(true, read) == expected


def test_a_tables_unit_is_kept_in_its_place(tmp_path: Path) -> None:
    path = tmp_path / "grids.json"
    gold = Gold("a.pdf", 1, 0, "tune", 1, (GoldCell(0, 0, "x"),), "(₹ in crore)")
    write_gold([gold], path)
    assert list(json.loads(path.read_text())["tables"][0]) == [
        "name",
        "page",
        "table",
        "split",
        "header",
        "unit",
        "cells",
    ]
    assert read_gold(path) == [gold]
