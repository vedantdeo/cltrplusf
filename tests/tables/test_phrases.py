"""`tables.phrases`: pieces on one line bound as one value, as spans."""

from __future__ import annotations

import pytest

from cltrplusf.tables.model import Extent, Piece
from cltrplusf.tables.phrases import CODES, SYMBOLS, spans

_JOIN = 5.0


def _line(*pieces: tuple[str, float, float]) -> list[Piece]:
    return [Piece(text, (left, 0.0, right, 10.0)) for text, left, right in pieces]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param(_line(("6.08", 0, 20), ("years", 23, 45)), [(0, 45)], id="a figure and unit"),
        pytest.param(
            _line(("50", 0, 10), ("to", 13, 23), ("60 years", 26, 60)),
            [(0, 60)],
            id="a range of figures and its unit",
        ),
        pytest.param(
            _line(("1,780.90", 0, 40), ("- 3,415.25", 43, 90)), [(0, 90)], id="a range by a dash"
        ),
        pytest.param(
            _line(("3.90", 0, 20), ("to", 23, 33), ("6.78", 36, 56)), [(0, 56)], id="a range by to"
        ),
        pytest.param(_line(("March 31,", 0, 40), ("2025", 43, 63)), [(0, 63)], id="a date"),
        pytest.param(
            _line(("1st April, 2020", 0, 60), ("to", 63, 73), ("31st March, 2024", 76, 140)),
            [(0, 140)],
            id="a range of dates",
        ),
        pytest.param(
            _line(("1984-85", 0, 30), ("to", 33, 43), ("1985-86", 46, 76)),
            [(0, 76)],
            id="a range of financial years",
        ),
        pytest.param(
            _line(("₹", 0, 6), ("1,044", 60, 85)),
            [(0, 85)],
            id="a currency sign and its figure, far apart",
        ),
        pytest.param(
            _line(("U.S.$", 0, 20), ("1,008", 60, 85)),
            [(0, 85)],
            id="a currency sign of several characters and its figure",
        ),
        pytest.param(
            _line(("AUD", 0, 15), ("23", 60, 70)),
            [(0, 70)],
            id="a currency code and its figure",
        ),
        pytest.param(
            _line(
                ("Item", 0, 20),
                ("6.08", 40, 60),
                ("years", 63, 85),
                ("₹", 100, 106),
                ("9", 150, 155),
            ),
            [(40, 85), (100, 155)],
            id="two phrases on one line, left to right",
        ),
        pytest.param(
            _line(("2,573", 0, 25), ("100%", 26, 46)),
            [],
            id="two figures side by side are no phrase",
        ),
        pytest.param(
            _line(("Total", 0, 25), ("2025", 28, 48)), [], id="a word and a bare year are no phrase"
        ),
        pytest.param(
            _line(("1,234", 0, 25), ("-", 40, 44), ("567", 60, 75)),
            [],
            id="a range wider than a word space is no phrase",
        ),
        pytest.param(
            _line(("6.08", 0, 20), ("years", 40, 62)),
            [],
            id="a unit wider than a word space is not",
        ),
        pytest.param(
            _line(("₹", 0, 6), ("Nil", 20, 35), ("1,044", 60, 85)),
            [],
            id="a currency sign is bound only to the figure next after it",
        ),
    ],
)
def test_spans(line: list[Piece], expected: list[Extent]) -> None:
    found = spans(line, _JOIN)
    assert found == expected, found


@pytest.mark.parametrize("listed", [CODES, SYMBOLS], ids=["codes", "symbols"])
def test_currency_lists_stay_sorted_and_unique(listed: tuple[str, ...]) -> None:
    assert list(listed) == sorted(set(listed)), listed


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(_line(("₹", 0, 6), ("549.31", 12, 40)), id="a currency sign and its figure"),
        pytest.param(_line(("1", 0, 5), ("to", 8, 16), ("3", 19, 24)), id="a range"),
    ],
)
def test_a_bound_phrase_never_crosses_a_drawn_line(line: list[Piece]) -> None:
    middle = (line[0].box[2] + line[1].box[0]) / 2
    assert spans(line, _JOIN) and not spans(line, _JOIN, [middle])
