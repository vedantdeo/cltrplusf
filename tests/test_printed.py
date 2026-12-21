"""`facts.printed`: a printed figure read to its value, and where a table's body begins."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from cltrplusf import printed, tables
from cltrplusf.geometry import Box
from cltrplusf.printed import (
    ENUMERATOR,
    FORMAT_TAGS,
    figure_row,
    figures_only,
    is_figure,
    number,
    untagged,
)


@pytest.mark.parametrize(
    ("printed", "read"),
    [
        ("38,995.78", (38995.78, 2, False)),
        ("1,07,000", (107000.0, 0, False)),
        ("59923,95", (59923.95, 2, False)),
        ("1.407.45", (1407.45, 2, False)),
        ("2652. 72", (2652.72, 2, False)),
        (".. 14,692.66", (14692.66, 2, False)),
        ("(1,937.10)", (-1937.10, 2, False)),
        ("(29642.01", (-29642.01, 2, False)),
        ("-12.5", (-12.5, 1, False)),
        ("2.15%", (2.15, 2, True)),
        ("..", (0.0, 0, False)),
        ("-", (0.0, 0, False)),
        ("—", (0.0, 0, False)),
        pytest.param("(1;331)", (-1331.0, 0, False), id="OCR's semicolon for a separator"),
        pytest.param("5,5,959.31", (5959.31, 2, False), id="OCR's doubled lead group"),
        pytest.param("5,59,593", (559593.0, 0, False), id="an Indian lakh group is not doubled"),
        pytest.param("[555)", (-555.0, 0, False), id="OCR's square bracket opening a negative"),
        pytest.param("{5,209)", (-5209.0, 0, False), id="OCR's brace opening a negative"),
        pytest.param("(12.45}", (-12.45, 2, False), id="OCR's brace closing a negative"),
        pytest.param("{U)", None, id="a braced word"),
        pytest.param("15.73 15.46", None, id="two numbers in a cell"),
        pytest.param("31.03.2025", None, id="a date"),
        pytest.param("June 30, 2024", None, id="a worded date"),
        pytest.param("Interest earned", None, id="text"),
        pytest.param("", None, id="an empty cell"),
        pytest.param("2,07,374<sup>(1)(2)</sup>", (207374.0, 0, False), id="a raised mark aside"),
        pytest.param("<sup>5</sup>", None, id="a raised mark alone is no figure"),
    ],
)
def test_number(printed: str, read: tuple[float, int, bool] | None) -> None:
    assert number(printed) == read


@pytest.mark.parametrize(
    ("row", "figures"),
    [
        pytest.param(("Revenue", "100", "90"), True, id="a line of figures"),
        pytest.param(("Revenue", "100", ""), False, id="one figure alone"),
        pytest.param(("", "2025", "2025*", "2024*"), False, id="a header's years, some restated"),
        pytest.param(("Particulars", "2025", "2024"), False, id="a header's bare years"),
        pytest.param(("Employees", "2025", "1,840"), True, id="a year beside another figure"),
    ],
)
def test_figure_row(row: tuple[str, ...], figures: bool) -> None:
    assert figure_row(row) is figures


@pytest.mark.parametrize(
    ("word", "figure"),
    [
        ("1,234.5", True),
        ("(12)", True),
        ("[555)", True),
        ("(9.8%)", True),
        ("+4.2", True),
        pytest.param("{99)", True, id="OCR's brace for a bracket"),
        ("2.341.", True),
        pytest.param("12.", False, id="a note number"),
        pytest.param("2025.", False, id="a year ending a sentence"),
        ("Revenue", False),
        ("-", False),
        ("12 34", False),
        pytest.param("(12)<sup>*</sup>", True, id="a figure with a raised mark"),
    ],
)
def test_is_figure(word: str, figure: bool) -> None:
    assert is_figure(word) is figure


@pytest.mark.parametrize(
    ("label", "opens"),
    [
        pytest.param("a) Cigarettes", True, id="a lettered item"),
        pytest.param("(ii) Deferred tax", True, id="a roman item"),
        pytest.param("9. Amount of top up loans", True, id="a numbered item"),
        pytest.param("10.", True, id="a number alone on its line"),
        pytest.param("(i.e. the last", False, id="an abbreviation in brackets"),
        pytest.param("1.5 crore shares", False, id="a decimal"),
        pytest.param("2025 onwards", False, id="a year"),
    ],
)
def test_enumerator(label: str, opens: bool) -> None:
    assert bool(ENUMERATOR.match(label)) is opens, label


@pytest.mark.parametrize(
    ("cell", "only"),
    [
        ("12 (34)", True),
        ("-", True),
        ("12 Revenue", False),
        ("", False),
        ("2,07,374<sup>(1)(2)</sup>", True),
        pytest.param("12 <sup>(1)</sup>", True, id="a raised mark printed apart"),
    ],
)
def test_figures_only(cell: str, only: bool) -> None:
    assert figures_only(cell) is only


def _p(text: str, left: float, right: float) -> tuple[str, Box]:
    return (text, (left, 0.0, right, 8.0))


@pytest.mark.parametrize(
    ("piece", "split"),
    [
        pytest.param(
            _p("8177.27 5577.73", 100, 250),
            [_p("8177.27", 100, 170), _p("5577.73", 180, 250)],
            id="a run of two figures cut where its characters fall",
        ),
        pytest.param(
            _p("Total 5577.73", 100, 230), [_p("Total 5577.73", 100, 230)], id="words kept"
        ),
        pytest.param(_p("5577.73", 100, 170), [_p("5577.73", 100, 170)], id="one figure kept"),
    ],
)
def test_split_figures(piece: tuple[str, Box], split: list[tuple[str, Box]]) -> None:
    assert printed.split_figures([piece]) == split


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("4,489.05<sup>*</sup>", "4,489.05*", id="a tag goes, what it holds stays"),
        pytest.param("a < b, supply > 5", "a < b, supply > 5", id="printed signs are no tags"),
        pytest.param("<other>5", "<other>5", id="a tag not listed is printed text"),
    ],
)
def test_untagged(text: str, expected: str) -> None:
    assert untagged(text) == expected


def test_format_tags_lists_every_tag_the_tables_reader_writes() -> None:
    source = "".join(p.read_text() for p in Path(tables.__file__).parent.glob("*.py"))
    assert tuple(sorted(set(re.findall(r"</?([a-z]+)>", source)))) == FORMAT_TAGS
