"""`line_rows` and the re-rowed loading of filed PDFs in `filed`."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from docling_core.types.doc.base import BoundingBox
from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.common.reference import ProvenanceItem
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.labels import DocItemLabel

from cltrplusf import config, filed, geometry, line_rows, preparse
from cltrplusf.chunk import Document
from cltrplusf.geometry import Box, Word
from cltrplusf.line_rows import Layout
from cltrplusf.pages import Glyph, read_glyphs, read_words
from cltrplusf.rendering import assembled, elements_of, table_rows
from cltrplusf.tables.read import (
    Sources,
    furniture_boxes,
    read_items,
    running_lines,
    with_tables,
)
from cltrplusf.testing import Footer, Grid, Heading, Running, build_pdf, docling, printed_pdf

_TABLE = Layout(
    box=(0, 0, 300, 200),
    header=1,
    body_top=50,
    columns={0: (0, 100), 1: (120, 180), 2: (200, 260)},
    width=3,
    text=frozenset({0}),
)
_HEADER = (("Particulars", "Jun", "Mar"),)


def _w(text: str, left: float, top: float, width: float = 30.0, spaced: bool = True) -> Word:
    return (text, (left, top, left + width, top + 8), spaced)


@pytest.mark.parametrize(
    ("words", "rows"),
    [
        pytest.param(
            [
                _w("Revenue", 0, 60),
                _w("100", 140, 60),
                _w("90", 220, 60),
                _w("Other", 0, 80),
                _w("income", 35, 80),
                _w("5", 150, 80),
                _w("4", 230, 80),
            ],
            (("Revenue", "100", "90"), ("Other income", "5", "4")),
            id="each printed line a row, its words in reading order",
        ),
        pytest.param(
            [_w("Revenue", 0, 60), _w("100", 140, 63), _w("90", 220, 58)],
            (("Revenue", "100", "90"),),
            id="words within half a line of each other share it",
        ),
        pytest.param(
            [_w("Revenue", 0, 60), _w("100", 140, 66)],
            (("Revenue", "", ""), ("", "100", "")),
            id="a word more than half a line down starts the next",
        ),
        pytest.param(
            [_w("Total", 0, 60), _w("17", 140, 60, 8), _w(",", 150, 60, 2), _w("009", 155, 60, 12)],
            (("Total", "17,009", ""),),
            id="a figure printed with spaced separators closes up",
        ),
        pytest.param(
            [_w("Chan", 0, 60, 20, spaced=False), _w("aes", 22, 60, 15)],
            (("Chanaes", "", ""),),
            id="a word with no space after it runs on into the next",
        ),
        pytest.param(
            [_w("Chan", 0, 60, 20, spaced=False), _w("aes", 40, 60, 15)],
            (("Chan aes", "", ""),),
            id="but not into one starting more than a line's height away",
        ),
        pytest.param(
            [_w("Revenue", 0, 60), _w("100", 105, 60, 10)],
            (("Revenue", "100", ""),),
            id="a word overlapping no column goes to the nearest",
        ),
        pytest.param(
            [_w("Quarter", 0, 30), _w("Revenue", 0, 60), _w("Note", 0, 230), _w("7", 320, 60)],
            (("Revenue", "", ""),),
            id="words above the body or outside the table are left out",
        ),
    ],
)
def test_line_rows(words: list[Word], rows: tuple[tuple[str, ...], ...]) -> None:
    assert line_rows.line_rows(_HEADER, _TABLE, words) == _HEADER + rows


def test_a_table_with_no_word_in_its_body_is_not_re_rowed() -> None:
    assert line_rows.line_rows(_HEADER, _TABLE, [_w("Quarter", 0, 30)]) is None


def _p(text: str, left: float, right: float) -> tuple[str, Box]:
    return (text, (left, 0.0, right, 8.0))


_TWO = [[_p("100", 140, 170), _p("90", 230, 250)], [_p("1,000", 125, 170), _p("5", 240, 250)]]


@pytest.mark.parametrize(
    ("lines", "text", "found"),
    [
        pytest.param(_TWO, [], [(125, 170), (230, 250)], id="two columns of right-aligned figures"),
        pytest.param(
            [[_p("100", 140, 170)], [_p("-", 150, 155)]],
            [],
            [(140, 170)],
            id="a centred dash joins the column it never shares a line with",
        ),
        pytest.param(
            [[_p("100", 140, 170)]] * 9 + [[_p("100", 140, 170), _p("7", 290, 295)]],
            [],
            [(140, 170)],
            id="a figure on too few of the lines is no column",
        ),
        pytest.param(
            _TWO + [[_p("2025", 60, 80), _p("100", 140, 170)]] * 2,
            [(0, 100)],
            [(125, 170), (230, 250)],
            id="figures inside a column of words are part of its text",
        ),
        pytest.param(
            [[_p("100", 140, 170), _p("(50)", 160, 185)]] * 2 + [[_p("100", 140, 170)]],
            [],
            [(140, 170)],
            id="of two overlapping columns the one on fewer lines goes",
        ),
    ],
)
def test_bands(
    lines: list[list[tuple[str, Box]]],
    text: list[tuple[float, float]],
    found: list[tuple[float, float]],
) -> None:
    assert line_rows.bands(lines, 8.0, 0.15, text) == found


@pytest.mark.parametrize(
    ("headings", "placed"),
    [
        pytest.param(
            [("2024", [2, 3]), ("2023", [5, 6])],
            [("2024", 1), ("2023", 4)],
            id="each heads an equal block though printed over its last columns",
        ),
        pytest.param(
            [("Quarter ended", [2, 3]), ("Year ended", [5, 6])],
            [("Quarter ended", 2), ("Year ended", 5)],
            id="blocks that do not divide evenly leave each over its first",
        ),
        pytest.param(
            [("2024", [1, 2, 3, 4]), ("2023", [5, 6])],
            [("2024", 1), ("2023", 5)],
            id="a heading printed past its block leaves each over its first",
        ),
    ],
)
def test_grouped(headings: list[tuple[str, list[int]]], placed: list[tuple[str, int]]) -> None:
    figures = [1, 2, 3, 4, 5, 6] if headings[0][0] != "Quarter ended" else [1, 2, 3, 4, 5, 6, 7]
    assert line_rows.grouped(headings, figures) == placed


_GRID = line_rows.Grid(((0, 100), (140, 170), (230, 250)), (1, 2), {0: 0})
_WIDE = line_rows.Grid(((0, 150), (140, 170), (230, 250)), (1, 2), {0: 0})  # labels run into it


@pytest.mark.parametrize(
    ("grid", "text", "left", "right", "placed"),
    [
        pytest.param(_GRID, "services", 110, 136, 0, id="a label's last word short of the figures"),
        pytest.param(_GRID, "17482.80", 120, 170, 1, id="a figure in the column it overlaps"),
        pytest.param(
            _GRID, "1,23,456.78", 100, 150, 1, id="a wide figure reaching into its column"
        ),
        pytest.param(_GRID, "(Unaudited)", 225, 260, 2, id="words centred in a figure column"),
        pytest.param(
            _WIDE, "(Unaudited)", 120, 165, 1, id="centred in it though a label runs over"
        ),
        pytest.param(_GRID, "Nil", 180, 200, 1, id="words between columns to the nearest"),
        pytest.param(_GRID, "2025", 40, 60, 0, id="a year in a label stays in the label"),
    ],
)
def test_a_piece_is_placed_in_its_printed_column(
    grid: line_rows.Grid, text: str, left: float, right: float, placed: int
) -> None:
    assert grid.place(text, (left, 0, right, 8)) == placed


_SPLIT = Layout(
    box=(0, 0, 300, 200),
    header=1,
    body_top=50,
    columns={0: (0, 100), 1: (130, 260)},
    width=2,
    text=frozenset({0}),
)


@pytest.mark.parametrize(
    ("header", "cells", "words", "rows"),
    [
        pytest.param(
            (("Particulars", "Jun 2025 Mar 2025"),),
            ((0, 0, 1, (0, 30, 100, 38)), (0, 1, 1, (130, 30, 260, 38))),
            [
                _w("Jun", 140, 30, 12),
                _w("2025", 155, 30, 15),
                _w("Mar", 225, 30, 12),
                _w("2025", 240, 30, 10),
            ],
            (("Particulars", "Jun 2025", "Mar 2025"),),
            id="a cell Docling merged over two columns split by its words",
        ),
        pytest.param(
            (("", "As at 31st March, 2024"),),
            ((0, 1, 1, (130, 30, 260, 38)),),
            [
                _w("As", 150, 30, 8),
                _w("at", 160, 30, 8),
                _w("31st", 170, 30, 12),
                _w("March,", 184, 30, 20),
                _w("2024", 206, 30, 15),
            ],
            (("", "As at 31st March, 2024", ""),),
            id="a phrase over two columns given whole to its first",
        ),
        pytest.param(
            (("", "As at 31st March, 2024"),),
            ((0, 1, 1, (130, 20, 260, 38)),),
            [
                _w("As", 175, 20, 8),
                _w("at", 185, 20, 8),
                _w("31st", 150, 30, 15),
                _w("March,", 167, 30, 20),
                _w("2024", 189, 30, 15),
            ],
            (("", "As at 31st March, 2024", ""),),
            id="a heading printed over two lines read as one",
        ),
        pytest.param(
            (("", "As at 2024 As at 2023"),),
            ((0, 1, 1, (130, 30, 260, 38)),),
            [_w("As at 2024", 145, 30, 40), _w("As at 2023", 215, 30, 40)],
            (("", "As at 2024", "As at 2023"),),
            id="headings over their own columns each kept over theirs",
        ),
        pytest.param(
            (("", "September 30, 2025 2024"),),
            ((0, 1, 1, (130, 20, 260, 38)),),
            [
                _w("2025", 145, 30, 15),
                _w("September", 160, 20, 18),
                _w("30,", 180, 20, 6),
                _w("2024", 232, 30, 15),
            ],
            (("", "September 30, 2025", "2024"),),
            id="a column's heading read top down though its year prints further left",
        ),
        pytest.param(
            (("", "Quarter ended"),),
            ((0, 1, 2, (130, 30, 260, 38)),),
            [_w("Quarter", 200, 30, 25), _w("ended", 228, 30, 20)],
            (("", "Quarter ended", ""),),
            id="a heading spanning columns given to its first",
        ),
        pytest.param(
            (("Particulars", "Jun"),),
            (),
            [],
            (("Particulars", "Jun", ""),),
            id="a cell with no box placed by its column",
        ),
    ],
)
def test_header_rows(
    header: tuple[tuple[str, ...], ...],
    cells: tuple[tuple[int, int, int, Box], ...],
    words: list[Word],
    rows: tuple[tuple[str, ...], ...],
) -> None:
    table = replace(_SPLIT, cells=cells)
    grid = line_rows.grid_of(table, [(140, 170), (230, 250)])
    assert line_rows.header_rows(header, table, grid, words) == rows


def test_group_headings_divide_the_columns_no_heading_of_their_own_names() -> None:
    table = Layout(
        box=(0, 0, 300, 200),
        header=1,
        body_top=50,
        columns={0: (0, 90), 1: (98, 112), 2: (125, 235)},
        width=3,
        cells=((0, 1, 1, (98, 30, 112, 38)), (0, 2, 1, (125, 30, 235, 38))),
        text=frozenset({0}),
    )
    figures: list[tuple[float, float]] = [
        (100, 110),
        (130, 140),
        (145, 155),
        (160, 170),
        (190, 200),
        (205, 215),
        (220, 230),
    ]
    grid = line_rows.grid_of(table, figures)
    words = [_w("2024", 145, 30, 25), _w("2023", 205, 30, 25)]
    header = (("", "Note", "2024 2023"),)
    assert line_rows.header_rows(header, table, grid, words) == (
        ("", "Note", "2024", "", "", "2023", "", ""),
    )


def test_a_heading_over_one_column_keeps_doclings_column() -> None:
    table = replace(_TABLE, cells=((0, 1, 1, (200, 30, 260, 38)),))
    grid = line_rows.grid_of(table, [(140, 170), (230, 250)])
    assert line_rows.header_rows((("", "Quarter ended", ""),), table, grid, []) == (
        ("", "Quarter ended", ""),
    )


@pytest.mark.parametrize(
    ("lines", "rows"),
    [
        pytest.param(
            [(0, ("Interest on", "", "")), (10, ("Borrowings", "5", "4"))],
            (("Interest on Borrowings", "5", "4"),),
            id="a label ending in a joining word runs on",
        ),
        pytest.param(
            [(0, ("Trade receivables", "", "")), (10, ("considered good", "5", "4"))],
            (("Trade receivables considered good", "5", "4"),),
            id="a line in lower case continues the label above",
        ),
        pytest.param(
            [(0, ("Trade receivables", "5", "4")), (10, ("considered good", "", ""))],
            (("Trade receivables considered good", "5", "4"),),
            id="a label wrapped below its figures",
        ),
        pytest.param(
            [(0, ("Reimagine Strategy at", "-", "(101)")), (10, ("JLR", "", ""))],
            (("Reimagine Strategy at JLR", "-", "(101)"),),
            id="a label ending in a joining word runs on below its figures",
        ),
        pytest.param(
            [(0, ("Reversal of cost", "", "")), (15, ("", "-", "(101)")), (30, ("JLR", "", ""))],
            (("Reversal of cost", "", ""), ("", "-", "(101)"), ("JLR", "", "")),
            id="but not lines further apart than the pitch",
        ),
        pytest.param(
            [(0, ("Reversal of cost", "", "")), (5, ("", "-", "(101)")), (10, ("JLR", "", ""))],
            (("Reversal of cost JLR", "-", "(101)"),),
            id="figures printed between a label's two lines",
        ),
        pytest.param(
            [(0, ("Segment Revenue", "", "")), (10, ("a) Cigarettes", "5", "4"))],
            (("Segment Revenue", "", ""), ("a) Cigarettes", "5", "4")),
            id="an enumerator starts a row of its own",
        ),
        pytest.param(
            [(0, ("Total", "5", "4")), (10, ("less: tax", "", ""))],
            (("Total", "5", "4"), ("less: tax", "", "")),
            id="less starts a row of its own though in lower case",
        ),
        pytest.param(
            [(0, ("Income", "", "")), (10, ("Revenue", "5", "4"))],
            (("Income", "", ""), ("Revenue", "5", "4")),
            id="a heading over a line of figures stays apart",
        ),
        pytest.param(
            [(0, ("Interest on", "", "")), (30, ("borrowings", "5", "4"))],
            (("Interest on", "", ""), ("borrowings", "5", "4")),
            id="a line further than the pitch stays apart",
        ),
        pytest.param(
            [(0, ("Name", "", "Son of")), (10, ("", "", "Rajiv"))],
            (("Name", "", "Son of"), ("", "", "Rajiv")),
            id="words in a column right of the figures are not a label",
        ),
    ],
)
def test_wrapped(
    lines: list[tuple[float, tuple[str, ...]]], rows: tuple[tuple[str, ...], ...]
) -> None:
    assert line_rows.wrapped(lines, frozenset({0}), 20.0) == rows


@pytest.mark.parametrize(
    ("lines", "rows"),
    [
        pytest.param(
            [(0, ("Directly received", "-", "5")), (10, ("Complaints outstanding", "", ""))],
            (("Directly received", "-", "5"), ("Complaints outstanding", "", "")),
            id="a nil in a label column is no hyphen to run on from",
        ),
        pytest.param(
            [(0, ("8. Default rate", "asset class Vehicle -", "5")), (10, ("9. Top up", "", ""))],
            (("8. Default rate", "asset class Vehicle -", "5"), ("9. Top up", "", "")),
            id="a numbered item never runs into the one before",
        ),
        pytest.param(
            [(0, ("(a) Received", "", "")), (5, ("", "", "5")), (10, ("(b) Outstanding", "", ""))],
            (("(a) Received", "", ""), ("", "", "5"), ("(b) Outstanding", "", "")),
            id="figures between two items join neither",
        ),
        pytest.param(
            [(0, ("Changes in inventories of", "", "")), (10, ("c) work-in-progress", "", "5"))],
            (("Changes in inventories of c) work-in-progress", "", "5"),),
            id="an item's marker centred on its label's second line still joins it",
        ),
        pytest.param(
            [(0, ("Opening Balance as on April 1,", "", "8")), (10, ("2025", "", ""))],
            (("Opening Balance as on April 1, 2025", "", "8"),),
            id="a year in a label column is label text",
        ),
    ],
)
def test_wrapped_over_two_label_columns(
    lines: list[tuple[float, tuple[str, ...]]], rows: tuple[tuple[str, ...], ...]
) -> None:
    assert line_rows.wrapped(lines, frozenset({0, 1}), 20.0) == rows


def test_a_table_docling_merged_columns_is_laid_out_by_its_printed_columns() -> None:
    table = replace(  # Docling's column 2 of words finds none printed, so is left out
        _SPLIT,
        cells=((0, 0, 1, (0, 30, 100, 38)), (0, 1, 1, (130, 30, 260, 38))),
        columns={**_SPLIT.columns, 2: (270, 295)},
        width=3,
        text=frozenset({0, 2}),
    )
    words = [
        _w("Jun", 145, 30, 12),
        _w("Mar", 235, 30, 12),
        _w("Gross revenue from", 0, 60, 90),
        _w("services", 95, 60, 40),
        _w("100", 140, 60),
        _w("90", 220, 60),
        _w("Other", 0, 80),
        _w("5", 160, 80, 10),
        _w("4", 240, 80, 10),
    ]
    assert line_rows.line_rows((("Particulars", "Jun Mar"),), table, words) == (
        ("Particulars", "Jun", "Mar"),
        ("Gross revenue from services", "100", "90"),
        ("Other", "5", "4"),
    )


def test_a_table_printed_up_the_page_keeps_doclings_columns() -> None:
    upright = [
        ("Revenue", (0, 60, 8, 100), True),
        ("100", (140, 60, 148, 90), True),
        ("90", (230, 60, 238, 90), True),
        ("Other", (0, 110, 8, 140), True),
        ("5", (150, 110, 158, 118), True),
        ("4", (230, 110, 238, 118), True),
    ]
    assert line_rows._upright(upright)
    assert line_rows.line_rows(_HEADER, _TABLE, upright) == _HEADER + (
        ("Revenue", "100", "90"),
        ("Other", "5", "4"),
    )


# A Docling table laid out between 600 and 700 points up the page, three rows of three columns
# each 100 wide from 50; its last row is two printed lines Docling merged.
_MERGED = Grid(
    rows=(
        ("Particulars", "Jun", "Mar"),
        ("Revenue", "100", "90"),
        ("Other income Total", "5 105", "4 94"),
    ),
    header_rows=1,
    box=(50, 600, 350, 700),
)
_PRINTED = [  # (left, baseline, text) as the page prints it
    (55, 680, "Particulars"),
    (160, 680, "Jun"),
    (260, 680, "Mar"),
    (55, 650, "Revenue"),
    (160, 650, "100"),
    (260, 650, "90"),
    (55, 630, "Other income"),
    (160, 630, "5"),
    (260, 630, "4"),
    (55, 610, "Total"),
    (160, 610, "105"),
    (260, 610, "94"),
]


def _rendered(grid: Grid) -> tuple[Document, DoclingDocument]:
    parsed = docling([[grid]])
    return assembled("D", elements_of(parsed)), parsed


def test_a_table_docling_merged_is_re_rowed_by_its_printed_lines(tmp_path: Path) -> None:
    document, parsed = _rendered(_MERGED)
    words = read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED), [1])
    [table] = line_rows.with_line_rows(document, parsed, words, printed={}).tables
    assert table.rows == (
        ("Particulars", "Jun", "Mar"),
        ("Revenue", "100", "90"),
        ("Other income", "5", "4"),
        ("Total", "105", "94"),
    ), table.rows
    assert table.header_rows == 1


_BOX = (50, 600, 350, 700)


@pytest.mark.parametrize(
    ("grid", "printed", "split"),
    [
        pytest.param(
            Grid(rows=(("Particulars", "Note"), ("Revenue", "see below")), box=_BOX),
            [(55, 650, "Revenue")],
            False,
            id="no row of two figures",
        ),
        pytest.param(_MERGED, _PRINTED, True, id="a table split across two pages"),
        pytest.param(
            Grid(rows=(("", "", "", ""),), spans=((0, 0, 2, "100"), (0, 2, 4, "90")), box=_BOX),
            [(55, 650, "100"), (210, 650, "90")],
            False,
            id="no cell of a single column to place columns by",
        ),
        pytest.param(_MERGED, _PRINTED[:3], False, id="no printed word in its body"),
    ],
)
def test_a_table_that_cannot_be_re_rowed_stays_as_docling_read_it(
    tmp_path: Path, grid: Grid, printed: list[tuple[float, float, str]], split: bool
) -> None:
    document, parsed = _rendered(grid)
    if split:
        item = parsed.tables[0]
        item.prov.append(item.prov[0].model_copy())
    words = read_words(printed_pdf(tmp_path / "p.pdf", printed), [1])
    assert line_rows.with_line_rows(document, parsed, words, printed={}).tables == document.tables


def test_a_re_rowed_table_keeps_its_caption_and_doclings_marks_over_the_rows_kept(
    tmp_path: Path,
) -> None:
    grid = Grid(rows=_MERGED.rows, header_rows=2, sections=(0, 2), box=_BOX, caption="Results")
    document, parsed = _rendered(grid)
    [before] = document.tables
    assert (before.header_rows, before.sections) == (3, (1, 3))
    words = read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED), [1])
    [table] = line_rows.with_line_rows(document, parsed, words, printed={}).tables
    assert table.rows[:2] == (("Results",), ("Particulars", "Jun", "Mar")), table.rows
    assert (table.header_rows, table.sections) == (2, (1,)), table


def test_a_rendered_table_matching_none_of_doclings_is_refused(tmp_path: Path) -> None:
    document, _ = _rendered(_MERGED)
    _, parsed = _rendered(Grid(rows=(("Cash", "1", "2"),), box=(50, 600, 350, 700)))
    words = read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED), [1])
    with pytest.raises(ValueError, match="matches none of Docling's"):
        line_rows.with_line_rows(document, parsed, words, printed={})


def test_a_filed_pdf_is_re_rowed_once_and_a_re_rowing_change_reuses_its_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "results.pdf", _PRINTED)
    cache = tmp_path / "cache"
    _, parsed = _rendered(_MERGED)
    loads: list[str] = []
    reads: list[Sequence[int]] = []

    def parse(path: Path, doc_id: str, cache_dir: Path) -> DoclingDocument:
        loads.append("parsed")
        return parsed

    def read(path: Path, pages: Sequence[int]) -> dict[int, list[Word]]:
        reads.append(pages)
        return read_words(path, pages)

    def words(
        path: Path, doc_id: str, reading: DoclingDocument, cache_dir: Path
    ) -> dict[int, list[Word]]:
        return filed.load_words_cached(path, doc_id, reading, cache_dir, read)

    first = filed.load_lines_cached(path, "D", cache, parse, words)
    again = filed.load_lines_cached(path, "D", cache, parse, words)
    assert (loads, reads) == (["parsed"], [[1]]), "the second load read the cache"
    assert again.tables == first.tables and len(first.tables[0].rows) == 4
    kept = filed.lines_file(path, "D", cache)
    kept.write_text("{not json", encoding="utf-8")
    filed.load_lines_cached(path, "D", cache, parse, words)
    assert (len(loads), len(reads)) == (2, 1), "a broken file is rebuilt from the kept words"
    monkeypatch.setattr(filed, "_LINES_FINGERPRINT", "0123456789ab")
    filed.load_lines_cached(path, "D", cache, parse, words)
    assert (len(loads), len(reads)) == (3, 1), "a re-rowing change reads the PDF no more"
    assert not kept.exists(), "the superseded file is swept"


def test_a_filed_pdfs_words_are_read_once_for_its_pages_with_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "results.pdf", _PRINTED)
    cache = tmp_path / "cache"
    parsed = docling([[], [_MERGED], []])
    reads: list[Sequence[int]] = []

    def read(path: Path, pages: Sequence[int]) -> dict[int, list[Word]]:
        reads.append(pages)
        return {page: [("100", (1.0, 2.0, 3.0, 4.0), False)] for page in pages}

    first = filed.load_words_cached(path, "D", parsed, cache, read)
    again = filed.load_words_cached(path, "D", parsed, cache, read)
    assert reads == [[2]] and again == first == {2: [("100", (1.0, 2.0, 3.0, 4.0), False)]}
    kept = filed.words_file(path, "D", cache)
    kept.write_bytes(b"not gzip")
    filed.load_words_cached(path, "D", parsed, cache, read)
    assert len(reads) == 2, "a file that does not read back is rebuilt"
    monkeypatch.setattr(filed, "_WORDS_FINGERPRINT", "0123456789ab")
    filed.load_words_cached(path, "D", parsed, cache, read)
    assert len(reads) == 3 and not kept.exists(), "the superseded file is swept"


def test_a_columns_edges_are_its_median_cells_so_a_stray_wide_cell_moves_none(
    tmp_path: Path,
) -> None:
    _, parsed = _rendered(_MERGED)
    item = parsed.tables[0]
    height = parsed.pages[1].size.height
    [stray] = [
        c
        for c in item.data.table_cells
        if (c.start_row_offset_idx, c.start_col_offset_idx) == (2, 1)
    ]
    assert stray.bbox is not None
    stray.bbox = stray.bbox.model_copy(update={"l": 60.0})
    shape = line_rows.layout(item, table_rows(item.data), height)
    assert shape is not None and shape.columns[1] == (150.0, 250.0), shape


@pytest.mark.parametrize(
    ("grid", "header", "text"),
    [
        pytest.param(_MERGED, 1, {0}, id="the label column holds words"),
        pytest.param(
            Grid(
                rows=(("Particulars", "2025", "2024"), ("Revenue", "100", "90"), ("Tax", "-", "-")),
                box=_BOX,
            ),
            1,
            {0},
            id="a row of years is header and dashes are figures",
        ),
    ],
)
def test_layout_reads_header_and_columns_of_words(grid: Grid, header: int, text: set[int]) -> None:
    _, parsed = _rendered(grid)
    item = parsed.tables[0]
    shape = line_rows.layout(item, table_rows(item.data), parsed.pages[1].size.height)
    assert shape is not None and (shape.header, set(shape.text)) == (header, text), shape


def test_a_pdf_is_read_with_its_rupee_fonts_as_the_rupee_sign(tmp_path: Path) -> None:
    path = tmp_path / "report.pdf"
    path.write_bytes(build_pdf([["({`} crore)"]], second_font="Rupee"))
    pdf = preparse.opened(path)
    words = "".join(w for w, _, _ in geometry.page_words(pdf[0]))
    assert "₹" in words and "`" not in words, words


def test_a_pdfs_words_are_kept_to_a_hundredth_of_a_point(tmp_path: Path) -> None:
    [(page, words)] = read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED[:3]), [1]).items()
    assert page == 1 and [w for w, _, _ in words] == ["Particulars", "Jun", "Mar"], words
    assert all(round(c, 2) == c for _, box, _ in words for c in box), words


def _read(path: Path) -> tuple[dict[int, list[Word]], dict[int, list[Glyph]]]:
    return read_words(path, [1]), read_glyphs(path, [1])


def test_with_tables_re_rows_a_table_docling_merged(tmp_path: Path) -> None:
    document, parsed = _rendered(_MERGED)
    words, glyphs = _read(printed_pdf(tmp_path / "p.pdf", _PRINTED))
    [table] = with_tables(document, parsed, Sources(words, glyphs), printed={}).tables
    assert table.rows == (
        ("Particulars", "Jun", "Mar"),
        ("Revenue", "100", "90"),
        ("Other income", "5", "4"),
        ("Total", "105", "94"),
    ), table.rows
    assert table.header_rows == 1


def test_with_tables_keeps_the_tables_a_box_holds_below_its_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lower = [(55, 590, "By place"), (55, 580, "(Rs. in crore)")]
    for y, row in ((570, ("Place", "Jun", "Mar")), (560, ("India", "70", "60"))):
        lower += [(x, y, text) for x, text in zip((55, 160, 260), row, strict=True)]
    document, parsed = _rendered(replace(_MERGED, box=(50, 550, 350, 700)))
    path = printed_pdf(tmp_path / "p.pdf", [*_PRINTED, *lower])
    words, glyphs = _read(path)
    [table] = with_tables(document, parsed, Sources(words, glyphs), printed={}).tables
    assert table.rows[3:] == (
        ("Total", "105", "94"),
        ("By place", "", ""),
        ("(Rs. in crore)", "", ""),
        ("Place", "Jun", "Mar"),
        ("India", "70", "60"),
    ), table.rows
    monkeypatch.setattr(preparse, "printed_pages", lambda p: {1: 7})
    [held] = read_items(path, parsed)
    assert [t.title for t in held][1:] == ["By place"]
    assert [t.page for t in held] == [7, 7], "both on the page they print on"


def test_with_tables_reads_the_box_below_apart_under_the_header_above(tmp_path: Path) -> None:
    upper = Grid(
        rows=(("Particulars", "Jun", "Mar"), ("Revenue", "100", "90")),
        header_rows=1,
        box=(50, 642, 350, 700),
    )
    lower = Grid(
        rows=(("Other income", "5", "4"), ("Total", "105", "94")),
        header_rows=0,
        box=(50, 600, 350, 640),
    )
    parsed = docling([[upper, lower]])
    document = assembled("D", elements_of(parsed))
    path = printed_pdf(tmp_path / "p.pdf", _PRINTED)
    words, glyphs = _read(path)
    tables = with_tables(document, parsed, Sources(words, glyphs), printed={}).tables
    head = ("Particulars", "Jun", "Mar")
    assert [t.rows for t in tables] == [
        (head, ("Revenue", "100", "90")),
        (head, ("Other income", "5", "4"), ("Total", "105", "94")),
    ], [t.rows for t in tables]
    [first], [second] = read_items(path, parsed)
    assert (len(first.parts), second.inherited) == (0, 1)


@pytest.mark.parametrize(
    ("running", "repeated", "tables"),
    [
        pytest.param(True, False, 1, id="under Docling's running head: one table"),
        pytest.param(False, True, 1, id="under a head the document repeats: one table"),
        pytest.param(False, False, 2, id="under words nothing sets aside: two"),
    ],
)
def test_with_tables_joins_a_table_continued_atop_the_next_page(
    tmp_path: Path, running: bool, repeated: bool, tables: int
) -> None:
    upper = Grid(
        rows=(("Particulars", "Jun", "Mar"), ("Revenue", "100", "90")),
        header_rows=1,
        box=(50, 640, 350, 700),
    )
    lower = Grid(
        rows=(("Other income", "5", "4"), ("Total", "105", "94")),
        header_rows=0,
        box=(50, 730, 350, 775),
    )
    more = [[Heading(f"Annual Report {n}")] for n in range(3, 7)] if repeated else []
    parsed = docling(
        [[upper], [Heading("Annual Report 2025"), lower] if repeated else [lower], *more]
    )
    if running:
        head = "Annual Report 2025"
        box = BoundingBox(l=0, t=0, r=612, b=20)
        parsed.add_text(
            label=DocItemLabel.PAGE_HEADER,
            text=head,
            prov=ProvenanceItem(page_no=2, bbox=box, charspan=(0, len(head))),
            content_layer=ContentLayer.FURNITURE,
        )
    document = assembled("D", elements_of(parsed))
    first = _read(printed_pdf(tmp_path / "a.pdf", _PRINTED[:6]))
    rows = [(55, 760, "Other income"), (160, 760, "5"), (260, 760, "4")]
    rows += [(55, 740, "Total"), (160, 740, "105"), (260, 740, "94")]
    second = _read(printed_pdf(tmp_path / "b.pdf", [(400, 780, "Annual Report 2025"), *rows]))
    found = Sources({1: first[0][1], 2: second[0][1]}, {1: first[1][1], 2: second[1][1]})
    read = with_tables(document, parsed, found, printed={}).tables
    assert len(read) == tables, [t.rows for t in read]


def test_running_lines_are_what_the_document_repeats_at_its_pages_edges() -> None:
    pages = [[Heading(f"Statutory Reports {n}"), Heading(f"Note {n}")] for n in range(1, 6)]
    found = running_lines(docling(pages))
    assert "Statutory Reports #" in found and "Note #" in found, found
    assert running_lines(docling([[Heading("Notes")], [Heading("Cash")]])) == frozenset()


def test_furniture_boxes_are_docling_s_running_heads_and_footers_by_page() -> None:
    parsed = docling([[Running("Annual Report 2025"), Heading("Notes")], [], [Footer("12")]])
    found = furniture_boxes(parsed)
    assert sorted(found) == [1, 3] and [len(b) for b in found.values()] == [1, 1], found


def test_with_tables_carries_the_unit_and_no_row_of_it(tmp_path: Path) -> None:
    document, parsed = _rendered(_MERGED)
    printed = [(240, 692, "(Rs in crore)"), *_PRINTED]
    words, glyphs = _read(printed_pdf(tmp_path / "p.pdf", printed))
    [table] = with_tables(document, parsed, Sources(words, glyphs), printed={}).tables
    assert table.unit == "(Rs in crore)", table
    assert table.rows[0] == ("Particulars", "Jun", "Mar"), table.rows
    assert table.header_rows == 1


@pytest.mark.parametrize(
    ("grid", "printed", "split"),
    [
        pytest.param(_MERGED, _PRINTED, True, id="a table split across two pages"),
        pytest.param(_MERGED, [(400, 300, "Elsewhere 5")], False, id="no printed word in its box"),
    ],
)
def test_with_tables_leaves_a_table_it_cannot_read_as_docling_read_it(
    tmp_path: Path, grid: Grid, printed: list[tuple[float, float, str]], split: bool
) -> None:
    document, parsed = _rendered(grid)
    if split:
        item = parsed.tables[0]
        item.prov.append(item.prov[0].model_copy())
    words, glyphs = _read(printed_pdf(tmp_path / "p.pdf", printed))
    assert (
        with_tables(document, parsed, Sources(words, glyphs), printed={}).tables == document.tables
    )


def test_with_tables_keeps_a_caption_and_doclings_marks_over_the_rows_kept(
    tmp_path: Path,
) -> None:
    grid = Grid(rows=_MERGED.rows, header_rows=2, sections=(0, 2), box=_BOX, caption="Results")
    document, parsed = _rendered(grid)
    [before] = document.tables
    assert (before.header_rows, before.sections) == (3, (1, 3))
    words, glyphs = _read(printed_pdf(tmp_path / "p.pdf", _PRINTED))
    [table] = with_tables(document, parsed, Sources(words, glyphs), printed={}).tables
    assert table.rows[:2] == (("Results",), ("Particulars", "Jun", "Mar")), table.rows
    assert (table.header_rows, table.sections) == (2, (1,)), table


def test_with_tables_refuses_a_rendered_table_matching_none_of_doclings(tmp_path: Path) -> None:
    document, _ = _rendered(_MERGED)
    _, parsed = _rendered(Grid(rows=(("Cash", "1", "2"),), box=(50, 600, 350, 700)))
    words, glyphs = _read(printed_pdf(tmp_path / "p.pdf", _PRINTED))
    with pytest.raises(ValueError, match="matches none of Docling's"):
        with_tables(document, parsed, Sources(words, glyphs), printed={})


def test_each_reader_keeps_its_own_cache_and_neither_sweeps_the_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "results.pdf", _PRINTED)
    cache = tmp_path / "cache"
    _, parsed = _rendered(_MERGED)
    loads: list[str] = []

    def parse(path: Path, doc_id: str, cache_dir: Path) -> DoclingDocument:
        loads.append("parsed")
        return parsed

    by_lines = filed.load_lines_cached(path, "D", cache, parse)
    monkeypatch.setattr(config, "FILED_READER", "tables")
    by_tables = filed.load_lines_cached(path, "D", cache, parse)
    monkeypatch.setattr(config, "FILED_READER", "line_rows")
    again = filed.load_lines_cached(path, "D", cache, parse)
    assert loads == ["parsed", "parsed"], "the line_rows reading survived the tables one"
    assert again.tables == by_lines.tables
    assert sorted(p.name.split("-")[1] for p in cache.glob("D-*-*.json")) == ["lines", "tables"]
    assert by_tables.tables[0].rows[1:] == (
        ("Revenue", "100", "90"),
        ("Other income", "5", "4"),
        ("Total", "105", "94"),
    ), by_tables.tables[0].rows


def test_the_tables_reader_has_its_own_fingerprint_moving_with_a_table_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lines = filed.lines_fingerprint()
    monkeypatch.setattr(config, "FILED_READER", "tables")
    tables = filed.lines_fingerprint()
    monkeypatch.setattr(config, "TABLE_TEXT_SHARE", config.TABLE_TEXT_SHARE + 0.01)
    assert len({lines, tables, filed.lines_fingerprint()}) == 3


def test_an_unknown_reader_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "FILED_READER", "docling")
    with pytest.raises(ValueError, match="not line_rows or tables"):
        filed.lines_file(tmp_path / "a.pdf", "D", tmp_path)


@pytest.mark.parametrize(
    "reader",
    [
        pytest.param(
            lambda d, p, t: line_rows.with_line_rows(d, p, {}, printed=t), id="by printed lines"
        ),
        pytest.param(lambda d, p, t: with_tables(d, p, Sources({}, {}), printed=t), id="by tables"),
    ],
)
def test_a_twins_table_is_matched_where_it_prints(
    reader: Callable[[Document, DoclingDocument, dict[int, int]], Document],
) -> None:
    def grid(first: str) -> Grid:
        return Grid(
            rows=((first, "2025"), ("Revenue", "1")), header_rows=1, box=(50, 580, 300, 712)
        )

    parsed = docling([[grid("page 1")], [grid("page 2")], [grid("twin of page 1")]])
    document = assembled("R-FY25", elements_of(parsed, {3: 1}), source="R-FY25.pdf")
    assert reader(document, parsed, {3: 1}).tables == document.tables, (
        "each left as Docling read it"
    )
