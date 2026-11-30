"""`evals/gold.py`: gold grids kept in one canonical order, and a reading's grid scored against
them: GriTS adjusted for financial tables, and the unit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from gold import (
    GOLD,
    Chain,
    Gold,
    adjusted,
    adjusted_reward,
    read_chains,
    read_gold,
    unit_score,
    write_gold,
)

from cltrplusf.tables.model import Grid, GridCell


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


def _grid(rows: list[list[str]], header: int = 2) -> Grid:
    return Grid(
        tuple(GridCell(r, c, t) for r, row in enumerate(rows) for c, t in enumerate(row)), header
    )


_HEAD = [["", "2025", "2025"], ["Particulars", "A", "B"]]
_BODY = [["Revenue", "1,000", "900"], ["Cost", "(400)", "350"]]


def _spanned() -> Grid:
    """The same table with "2025" printed once over both its columns."""
    cells = list(_grid([["", "2025"], *_HEAD[1:], *_BODY]).cells)
    cells[1] = GridCell(0, 1, "2025", 1, 2)
    return Grid(tuple(cells), 2)


@pytest.mark.parametrize(
    ("read", "expected"),
    [
        pytest.param(_grid(_HEAD + _BODY), 1.0, id="the same table"),
        pytest.param(_spanned(), 1.0, id="a heading printed once over its span"),
        pytest.param(
            _grid([["", "2025", ""], *_HEAD[1:], *_BODY]),
            0.888889,
            id="a heading over one of its two columns loses that column's label",
        ),
        pytest.param(_grid([[*r, ""] for r in _HEAD + _BODY]), 1.0, id="an empty column is layout"),
        pytest.param(_grid(_HEAD + [["", "", ""]] + _BODY), 1.0, id="an empty row is layout"),
        pytest.param(
            _grid(_HEAD + [["Revenue", "100", "900"], _BODY[1]]),
            0.888889,
            id="a misread figure costs its whole cell",
        ),
    ],
)
def test_adjusted(read: Grid, expected: float) -> None:
    assert round(adjusted(_grid(_HEAD + _BODY), read), 6) == expected, read


def test_the_gold_file_is_written_in_one_canonical_order(tmp_path: Path) -> None:
    path = tmp_path / "grids.json"
    later = Gold("b.pdf", 2, 0, "tune", Grid((GridCell(1, 0, "x"), GridCell(0, 1, "y")), 1))
    first = Gold("a.pdf", 9, 1, "holdout", Grid((), 0))
    write_gold([later, first], path)
    body = json.loads(path.read_text())
    assert [t["name"] for t in body["tables"]] == ["a.pdf", "b.pdf"]
    assert [(c["row"], c["col"]) for c in body["tables"][1]["cells"]] == [(0, 1), (1, 0)]
    assert list(body["tables"][1]["cells"][0]) == ["row", "col", "rows", "cols", "text"]
    assert read_gold(path) == [
        first,
        Gold("b.pdf", 2, 0, "tune", Grid((GridCell(0, 1, "y"), GridCell(1, 0, "x")), 1)),
    ]


def test_the_gold_file_on_disk_is_in_canonical_order(tmp_path: Path) -> None:
    if not GOLD.exists():
        pytest.skip("no gold grids yet")
    copy = tmp_path / "grids.json"
    write_gold(read_gold(GOLD), copy, read_chains(GOLD))
    assert copy.read_text() == GOLD.read_text(), "grids.json is not in canonical order"


def test_chains_are_written_by_their_first_table_and_kept_when_none_are_given(
    tmp_path: Path,
) -> None:
    path = tmp_path / "grids.json"
    golds = [Gold(n, p, t, "tune", Grid((GridCell(0, 0, "x"),), 1)) for n, p, t in _CHAINED]
    later, first = Chain("tune", (_CHAINED[2], _CHAINED[3])), Chain("tune", tuple(_CHAINED[:2]))
    write_gold(golds, path, [later, first])
    assert read_chains(path) == [first, later]
    write_gold(golds, path)  # a writer given no chains keeps the file's
    assert read_chains(path) == [first, later]
    write_gold(golds, path, [])
    assert "chains" not in json.loads(path.read_text())


_CHAINED = [("a.pdf", 3, 0), ("a.pdf", 3, 1), ("b.pdf", 7, 0), ("b.pdf", 8, 0)]


def test_chains_on_disk_read_gold_tables_of_their_split_top_to_bottom() -> None:
    if not GOLD.exists():
        pytest.skip("no gold grids yet")
    split = {g.key: g.split for g in read_gold(GOLD)}
    for chain in read_chains(GOLD):
        assert len(chain.keys) >= 2, chain
        assert all(split.get(k) == chain.split for k in chain.keys), chain
        assert list(chain.keys) == sorted(chain.keys, key=lambda k: (k[0], k[1], k[2])), chain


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
    gold = Gold("a.pdf", 1, 0, "tune", Grid((GridCell(0, 0, "x"),), 1, "(₹ in crore)"))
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
