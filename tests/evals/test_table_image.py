"""`scripts/table_image.py`: which stretch of a column cut the page draws as ink, and which page
of the reader's copy a table was read on."""

from __future__ import annotations

from pathlib import Path

import pytest
import table_image
from samples import Inputs
from table_image import inked, read_on

from cltrplusf import preparse
from cltrplusf.geometry import Word
from cltrplusf.tables.model import Extent, Rule


@pytest.mark.parametrize(
    ("drawn", "expected"),
    [
        pytest.param([Rule(False, 100.0, 50.0, 90.0)], [(50.0, 90.0)], id="a line on the cut"),
        pytest.param(
            [Rule(False, 102.5, 50.0, 90.0)], [(50.0, 90.0)], id="one of a pair beside it"
        ),
        pytest.param([Rule(False, 104.0, 50.0, 90.0)], [], id="a line too far away is not its ink"),
        pytest.param(
            [Rule(False, 100.0, 120.0, 150.0), Rule(False, 100.0, 50.0, 90.0)],
            [(50.0, 90.0), (120.0, 150.0)],
            id="stretches top to bottom",
        ),
    ],
)
def test_inked(drawn: list[Rule], expected: list[Extent]) -> None:
    assert inked(100.0, drawn) == expected


@pytest.mark.parametrize(
    ("words", "page"),
    [
        pytest.param((("Sales", (1.0, 1.0, 2.0, 2.0), True),), 1, id="read on the page itself"),
        pytest.param((("Revenue", (1.0, 1.0, 2.0, 2.0), True),), 3, id="read on its twin"),
    ],
)
def test_read_on_finds_the_copy_whose_words_a_table_was_read_from(
    monkeypatch: pytest.MonkeyPatch, words: tuple[Word, ...], page: int
) -> None:
    monkeypatch.setattr(preparse, "printed_pages", lambda p: {3: 1})
    on_page: dict[int, list[Word]] = {
        1: [("Sales", (1.0, 1.0, 2.0, 2.0), True)],
        3: [("Revenue", (1.0, 1.0, 2.0, 2.0), True)],
    }
    monkeypatch.setattr(table_image, "read_words", lambda p, pages: {n: on_page[n] for n in pages})
    inputs = Inputs(("r.pdf", 1, 0), (0.0, 0.0, 9.0, 9.0), (), words, (), False)
    assert read_on(inputs, Path("r.pdf")) == page
