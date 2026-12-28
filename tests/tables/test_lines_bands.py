"""`tables.lines` and `tables.bands`: pieces from words, dates made whole, bold and style read,
printed figure columns and Docling's."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.geometry import Word
from cltrplusf.pages import Glyph, read_glyphs
from cltrplusf.tables.bands import bands, docling_columns
from cltrplusf.tables.lines import bold, dates_joined, lines_in, marks_joined, raised, style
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


def _set(text: str, left: float, *, spaced: bool = True) -> Word:
    return (text, (left, 0.0, left + 5.0 * len(text), 10.0), spaced)


def _glyphs(word: Word, up: str) -> list[Glyph]:
    """A glyph per character of a word: `up` marks each one printed small ("s"), small and raised
    ("r"), full size and raised ("u"), or full size ("."), 5 points apart."""
    left = word[1][0]
    shape = {".": (5.0, 10.0), "s": (5.5, 6.0), "r": (2.0, 6.0), "u": (2.0, 10.0)}
    return [(left + 2.5 + 5.0 * i, shape[k][0], False, shape[k][1], 0) for i, k in enumerate(up)]


@pytest.mark.parametrize(
    ("words", "ups", "read"),
    [
        pytest.param([_set("Rate1", 0)], ["....r"], ["Rate<sup>1</sup>"], id="a raised suffix"),
        pytest.param(
            [_set("2,07,374(1)(2)", 0)],
            ["........rrrrrr"],
            ["2,07,374<sup>(1)(2)</sup>"],
            id="marks after a figure",
        ),
        pytest.param([_set("31st", 0)], ["..rr"], ["31st"], id="an ordinal stays plain"),
        pytest.param(
            [_set("Rate", 0), _set("(1)", 21)],
            ["....", "rrr"],
            ["Rate<sup>(1)</sup>"],
            id="a raised word printed close joins the one before",
        ),
        pytest.param(
            [_set("Rate", 0), _set("(1)", 60)],
            ["....", "rrr"],
            ["Rate", "<sup>(1)</sup>"],
            id="a raised word printed apart stays apart",
        ),
        pytest.param([_set("Rate#*", 0)], ["....rr"], ["Rate<sup>#*</sup>"], id="symbols"),
        pytest.param([_set("Equip", 0)], ["...r."], ["Equip"], id="a raised letter: no mark"),
        pytest.param([_set("Rate1st", 0)], ["....rrr"], ["Rate1st"], id="a digit run into letters"),
        pytest.param([_set("Aug-21", 0)], ["...r.."], ["Aug-21"], id="a raised dash: no mark"),
        pytest.param([_set("(in", 0)], ["r.."], ["(in"], id="a raised bracket alone: no mark"),
        pytest.param(
            [_set("31", 0), _set("st", 11)],
            ["..", "rr"],
            ["31", "st"],
            id="an ordinal's letters printed as their own word",
        ),
        pytest.param([_set("Equity", 0)], [".sssss"], ["Equity"], id="small capitals: not raised"),
        pytest.param([_set("Rate1", 0)], ["....s"], ["Rate1"], id="small but level: not raised"),
        pytest.param([_set("Rate1", 0)], ["....u"], ["Rate1"], id="up but full size: not raised"),
        pytest.param(
            [_set("Rate", 0), _set("b1", 21)],
            ["....", ".r"],
            ["Rate", "b<sup>1</sup>"],
            id="a word raised in part stays its own",
        ),
        pytest.param(
            [_set("(1)", 0), _set("Rate", 16)],
            ["rrr", "...."],
            ["<sup>(1)</sup>", "Rate"],
            id="a raised word opening the line",
        ),
        pytest.param([_set("Rate1", 0)], ["...r"], ["Rate1"], id="glyphs not matching: as is"),
        pytest.param(
            [_set("b", 40), _set("a", 0)], ["", ""], ["a", "b"], id="no glyphs: left to right"
        ),
    ],
)
def test_raised(words: list[Word], ups: list[str], read: list[str]) -> None:
    glyphs = [g for w, up in zip(words, ups, strict=True) for g in _glyphs(w, up)]
    got = [t for t, _, _ in raised(words, glyphs)]
    assert got == read, got


def test_lines_in_keeps_raised_marks() -> None:
    word = _set("Rate1", 0)
    [[found]] = lines_in((-5.0, -5.0, 100.0, 20.0), [word], _glyphs(word, "....r"))
    assert found.text == "Rate<sup>1</sup>", found


def _small(text: str, left: float, top: float) -> Word:
    return (text, (left, top, left + 3.0 * len(text), top + 5.0), True)


@pytest.mark.parametrize(
    ("upper", "lower", "read"),
    [
        pytest.param(
            [_small("1", 61, 18)],
            [_word("Equipment", 6, 20)],
            [["Equipment", "1"]],
            id="a mark alone on its line",
        ),
        pytest.param(
            [_word("Pound", 0, 10), _small("(1)", 61, 18)],
            [_word("currencies", 0, 20)],
            [["Pound"], ["currencies", "(1)"]],
            id="a mark among the words above",
        ),
        pytest.param(
            [_word("Plant", 30, 16), _small("1", 61, 15)],
            [_word("Equipment", 6, 19)],
            [["Plant", "1"], ["Equipment"]],
            id="a mark after a word of its own line",
        ),
        pytest.param(
            [_small("1", 90, 18)],
            [_word("Equipment", 6, 20)],
            [["1"], ["Equipment"]],
            id="printed apart from the word",
        ),
        pytest.param(
            [_small("1", 30, 18)],
            [_word("Equipment", 6, 20)],
            [["1"], ["Equipment"]],
            id="printed over the word",
        ),
        pytest.param(
            [_small("1", 61, 12)],
            [_word("Equipment", 6, 20)],
            [["1"], ["Equipment"]],
            id="clear above the word",
        ),
        pytest.param(
            [_small("a", 61, 18)],
            [_word("Equipment", 6, 20)],
            [["a"], ["Equipment"]],
            id="a letter: no mark",
        ),
        pytest.param(
            [_word("1", 61, 16)],
            [_word("Equipment", 6, 20)],
            [["1"], ["Equipment"]],
            id="a number at full size: a serial",
        ),
    ],
)
def test_marks_go_back_to_the_line_of_their_word(
    upper: list[Word], lower: list[Word], read: list[list[str]]
) -> None:
    glyphs = [
        (x0 + (x1 - x0) * (i + 0.5) / len(text), (y0 + y1) / 2, False, y1 - y0, 0)
        for text, (x0, y0, x1, y1), _ in [*upper, *lower]
        for i in range(len(text))
    ]
    got = [[w[0] for w in line] for line in marks_joined([upper, lower], glyphs)]
    assert got == read, got


def test_lines_in_reads_a_mark_grouped_too_high_with_its_word() -> None:
    words = [_word("Plant", 6, 10), _small("1", 61, 18), _word("Equipment", 6, 21.5)]
    glyphs = [
        (x0 + 3.0 + 6.0 * i, (y0 + y1) / 2, False, y1 - y0, 0)
        for text, (x0, y0, _, y1), _ in (words[0], words[2])
        for i in range(len(text))
    ]
    found = lines_in((0, 0, 100, 40), words, [*glyphs, (62.5, 20.5, False, 5.0, 0)])
    assert [[p.text for p in line] for line in found] == [["Plant"], ["Equipment<sup>1</sup>"]]
