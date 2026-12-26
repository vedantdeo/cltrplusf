"""`tables.rules`: the lines a page draws, as displayed: rules, the edges of shaded and boxed areas,
joined along a line, kept apart where they break; the shaded areas; curves and white left out; the
pieces of a leaning scan's line put at one x."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.pages import edges, joined, read_fills, read_rules, read_words
from cltrplusf.tables.model import Box, Piece, Rule
from cltrplusf.tables.read import read_table
from cltrplusf.tables.rules import fills_within, straightened, within
from cltrplusf.testing import printed_pdf


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        pytest.param((50, 100, 300, 101), [Rule(True, 100.5, 50, 300)], id="a thin horizontal"),
        pytest.param((80, 100, 81, 200), [Rule(False, 80.5, 100, 200)], id="a thin vertical"),
        pytest.param(
            (100, 150, 150, 190),
            [
                Rule(True, 150, 100, 150),
                Rule(True, 190, 100, 150),
                Rule(False, 100, 150, 190),
                Rule(False, 150, 150, 190),
            ],
            id="an area gives its four edges",
        ),
        pytest.param(
            (50, 100, 53, 101), [Rule(True, 100.5, 50, 53)], id="a short mark is kept until joined"
        ),
        pytest.param(
            (399, 209.7, 399, 212.4), [Rule(False, 399, 209.7, 212.4)], id="a short connector"
        ),
    ],
)
def test_edges(box: Box, expected: list[Rule]) -> None:
    assert edges(box) == expected


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        pytest.param(
            [Rule(True, 100, 50, 120), Rule(True, 100, 120, 200)],
            (Rule(True, 100, 50, 200),),
            id="pieces that touch join",
        ),
        pytest.param(
            [Rule(True, 100, 50, 120), Rule(True, 100, 130, 200)],
            (Rule(True, 100, 50, 120), Rule(True, 100, 130, 200)),
            id="a break stays apart",
        ),
        pytest.param(
            [Rule(True, 100, 50, 120), Rule(True, 100.6, 110, 200)],
            (Rule(True, 100, 50, 200),),
            id="a hair apart is one line",
        ),
        pytest.param(
            [Rule(False, 100, 50, 120), Rule(True, 100, 50, 120)],
            (Rule(True, 100, 50, 120), Rule(False, 100, 50, 120)),
            id="a vertical never joins a horizontal",
        ),
        pytest.param(
            [Rule(False, 357.38898, 240.2, 620.8), Rule(False, 357.38901, 212.6, 240.2)],
            (Rule(False, 357.38898, 212.6, 620.8),),
            id="pieces a float apart, the higher one sorted last, keep the earliest start",
        ),
        pytest.param(
            [
                Rule(False, 399, 170.9, 209.4),
                Rule(False, 399, 209.7, 212.4),
                Rule(False, 399, 212.7, 600),
            ],
            (Rule(False, 399, 170.9, 600),),
            id="a short connector bridges two pieces into one line",
        ),
        pytest.param(
            [Rule(True, 100, 50, 53)],
            (),
            id="a short piece on its own is a mark, dropped",
        ),
    ],
)
def test_joined(rules: list[Rule], expected: tuple[Rule, ...]) -> None:
    assert joined(rules) == expected


def test_within_keeps_the_rules_crossing_a_box_clipped_to_it() -> None:
    box = (50.0, 100.0, 300.0, 200.0)
    rules = [
        Rule(True, 150, 0, 400),  # across the box: clipped
        Rule(True, 250, 50, 300),  # below the box: out
        Rule(False, 120, 90, 210),  # through the box: clipped
        Rule(False, 20, 100, 200),  # left of the box: out
        Rule(True, 160, 0, 40),  # at the box's height but beside it: out
    ]
    assert within(rules, box) == (Rule(True, 150, 50, 300), Rule(False, 120, 100, 200))


def test_read_rules_finds_rules_and_area_edges_but_not_art_or_white(tmp_path: Path) -> None:
    drawn = [
        "0.5 w 50 700 m 300 700 l S",  # a rule
        "0.8 0.8 0.9 rg 100 600 50 40 re f",  # a shaded area
        "1 1 1 rg 200 600 50 40 re f",  # white: nothing seen
        "1 1 1 rg 0 0 0 RG 300 500 40 20 re B",  # white inside a drawn box: its edges seen
        "0.8 0.9 1 rg 400 600 50 10 re 400 570 50 10 re f",  # two bands in one path, apart
        "50 400 m 100 450 150 450 200 400 c S",  # a curve: art
    ]
    path = printed_pdf(tmp_path / "r.pdf", [(50.0, 710.0, "Particulars")], drawn=drawn)
    found = read_rules(path, [1])[1]
    horizontal = sorted((round(r.at), round(r.start), round(r.end)) for r in found if r.horizontal)
    vertical = sorted(
        (round(r.at), round(r.start), round(r.end)) for r in found if not r.horizontal
    )
    assert horizontal == [
        (92, 50, 300),
        (152, 100, 150),
        (182, 400, 450),
        (192, 100, 150),
        (192, 400, 450),
        (212, 400, 450),
        (222, 400, 450),
        (272, 300, 340),  # a stroked box at its drawn edges
        (292, 300, 340),
    ], found
    assert vertical == [
        (100, 152, 192),
        (150, 152, 192),
        (300, 272, 292),
        (340, 272, 292),
        (400, 182, 192),
        (400, 212, 222),
        (450, 182, 192),
        (450, 212, 222),
    ], found


def test_read_fills_finds_shaded_areas_but_not_rules_outlines_art_or_white(tmp_path: Path) -> None:
    drawn = [
        "0.8 0.8 0.9 rg 100 600 50 40 re f",  # a shaded area
        "0.8 0.9 1 rg 400 600 50 10 re 400 570 50 10 re f",  # two bands in one path
        "0.5 w 50 700 m 300 700 l S",  # a rule: no fill
        "0.8 0.8 0.9 rg 50 650 200 2 re f",  # a filled rule, too thin to shade
        "1 1 1 rg 200 600 50 40 re f",  # white
        "1 1 1 rg 0 0 0 RG 300 500 40 20 re B",  # white inside a drawn box: an outline
        "0.8 0.8 0.9 rg 50 400 m 100 450 150 450 200 400 c f",  # a curve: art
    ]
    path = printed_pdf(tmp_path / "f.pdf", [(50.0, 710.0, "Particulars")], drawn=drawn)
    found = sorted(tuple(round(v) for v in f) for f in read_fills(path, [1])[1])
    assert found == [(100, 152, 150, 192), (400, 182, 450, 192), (400, 212, 450, 222)], found


@pytest.mark.parametrize(
    ("fill", "expected"),
    [
        pytest.param((60, 110, 120, 130), (60, 110, 120, 130), id="inside the box: kept whole"),
        pytest.param((0, 0, 400, 300), (50, 100, 300, 200), id="behind the box: clipped to it"),
        pytest.param((0, 110, 40, 130), None, id="beside the box: out"),
        pytest.param((60, 250, 120, 280), None, id="below the box: out"),
    ],
)
def test_fills_within(fill: Box, expected: Box | None) -> None:
    found = fills_within([fill], (50.0, 100.0, 300.0, 200.0))
    assert found == ((expected,) if expected else ()), found


def test_a_table_keeps_the_rules_and_shading_drawn_across_its_box(tmp_path: Path) -> None:
    printed = [
        (55.0, 700.0, "Particulars"),
        (200.0, 700.0, "2025"),
        (55.0, 680.0, "Revenue"),
        (195.0, 680.0, "1,000"),
    ]
    drawn = [
        "0.5 w 50 690 m 250 690 l S",  # under the header
        "0.5 w 50 300 m 250 300 l S",  # far below
        "0.8 0.8 0.9 rg 50 692 200 16 re f",  # the header shaded
        "0.8 0.8 0.9 rg 50 200 200 16 re f",  # far below
    ]
    path = printed_pdf(tmp_path / "t.pdf", printed, drawn=drawn)
    words = read_words(path, [1])[1]
    table = read_table(
        1,
        (45.0, 80.0, 260.0, 120.0),
        [],
        words,
        rules=read_rules(path, [1])[1],
        fills=read_fills(path, [1])[1],
    )
    assert table is not None
    horizontal = [(round(r.at), round(r.start), round(r.end)) for r in table.rules if r.horizontal]
    assert horizontal == [(84, 50, 250), (100, 50, 250), (102, 50, 250)], horizontal  # band edges
    assert [tuple(round(v) for v in f) for f in table.fills] == [(50, 84, 250, 100)], table.fills


def _piece(text: str, left: float, right: float, top: float) -> Piece:
    return Piece(text, (left, top, right, top + 10), False)


# Characters 5 points wide, so a column is at least 7.5 points.
_LINES = [
    [_piece("Revenue", 10, 45, 100), _piece("1,234", 70, 95, 100), _piece("5,678", 110, 135, 100)],
    [_piece("Expense", 10, 45, 200), _piece("2,345", 70, 95, 200), _piece("6,789", 110, 135, 200)],
]


def _down(*pieces: tuple[float, float, float]) -> list[Rule]:
    return [Rule(False, at, start, end) for at, start, end in pieces]


@pytest.mark.parametrize(
    ("rules", "printed", "at"),
    [
        pytest.param(
            _down((104, 90, 130), (102, 131, 170), (100, 171, 215)),
            [],
            {102.0},
            id="a line leaning over three pieces is one, at its middle",
        ),
        pytest.param(
            _down((100, 90, 150), (109, 151, 215)), [], {100.0, 109.0}, id="lines a column apart"
        ),
        pytest.param(
            _down((100, 90, 215), (103, 90, 215)), [], {100.0, 103.0}, id="lines side by side"
        ),
        pytest.param(
            _down((99, 90, 150), (105, 151, 215)),
            [_piece("-", 100, 104, 150)],
            {99.0, 105.0},
            id="lines with a dash printed between",
        ),
        pytest.param(
            _down((100, 90, 150), (104, 151, 215)),
            [_piece("(9,999)", 70, 103, 160)],
            {103.0},
            id="a figure reaching past the middle keeps its last digit",
        ),
        pytest.param(
            _down((100, 90, 150), (100.6, 151, 215)),
            [],
            {100.0, 100.6},
            id="pieces already along one x are left as drawn",
        ),
        pytest.param([], [], set(), id="a table drawing none"),
    ],
)
def test_the_pieces_of_a_leaning_line_are_put_at_one_x(
    rules: list[Rule], printed: list[Piece], at: set[float]
) -> None:
    found = straightened(rules, [*_LINES, printed])
    assert {r.at for r in found} == at, found
    assert sorted((r.start, r.end) for r in found) == sorted((r.start, r.end) for r in rules)


def test_row_lines_and_a_table_with_no_words_are_left_alone() -> None:
    rows = [Rule(True, 100.0, 10, 200), Rule(True, 102.0, 210, 300)]
    leaning = _down((100, 90, 150), (102, 151, 215))
    assert straightened([*rows, *leaning], _LINES)[:2] == tuple(rows)
    assert straightened(leaning, []) == tuple(leaning)


def test_every_table_is_read_from_its_straightened_lines() -> None:
    words = [(p.text, p.box, True) for line in _LINES for p in line]
    leaning = _down((104, 90, 130), (102, 131, 170), (100, 171, 215))
    table = read_table(1, (5, 90, 140, 215), [], words, rules=leaning)
    assert table is not None
    assert {r.at for r in table.rules} == {102.0}
    assert sum(100 <= right <= 104 for _, right in table.columns) == 1, table.columns
