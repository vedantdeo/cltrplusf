"""`tables.quality`: a printed grid checked without labels."""

from __future__ import annotations

import pytest

from cltrplusf.tables.model import Piece, Row, Table
from cltrplusf.tables.quality import fused, fused_cells, header_dates, kept_signs, kept_words


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ("1,234.56", False),
        ("(1,324)", False),
        ("12.5%", False),
        ("-", False),
        ("(Unaudited)", False),
        ("31.12.2024", False),
        ("33,380 22,963", True),
        ("products for sale 3,744", True),
        ("31.12.2024 1,234", False),
    ],
)
def test_fused(cell: str, expected: bool) -> None:
    assert fused(cell) is expected, cell


def test_fused_cells_count_value_cells_past_the_label_column() -> None:
    body = [("Revenue 2", "100", "33,380 22,963"), ("Cost", "-", "sale 3,744")]
    assert fused_cells(body) == (3, 2)


@pytest.mark.parametrize(
    ("head", "found"),
    [
        pytest.param(
            [("", "3 Months ended", "9 Months ended"), ("", "31.12.2025", "31.12.2024")],
            (2, 2),
            id="a date over each value column",
        ),
        pytest.param(
            [("", "3 Months ended", ""), ("Particulars 31.12.2025 31.12.2024", "", "")],
            (2, 0),
            id="dates piled into the label column",
        ),
        pytest.param(
            [("", "31.12.2025 30.09.2025", "31.12.2024")],
            (2, 1),
            id="two dates over one column",
        ),
        pytest.param([("", "2025", "2024")], (2, 2), id="years where no full date prints"),
        pytest.param(
            [("", "31 March 2026", "2025")],
            (2, 1),
            id="a year beside a full date is not a date",
        ),
        pytest.param([("", "Subsidiary", "Associate")], (0, 0), id="a header naming no date"),
    ],
)
def test_header_dates(head: list[tuple[str, ...]], found: tuple[int, int]) -> None:
    body = [("Revenue", "100", "90"), ("Cost", "60", "")]
    assert header_dates(head, body) == found


_BOX = (0.0, 0.0, 1.0, 1.0)


def _table(printed: list[list[str]], cells: list[dict[int, str]]) -> Table:
    lines = [[Piece(t, _BOX) for t in line] for line in printed]
    rows = [Row(c.get(0, ""), c, {}, 0.0, False, [k + 1]) for k, c in enumerate(cells)]
    root = Row("", {}, {}, 0.0, False, [], children=list(rows))
    return Table(1, _BOX, lines, 1, 0.0, rows, root, "figures", [(0, 1)])


_PRINTED = [["Particulars", "2025"], ["Other", "income", "(1,324)"], ["Total", "5"]]


@pytest.mark.parametrize(
    ("cells", "words", "signs"),
    [
        pytest.param(
            [{0: "Other income", 1: "(1,324)"}, {0: "Total", 1: "5"}],
            (7, 0),
            (3, 0),
            id="a reading keeping every word and sign",
        ),
        pytest.param(
            [{0: "Other", 1: "(1,324)"}, {0: "Total", 1: "5"}],
            (7, 1),
            (3, 0),
            id="a word dropped from a label",
        ),
        pytest.param(
            [{0: "Other income", 1: "1,324"}, {0: "Total", 1: "5"}],
            (7, 1),
            (3, 1),
            id="a bracket lost: the figure's sign flipped",
        ),
        pytest.param(
            [{0: "Other income", 1: "(1,324) 5"}, {0: "Total"}],
            (7, 0),
            (3, 0),
            id="figures fused in one cell are still kept",
        ),
    ],
)
def test_kept_words_and_signs(
    cells: list[dict[int, str]], words: tuple[int, int], signs: tuple[int, int]
) -> None:
    table = _table(_PRINTED, cells)
    assert kept_words(table) == words
    assert kept_signs(table) == signs


def test_a_word_printed_twice_must_be_kept_twice() -> None:
    printed = [["Particulars", "2025"], ["Others", "5"], ["Others", "5"]]
    table = _table(printed, [{0: "Others", 1: "5"}])
    assert kept_words(table) == (6, 2)
    assert kept_signs(table) == (3, 1)
