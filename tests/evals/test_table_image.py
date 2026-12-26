"""`scripts/table_image.py`: which stretch of a column cut the page draws as ink."""

from __future__ import annotations

import pytest
from table_image import inked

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
