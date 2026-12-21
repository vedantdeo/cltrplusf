"""`tables.quality`: a table checked without labels."""

from __future__ import annotations

from pathlib import Path

import pytest
from quality import (
    CURRENCIES,
    Mixed,
    grid_lost,
    header_columns,
    kept_signs,
    kept_words,
    mixed,
    mixed_cells,
)

from cltrplusf.tables.model import Kind, Piece, Row, Table


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ("1,234.56", None),
        ("(1,324)", None),
        ("12.5%", None),
        ("-", None),
        ("(Unaudited)", None),
        ("31.12.2024", None),
        ("31.12.2024 1,234", None),
        pytest.param("April 2026", None, id="a month and year is a date"),
        pytest.param("INR 12.57", None, id="an ISO currency code before its figure"),
        pytest.param("₹ 1,500", None, id="the rupee sign"),
        pytest.param("Rs. 1,500", None, id="Rs. for the rupee"),
        pytest.param("USD = ₹ 83.405", None, id="an exchange rate"),
        pytest.param("₹ 43.19 crore", None, id="a scale word after its figure"),
        pytest.param("12 Lakhs", None, id="a scale word plural and capitalised"),
        pytest.param("6,743.12<sup>*</sup>", None, id="a raised mark on its figure"),
        pytest.param("5,000 <sup>(1)</sup>", None, id="a raised mark apart is no second figure"),
        pytest.param("Total<sup>1</sup> 5", "words", id="a label run in, its mark raised"),
        pytest.param("5,000<sup>ab</sup>", "words", id="a raised word counts, its tags do not"),
        pytest.param("for sale 3,744<sup>*</sup>", "words", id="a label run in by a marked figure"),
        pytest.param("33,380 22,963", "figures", id="two figures: columns run together"),
        pytest.param("products for sale 3,744", "words", id="a label run in"),
        pytest.param("Carried forward (2,461.84)", "words", id="a label run in, however long"),
        pytest.param("269,216 GJ", "words", id="a physical unit is not excused"),
        pytest.param("TOTAL 5", "words", id="capitals not a currency code"),
        pytest.param("2 to 7", "figures", id="two figures with a word between: figures first"),
        pytest.param("USDT 5", "words", id="a code only as a word of its own, not a prefix"),
        pytest.param("GUSD 5", "words", id="a code only as a word of its own, not a suffix"),
    ],
)
def test_mixed(cell: str, expected: Mixed | None) -> None:
    assert mixed(cell) == expected, cell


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
            [({0: "Revenue 2", 1: "100", 2: "33,380 22,963", 3: "sale 5"}, (1, 2, 3))],
            (3, 1, 1),
            id="a figures table counts the cells its rows hold values in",
        ),
        pytest.param(
            "figures",
            [({0: "Revenue 3,744", 1: "100"}, (0, 1))],
            (1, 0, 0),
            id="the label column is not a value cell",
        ),
        pytest.param(
            "figures",
            [({0: "Revenue", 1: "100", 2: "Note 4"}, (1,))],
            (1, 0, 0),
            id="a cell its row holds no value in is not counted",
        ),
        pytest.param(
            "figures",
            [({0: "Assets", 1: "As at 2025"}, ())],
            (0, 0, 0),
            id="a row holding no value counts nothing",
        ),
        pytest.param(
            "text",
            [({0: "Name", 1: "19.30 (23.97)", 2: "5", 3: "Vest 2 months"}, ())],
            (2, 1, 0),
            id="a text table counts cells printing figures only",
        ),
    ],
)
def test_mixed_cells(
    kind: Kind, rows: list[tuple[dict[int, str], tuple[int, ...]]], found: tuple[int, int, int]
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
            (2, 0, 0),
            id="a date over each value column",
        ),
        pytest.param(
            [("", "3 Months ended", ""), ("Particulars 31.12.2025 31.12.2024", "", "")],
            (2, 0, 1),
            id="dates piled into the label column leave a column headless",
        ),
        pytest.param(
            [("", "31.12.2025 30.09.2025", "31.12.2024")],
            (2, 1, 0),
            id="two dates over one column: piled",
        ),
        pytest.param([("", "2025 2024", "")], (2, 1, 1), id="two years where no full date prints"),
        pytest.param(
            [("", "1 April 2025 to 31 March 2026", "31 March 2025")],
            (2, 0, 0),
            id="a range from one date to another is not piled",
        ),
        pytest.param(
            [("", "31 March 2026 - 31 March 2025", "x")],
            (2, 1, 0),
            id="a dash is no range word",
        ),
        pytest.param(
            [("", "Subsidiary", "Associate")],
            (2, 0, 0),
            id="words without a date pass",
        ),
        pytest.param([("", "", "")], (0, 0, 0), id="a table printing no header counts nothing"),
    ],
)
def test_header_columns(head: list[tuple[str, ...]], found: tuple[int, int, int]) -> None:
    body = [("Revenue", "100", "90"), ("Cost", "60", "")]
    assert header_columns(head, body) == found, head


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


@pytest.mark.parametrize(
    ("grid", "lost"),
    [
        pytest.param(
            [("Particulars", "2025"), ("Other income", "(1,324)"), ("Total", "5")],
            0,
            id="every word printed",
        ),
        pytest.param(
            [("Particulars", "2025"), ("Other income", ""), ("Total", "5")],
            1,
            id="a figure left out",
        ),
        pytest.param(
            [("Particulars", "2025 (previous year)"), ("Other income", "(1,324)"), ("Total", "5")],
            0,
            id="words the grid adds are no loss",
        ),
        pytest.param(
            [("Particulars", "2025"), ("Other income", "(1,324)"), ("Total", "5")],
            0,
            id="the unit's line kept as the table's unit",
        ),
    ],
)
def test_grid_lost(grid: list[tuple[str, ...]], lost: int) -> None:
    table = _table([["(₹", "crore)"], *_PRINTED], [])
    table.unit = "(₹ crore)"
    assert grid_lost(table, grid) == lost, grid


def test_a_unit_never_read_is_lost() -> None:
    grid = [("Particulars", "2025"), ("Other income", "(1,324)"), ("Total", "5")]
    assert grid_lost(_table([["(₹", "crore)"], *_PRINTED], []), grid) == 2


@pytest.mark.parametrize(
    "change",
    [
        pytest.param("currencies", id="the currency list"),
        pytest.param("source", id="the checks themselves"),
    ],
)
def test_the_eval_fingerprint_follows_what_scores_a_run(
    change: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import quality

    before = quality.fingerprint()
    if change == "currencies":
        fewer = tmp_path / "currencies.txt"
        fewer.write_text("INR\n")
        monkeypatch.setattr(quality, "CURRENCIES", fewer)
    else:
        monkeypatch.setattr(quality.inspect, "getsource", lambda m: f"changed {m.__name__}")
    assert quality.fingerprint() != before, f"a change to {change} leaves runs current"
