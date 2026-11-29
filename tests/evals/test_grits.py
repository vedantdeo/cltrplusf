"""`evals/grits.py` against the original GriTS: the expected scores below are what Microsoft's
`src/grits.py` (commit ef21069) gives for the same grids."""

from __future__ import annotations

import numpy as np
import pytest
from grits import Cell, cells_to_grid, cells_to_relspan_grid, grits_con, grits_top

Row = list[tuple[str, int, int]]  # each cell's text, rows spanned, columns spanned


def _cells(rows: list[Row]) -> list[Cell]:
    """Cells placed left to right, each skipping grid slots a cell above already covers."""
    out: list[Cell] = []
    taken: set[tuple[int, int]] = set()
    for r, row in enumerate(rows):
        c = 0
        for text, rs, cs in row:
            while (r, c) in taken:
                c += 1
            rows_, cols = list(range(r, r + rs)), list(range(c, c + cs))
            taken |= {(a, b) for a in rows_ for b in cols}
            out.append({"row_nums": rows_, "column_nums": cols, "cell_text": text})
            c += cs
    return out


def _s(text: str) -> tuple[str, int, int]:
    return (text, 1, 1)


_BASE: list[Row] = [
    [_s(""), ("2025", 1, 2)],
    [_s("Particulars"), _s("A"), _s("B")],
    [_s("Revenue"), _s("1,000"), _s("900")],
    [_s("Cost"), _s("(400)"), _s("350")],
]


@pytest.mark.parametrize(
    ("true", "pred", "top", "con"),
    [
        pytest.param(_BASE, _BASE, 1.0, 1.0, id="identical"),
        pytest.param(
            _BASE,
            [[_s(""), _s("2025"), _s("2025")], *_BASE[1:]],
            0.916667,
            1.0,
            id="a span written twice",
        ),
        pytest.param(_BASE, _BASE[:3], 0.857143, 0.857143, id="a row dropped"),
        pytest.param(
            _BASE,
            [*_BASE[:2], [_s("Revenue"), _s("100"), _s("900")], _BASE[3]],
            1.0,
            0.979167,
            id="a figure misread",
        ),
        pytest.param(
            _BASE,
            [
                [_s(""), _s("2025")],
                [_s("Particulars"), _s("A B")],
                [_s("Revenue"), _s("1,000 900")],
                [_s("Cost"), _s("(400) 350")],
            ],
            0.75,
            0.692857,
            id="two columns run together",
        ),
        pytest.param(
            _BASE,
            [[_s(""), ("2025", 1, 2), _s("")], *[[*r, _s("")] for r in _BASE[1:]]],
            0.857143,
            0.857143,
            id="an empty column added",
        ),
        pytest.param(
            _BASE,
            [*_BASE[:3], [_s("Cost"), _s("400"), _s("350")]],
            1.0,
            0.979167,
            id="a sign lost",
        ),
        pytest.param(
            [
                [_s("Particulars"), _s("2025")],
                [_s("Loans to joint ventures and associates"), _s("94")],
            ],
            [
                [_s("Particulars"), _s("2025")],
                [_s("Loans to joint ventures"), _s("")],
                [_s("and associates"), _s("94")],
            ],
            0.8,
            0.707692,
            id="a wrapped label split",
        ),
    ],
)
def test_grits_matches_the_original(
    true: list[Row], pred: list[Row], top: float, con: float
) -> None:
    t, p = _cells(true), _cells(pred)
    got_top = grits_top(np.array(cells_to_relspan_grid(t)), np.array(cells_to_relspan_grid(p)))[0]
    got_con = grits_con(
        np.array(cells_to_grid(t), dtype=object), np.array(cells_to_grid(p), dtype=object)
    )[0]
    assert (round(got_top, 6), round(got_con, 6)) == (top, con)
