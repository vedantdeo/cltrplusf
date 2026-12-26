"""`evals/gold.py`: gold grids kept in one canonical order, and a reading's grid scored against
them: GriTS adjusted for financial tables, and the unit."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from gold import (
    GOLD,
    Chain,
    Gold,
    Outside,
    adjusted,
    adjusted_reward,
    notes_score,
    read_chains,
    read_gold,
    read_no_tables,
    score,
    title_score,
    unit_score,
    write_gold,
)

from cltrplusf.tables.model import Grid, GridCell, Note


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
        pytest.param("Discount Rate<sup>(1)</sup>", "Discount Rate", 1.0, id="a raised mark aside"),
        pytest.param("2,07,374<sup>(1)(2)</sup>", "2,07,374", 1.0, id="a mark is not a figure"),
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
    write_gold(read_gold(GOLD), copy, read_chains(GOLD), read_no_tables(GOLD))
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


def test_boxes_holding_no_table_are_written_by_key_and_kept_when_none_are_given(
    tmp_path: Path,
) -> None:
    path = tmp_path / "grids.json"
    later, first = (Gold(n, 4, 1, "tune", Grid((), 0)) for n in ("b.pdf", "a.pdf"))
    write_gold([], path, no_tables=[later, first])
    assert read_no_tables(path) == [first, later]
    assert read_gold(path) == []
    write_gold([], path)  # a writer given none keeps the file's
    assert read_no_tables(path) == [first, later]
    write_gold([], path, no_tables=[])
    assert "no_tables" not in json.loads(path.read_text())


def test_a_table_continued_over_pages_keeps_its_later_boxes(tmp_path: Path) -> None:
    path = tmp_path / "grids.json"
    grid = Grid((GridCell(0, 0, "x"),), 1)
    gold = Gold("a.pdf", 3, 1, "tune", grid, continued=((4, 0), (5, 0)))
    write_gold([gold, Gold("b.pdf", 1, 0, "tune", grid)], path)
    first, plain = json.loads(path.read_text())["tables"]
    assert first["continued"] == [{"page": 4, "table": 0}, {"page": 5, "table": 0}]
    assert "continued" not in plain
    assert read_gold(path)[0] == gold
    assert gold.keys == (("a.pdf", 3, 1), ("a.pdf", 4, 0), ("a.pdf", 5, 0))


def test_every_box_on_disk_is_labelled_once() -> None:
    boxes = [k for g in [*read_gold(), *read_no_tables()] for k in g.keys]
    twice = {k for k in boxes if boxes.count(k) > 1}
    assert not twice, twice


def test_continued_boxes_on_disk_are_later_on_the_page_or_on_the_next() -> None:
    for gold in read_gold():
        boxes = [(gold.page, gold.table), *gold.continued]
        for (page, table), (later, k) in zip(boxes, boxes[1:], strict=False):
            assert later == page + 1 or (later == page and k > table), gold.keys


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
        "title",
        "header",
        "unit",
        "notes",
        "cells",
    ]
    assert read_gold(path) == [gold]


def test_a_nested_table_names_the_cell_it_prints_in(tmp_path: Path) -> None:
    path = tmp_path / "grids.json"
    grid = Grid((GridCell(0, 0, "x"),), 0)
    golds = [Gold("a.pdf", 1, 0, "tune", grid), Gold("a.pdf", 1, 1, "tune", grid, (0, 2, 3))]
    write_gold(golds, path)
    outer, inner = json.loads(path.read_text())["tables"]
    assert "inside" not in outer and inner["inside"] == {"table": 0, "row": 2, "col": 3}, inner
    assert read_gold(path) == golds


def test_nested_tables_on_disk_name_a_cell_of_a_gold_table() -> None:
    if not GOLD.exists():
        pytest.skip("no gold file")
    golds = {g.key: g for g in read_gold(GOLD)}
    for gold in golds.values():
        if gold.inside is not None:
            table, row, col = gold.inside
            outer = golds[(gold.name, gold.page, table)]
            assert (row, col) in {(c.row, c.col) for c in outer.grid.cells}, gold.key
            assert outer.split == gold.split, gold.key


def test_a_tables_title_and_notes_are_written_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "grids.json"
    notes = (Note("(1)", "Not adjusted for bonus issue"), Note("*", "Less than ₹50,000"))
    grid = Grid((GridCell(0, 0, "Rate<sup>(1)</sup>"),), 1, "", "16 Borrowings", notes)
    write_gold([Gold("a.pdf", 1, 0, "tune", grid)], path)
    table = json.loads(path.read_text())["tables"][0]
    assert table["notes"] == [
        {"mark": "(1)", "text": "Not adjusted for bonus issue"},
        {"mark": "*", "text": "Less than ₹50,000"},
    ], table
    assert read_gold(path) == [Gold("a.pdf", 1, 0, "tune", grid)]


@pytest.mark.parametrize(
    ("true", "read", "expected"),
    [
        pytest.param("16 Borrowings", "16 Borrowings", 1.0, id="the title as printed"),
        pytest.param("16  Borrowings", "16 Borrowings", 1.0, id="spacing aside"),
        pytest.param("16 Borrowings", "Borrowings", 20 / 23, id="close: by LCS"),
        pytest.param("16 Borrowings", "", 0.0, id="no title read"),
        pytest.param("", "16 Borrowings", 0.0, id="a title read on a table printing none"),
        pytest.param("", "", 1.0, id="none read on a table printing none"),
    ],
)
def test_title_score(true: str, read: str, expected: float) -> None:
    assert title_score(true, read) == expected


def _marked(*texts: str, notes: tuple[Note, ...] = ()) -> Grid:
    return Grid(tuple(GridCell(r, 0, t) for r, t in enumerate(texts)), 0, notes=notes)


_N1 = Note("(1)", "Not adjusted for bonus issue")
_N2 = Note("(2)", "Amount unclaimed")


@pytest.mark.parametrize(
    ("true", "read", "expected"),
    [
        pytest.param(
            _marked("Rate<sup>(1)</sup>", notes=(_N1,)),
            _marked("Rate<sup>(1)</sup>", notes=(_N1,)),
            1.0,
            id="marks and notes read",
        ),
        pytest.param(
            _marked("Rate<sup>(1)</sup>", notes=(_N1,)),
            _marked("Rate", notes=(_N1,)),
            0.5,
            id="the mark lost, its note read",
        ),
        pytest.param(
            _marked("Rate<sup>(1)</sup>", notes=(_N1,)),
            _marked("Rate<sup>(1)</sup>"),
            0.5,
            id="the note lost, its mark read",
        ),
        pytest.param(
            _marked("Rate<sup>(1)</sup>"),
            _marked("Cost<sup>(1)</sup>"),
            0.0,
            id="a mark in another cell",
        ),
        pytest.param(
            _marked("Rate<sup>(1)</sup>", "Cost<sup>(2)</sup>"),
            _marked("Rate<sup>(1)</sup>", "Cost"),
            2 / 3,
            id="one mark of two",
        ),
        pytest.param(
            _marked("Rate", notes=(_N1, _N2)),
            _marked("Rate", notes=(_N2, _N1)),
            1.0,
            id="notes matched by mark, in any order",
        ),
        pytest.param(
            _marked("Rate", notes=(_N1,)),
            _marked("Rate", notes=(Note("(2)", _N1.text),)),
            0.0,
            id="a note under another mark",
        ),
        pytest.param(
            _marked("Rate", notes=(_N1,)),
            _marked("Rate", notes=(_N1, _N2)),
            2 / 3,
            id="an extra note read costs precision",
        ),
        pytest.param(
            _marked("Rate", notes=(_N1, _N1)),
            _marked("Rate", notes=(_N1,)),
            2 / 3,
            id="a note read once counts once",
        ),
        pytest.param(
            _marked("Rate", notes=(_N1,)),
            _marked("Rate", notes=(Note("(1)", "xyz"), _N1)),
            2 / 3,
            id="of two notes under a mark, the closer",
        ),
        pytest.param(
            _marked("Rate<sup>¹</sup>"), _marked("Rate<sup>1</sup>"), 1.0, id="a mark's form aside"
        ),
        pytest.param(
            _marked("Rate"),
            _marked("Rate<sup>(1)</sup>", notes=(_N1,)),
            None,
            id="a table with no mark or note is not scored",
        ),
    ],
)
def test_notes_score(true: Grid, read: Grid, expected: float | None) -> None:
    got = notes_score(true, read)
    assert got == pytest.approx(expected) if expected is not None else got is None, got


def test_score_carries_title_and_notes_apart_from_content() -> None:
    true = Grid((GridCell(0, 0, "Rate<sup>(1)</sup>"),), 0, "", "Assumptions", (_N1,))
    read = Grid((GridCell(0, 0, "Rate"),), 0)
    got = score(true, read)
    assert (got.adjusted, got.title, got.notes) == (1.0, 0.0, 0.0), got


@pytest.mark.parametrize(
    ("outside", "written"),
    [
        pytest.param(Outside(1, 2), {"title": 1, "unit": 2}, id="both printed outside the box"),
        pytest.param(Outside(unit=2), {"unit": 2}, id="only the unit"),
        pytest.param(Outside(), None, id="neither, so nothing written"),
    ],
)
def test_where_a_title_and_unit_print_outside_the_box_is_kept(
    tmp_path: Path, outside: Outside, written: dict[str, int] | None
) -> None:
    path = tmp_path / "grids.json"
    grid = Grid((GridCell(0, 0, "x"),), 1, "(₹ in crore)", "Investments")
    gold = Gold("a.pdf", 2, 0, "tune", grid, outside=outside)
    write_gold([gold], path)
    assert json.loads(path.read_text())["tables"][0].get("outside") == written
    assert read_gold(path) == [gold]


@pytest.mark.parametrize(
    ("box", "written"),
    [
        pytest.param(
            (40.0, 70.5, 551.0, 446.0),
            {"left": 40.0, "top": 70.5, "right": 551.0, "bottom": 446.0},
            id="a box of its own",
        ),
        pytest.param(None, None, id="Docling's box, so nothing written"),
    ],
)
def test_a_tables_own_box_is_kept(
    tmp_path: Path, box: tuple[float, float, float, float] | None, written: dict[str, float] | None
) -> None:
    path = tmp_path / "grids.json"
    gold = Gold("a.pdf", 2, 1, "tune", Grid((GridCell(0, 0, "x"),), 1), box=box)
    write_gold([gold], path)
    assert json.loads(path.read_text())["tables"][0].get("box") == written
    assert read_gold(path) == [gold]


@pytest.mark.parametrize(
    ("hold", "written"),
    [
        pytest.param(
            (("words", "OCR misspellings"), ("marks", "icons")),
            {"marks": "icons", "words": "OCR misspellings"},
            id="held out of checks, each with why, by check",
        ),
        pytest.param((), None, id="none, so nothing written"),
    ],
)
def test_a_tables_hold_is_kept(
    tmp_path: Path, hold: tuple[tuple[str, str], ...], written: dict[str, str] | None
) -> None:
    path = tmp_path / "grids.json"
    gold = Gold("a.pdf", 2, 1, "tune", Grid((GridCell(0, 0, "x"),), 1), hold=hold)
    write_gold([gold], path)
    held = json.loads(path.read_text())["tables"][0].get("hold")
    assert held == written and list(held or ()) == sorted(held or ()), held
    assert read_gold(path) == [replace(gold, hold=tuple(sorted(hold)))]


def test_a_box_on_disk_is_a_box() -> None:
    for g in read_gold():
        if g.box:
            left, top, right, bottom = g.box
            assert 0 <= left < right and 0 <= top < bottom, (g.key, g.box)


def test_what_prints_outside_a_box_on_disk_is_stated_and_on_its_page_or_before() -> None:
    for g in read_gold():
        for text, page in ((g.grid.title, g.outside.title), (g.grid.unit, g.outside.unit)):
            if page is not None:
                assert text and 1 <= page <= g.page, (g.key, text, page)
