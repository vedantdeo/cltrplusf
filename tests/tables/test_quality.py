"""`tables.quality`: a table checked without labels."""

from __future__ import annotations

import pytest

from cltrplusf.tables.model import Kind, Piece, Row, Table
from cltrplusf.tables.quality import (
    CURRENCIES,
    header_dates,
    kept_signs,
    kept_words,
    mixed,
    mixed_cells,
)


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ("1,234.56", False),
        ("(1,324)", False),
        ("12.5%", False),
        ("-", False),
        ("(Unaudited)", False),
        ("31.12.2024", False),
        ("31.12.2024 1,234", False),
        pytest.param("April 2026", False, id="a month and year is a date"),
        pytest.param("INR 12.57", False, id="an ISO currency code before its figure"),
        pytest.param("₹ 1,500", False, id="the rupee sign"),
        pytest.param("Rs. 1,500", False, id="Rs. for the rupee"),
        pytest.param("USD = ₹ 83.405", False, id="an exchange rate"),
        pytest.param("₹ 43.19 crore", False, id="a scale word after its figure"),
        pytest.param("12 Lakhs", False, id="a scale word plural and capitalised"),
        pytest.param("33,380 22,963", True, id="two figures: columns run together"),
        pytest.param("products for sale 3,744", True, id="a label run in"),
        pytest.param("Carried forward (2,461.84)", True, id="a label run in, however long"),
        pytest.param("269,216 GJ", True, id="a physical unit is not excused"),
        pytest.param("TOTAL 5", True, id="capitals not a currency code"),
        pytest.param("USDT 5", True, id="a code only as a word of its own, not a prefix"),
        pytest.param("GUSD 5", True, id="a code only as a word of its own, not a suffix"),
    ],
)
def test_mixed(cell: str, expected: bool) -> None:
    assert mixed(cell) is expected, cell


def _rows_table(kind: Kind, rows: list[tuple[dict[int, str], tuple[int, ...]]]) -> Table:
    built = [
        Row(cells.get(0, ""), cells, {c: (1.0, 0) for c in held}, 0.0, False, [k + 1])
        for k, (cells, held) in enumerate(rows)
    ]
    root = Row("", {}, {}, 0.0, False, [], children=list(built))
    return Table(1, _BOX, [], 1, 0.0, built, root, kind, [(0, 1)])


@pytest.mark.parametrize(
    ("kind", "rows", "found"),
    [
        pytest.param(
            "figures",
            [({0: "Revenue 2", 1: "100", 2: "33,380 22,963"}, (1, 2))],
            (2, 1),
            id="a figures table counts the cells its rows hold values in",
        ),
        pytest.param(
            "figures",
            [({0: "Revenue 3,744", 1: "100"}, (0, 1))],
            (1, 0),
            id="the label column is not a value cell",
        ),
        pytest.param(
            "figures",
            [({0: "Revenue", 1: "100", 2: "Note 4"}, (1,))],
            (1, 0),
            id="a cell its row holds no value in is not counted",
        ),
        pytest.param(
            "figures",
            [({0: "Assets", 1: "As at 2025"}, ())],
            (0, 0),
            id="a row holding no value counts nothing",
        ),
        pytest.param(
            "text",
            [({0: "Name", 1: "19.30 (23.97)", 2: "5", 3: "Vest 2 months"}, ())],
            (2, 1),
            id="a text table counts cells printing figures only",
        ),
    ],
)
def test_mixed_cells(
    kind: Kind, rows: list[tuple[dict[int, str], tuple[int, ...]]], found: tuple[int, int]
) -> None:
    assert mixed_cells(_rows_table(kind, rows)) == found, rows


def test_currencies_are_sorted_iso_codes_once_each() -> None:
    codes = CURRENCIES.read_text().split()
    assert codes == sorted(set(codes)), "currencies.txt: sorted, each code once"
    assert all(len(c) == 3 and c.isalpha() and c.isupper() for c in codes), codes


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
            id="figures run together in one cell are still kept",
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
