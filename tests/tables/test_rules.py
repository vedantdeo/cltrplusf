"""`tables.rules`: the lines a page draws, as displayed: rules, the edges of shaded and boxed areas,
joined along a line, kept apart where they break; curves and white fills left out."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.tables.model import Box, Rule
from cltrplusf.tables.rules import edges, joined, read_rules, within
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
        pytest.param((50, 100, 53, 101), [], id="a mark too short to be a rule"),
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


def test_a_table_keeps_the_rules_drawn_across_its_box(tmp_path: Path) -> None:
    from cltrplusf import filed
    from cltrplusf.tables import read_table

    printed = [
        (55.0, 700.0, "Particulars"),
        (200.0, 700.0, "2025"),
        (55.0, 680.0, "Revenue"),
        (195.0, 680.0, "1,000"),
    ]
    drawn = [
        "0.5 w 50 690 m 250 690 l S",
        "0.5 w 50 300 m 250 300 l S",
    ]  # under the header; far below
    path = printed_pdf(tmp_path / "t.pdf", printed, drawn=drawn)
    words = filed.read_words(path, [1])[1]
    table = read_table(1, (45.0, 80.0, 260.0, 120.0), [], words, rules=read_rules(path, [1])[1])
    assert table is not None
    assert [(round(r.at), round(r.start), round(r.end)) for r in table.rules] == [(102, 50, 250)]
