"""`tables.lines` and `tables.bands`: pieces from words, dates made whole, bold and style read,
printed figure columns and Docling's."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.geometry import Word
from cltrplusf.pages import Glyph, read_glyphs
from cltrplusf.tables.bands import bands, docling_columns
from cltrplusf.tables.lines import bold, dates_joined, lines_in, style
from cltrplusf.tables.model import Box, Cell, Style
from cltrplusf.testing import piece, printed_pdf


def _box(left: float, right: float, top: float = 0.0) -> Box:
    return (left, top, right, top + 8.0)


@pytest.mark.parametrize(
    ("texts", "joined"),
    [
        pytest.param(["March", "31,", "2025"], ["March 31, 2025"], id="month day year"),
        pytest.param(["31st", "March,", "2026"], ["31st March, 2026"], id="day month year"),
        pytest.param(["31", "March"], ["31 March"], id="day and month"),
        pytest.param(["2025", "March"], ["2025", "March"], id="a year before a month stays apart"),
        pytest.param(["31,", "2025"], ["31,", "2025"], id="no month, no date"),
        pytest.param(
            ["Revenue", "March", "2025", "1,234"],
            ["Revenue", "March 2025", "1,234"],
            id="a date among other pieces",
        ),
    ],
)
def test_dates_joined(texts: list[str], joined: list[str]) -> None:
    pieces = [(t, _box(i * 40, i * 40 + 30)) for i, t in enumerate(texts)]
    assert [t for t, _ in dates_joined(pieces)] == joined


def test_a_joined_date_is_boxed_by_its_parts() -> None:
    [(_, box)] = dates_joined([("March", _box(0, 20)), ("2025", _box(25, 45, top=1))])
    assert box == (0, 0, 45, 9)


def _glyph(x: float, bold: bool = False, size: float = 6.0, colour: int = 0) -> Glyph:
    return (x, 4.0, bold, size, colour)


@pytest.mark.parametrize(
    ("glyphs", "expected"),
    [
        pytest.param([_glyph(5, True), _glyph(6, True), _glyph(7)], True, id="most bold"),
        pytest.param([_glyph(5, True), _glyph(6), _glyph(7)], False, id="most plain"),
        pytest.param([_glyph(50, True)], False, id="no character inside"),
    ],
)
def test_bold(glyphs: list[Glyph], expected: bool) -> None:
    assert bold(_box(0, 10), glyphs) is expected


@pytest.mark.parametrize(
    ("glyphs", "expected"),
    [
        pytest.param(
            [_glyph(5, size=9.5), _glyph(6, size=9.5), _glyph(7, size=11.0)],
            (9.5, 0, False),
            id="the commonest size",
        ),
        pytest.param(
            [_glyph(5, colour=0x0078F0), _glyph(6, colour=0x0078F0), _glyph(7)],
            (6.0, 0x0078F0, False),
            id="the commonest colour",
        ),
        pytest.param([_glyph(5, True), _glyph(6, True)], (6.0, 0, True), id="bold"),
        pytest.param([_glyph(50)], None, id="no character inside"),
    ],
)
def test_style(glyphs: list[Glyph], expected: Style | None) -> None:
    assert style(_box(0, 10), glyphs) == expected


def test_read_glyphs_reads_each_characters_size_and_colour(tmp_path: Path) -> None:
    drawn = [
        "BT /F1 14 Tf 0 0 1 rg 1 0 0 1 50 600 Tm (Big) Tj ET",  # 14 pt, blue
        "BT /F1 7 Tf 1 0 0 1 50 500 Tm (small) Tj ET",  # 7 pt, black
    ]
    path = printed_pdf(tmp_path / "g.pdf", [], drawn=drawn)
    found = {(round(g[1]) // 50, g[3] > 10, g[4]) for g in read_glyphs(path, [1])[1]}
    assert found == {(3, True, 0x0000FF), (5, False, 0)}, found


def test_lines_in_gives_each_piece_its_style() -> None:
    words: list[Word] = [("Revenue", (0.0, 0.0, 40.0, 8.0), True)]
    glyphs = [(x, 4.0, True, 9.5, 0x0078F0) for x in (5.0, 15.0, 30.0)]
    [[found]] = lines_in((-5.0, -5.0, 100.0, 20.0), words, glyphs)
    assert (found.bold, found.style) == (True, (9.5, 0x0078F0, True)), found


def _word(text: str, left: float, top: float, spaced: bool = True) -> Word:
    return (text, (left, top, left + 6.0 * len(text), top + 8.0), spaced)


def test_lines_in_reads_the_words_inside_the_box_line_by_line() -> None:
    words = [
        _word("Revenue", 10, 20),
        _word("100", 100, 20),
        _word("Other", 10, 40),
        _word("5", 100, 41),
        _word("Outside", 10, 200),
    ]
    lines = lines_in((0, 0, 200, 100), words, [(12.0, 24.0, True, 8.0, 0)])
    assert [[p.text for p in line] for line in lines] == [["Revenue", "100"], ["Other", "5"]]
    assert lines[0][0].bold and not lines[1][0].bold


def test_lines_in_an_empty_box_reads_nothing() -> None:
    assert lines_in((0, 0, 50, 50), [_word("Far", 300, 300)]) == []


def _cell(col: int, left: float, right: float, text: str = "x", span: int = 1) -> Cell:
    return Cell(text, 0, col, 1, col + span, _box(left, right))


def test_docling_columns_are_the_median_edges_of_one_column_cells() -> None:
    cells = [
        _cell(0, 10, 90),
        _cell(0, 12, 80),
        _cell(0, 11, 85),
        _cell(1, 100, 140),
        _cell(1, 0, 400, span=2),  # spanning: no column's edge
        _cell(1, 300, 400, text=" "),  # empty: no column's edge
    ]
    assert docling_columns(cells) == {0: (11, 85), 1: (100, 140)}


def test_bands_group_figure_edges_and_keep_those_printed_twice() -> None:
    lines = [
        [piece("Revenue", 0, 40), piece("1,000", 80, 100), piece("900", 150, 170)],
        [piece("Cost", 0, 30), piece("50", 88, 102), piece("40", 160, 171)],
        [piece("Other", 0, 30), piece("7", 250, 255)],
    ]
    assert bands(lines) == [101.0, 170.5]
