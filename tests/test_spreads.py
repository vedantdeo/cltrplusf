"""`preparse`'s double pages: which are cut in two, the halves' order and content, and the pages of
the PDF everything read from them is reported on."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
import pytest
from spread_audit import signs

from cltrplusf import corpus, preparse
from cltrplusf.geometry import page_chars
from cltrplusf.pages import read_fills, read_glyphs, read_rules, read_words
from cltrplusf.rendering import elements_of, tables_of
from cltrplusf.tables import read as reading
from cltrplusf.testing import (
    FOLIOS,
    MIXED_LEVEL,
    MIXED_SIDEWAYS,
    SPREAD,
    Grid,
    bound_pdf,
    docling,
    printed_pdf,
)

Text = tuple[float, float, str]

_LEFT = [(60.0, 600.0 - 20 * i, f"Left page line {i}") for i in range(6)]
_RIGHT = [(660.0, 600.0 - 20 * i, f"Right page line {i}") for i in range(6)]
_BOTH = [*FOLIOS, *_LEFT, *_RIGHT]


def _lines(start: float, end: float, heights: tuple[int, ...] = (620, 590, 560, 530)) -> list[str]:
    return [f"{start} {y} m {end} {y} l S" for y in heights]


def _column(x: float, cells: tuple[str, ...]) -> list[Text]:
    return [(x, 600.0 - 30 * i, cell) for i, cell in enumerate(cells)]


_NAMES = ("Revenue", "Expenses", "Profit")
_FIGURES = ("1,234", "NA", "Nil")
_TABLE = [*FOLIOS, *_column(60, _NAMES), *_column(300, _FIGURES), *_column(800, _FIGURES)]
_RULED = [*_lines(60, 560), *_lines(640, 1140)]


@pytest.mark.parametrize(
    ("lines", "drawn", "cut"),
    [
        pytest.param(_BOTH, [], True, id="two numbered pages are cut"),
        pytest.param(_BOTH[2:], [], False, id="a wide page printing no pair of numbers is whole"),
        pytest.param(
            [(40.0, 780.0, "8"), (1140.0, 780.0, "9"), *_LEFT, *_RIGHT],
            [],
            True,
            id="page numbers printed at the head count",
        ),
        pytest.param([*_BOTH, (590.0, 400.0, "One line")], [], False, id="text over the middle"),
        pytest.param(_BOTH, ["300 300 500 200 re f"], False, id="one drawing over the middle"),
        pytest.param(_BOTH, ["20 400 m 1180 400 l S"], False, id="a page-wide line over it"),
        pytest.param(_BOTH, ["0 100 1200 600 re f"], True, id="a background is no drawing"),
        pytest.param(_BOTH, ["60 760 m 1140 760 l S"], True, id="nor is a line at the head"),
        pytest.param(_TABLE, _RULED, False, id="a table with its row labels on the left only"),
        pytest.param(
            [*_TABLE, *_column(660, ("Assets", "Equity", "Loans"))],
            _RULED,
            True,
            id="facing tables, each with its own labels",
        ),
        pytest.param(
            [*FOLIOS, *_column(60, ("Bank",) * 3), *_column(660, ("Bank",) * 3)],
            _RULED,
            True,
            id="facing tables naming no row on either side",
        ),
        pytest.param(
            _TABLE,
            [*_lines(60, 560), *_lines(640, 1140, (620, 590, 575, 530))],
            True,
            id="tables whose rows do not all line up",
        ),
    ],
)
def test_which_double_pages_are_cut(
    tmp_path: Path, lines: list[Text], drawn: list[str], cut: bool
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", lines, drawn=drawn, size=SPREAD)
    assert preparse.spreads_of(path) == ([0] if cut else [])


@pytest.mark.parametrize(
    ("size", "rotate"),
    [
        pytest.param((842.0, 595.0), 0, id="an ordinary landscape page"),
        pytest.param((1200.0, 1200.0), 0, id="a large square page"),
        pytest.param(SPREAD, 90, id="a page with its own rotation"),
    ],
)
def test_a_page_without_the_shape_of_two_is_never_cut(
    tmp_path: Path, size: tuple[float, float], rotate: int
) -> None:
    numbers = [(40.0, 20.0, "12"), (size[0] - 60, 20.0, "13")]
    path = printed_pdf(tmp_path / "p.pdf", numbers, size=size, rotate=rotate)
    assert preparse.spreads_of(path) == []


@pytest.fixture
def book(tmp_path: Path) -> Path:
    """A cover, a double page and an unnumbered double page whose right half is sideways."""
    cover = printed_pdf(tmp_path / "a.pdf", [(100.0, 700.0, "Cover")])
    double = printed_pdf(
        tmp_path / "b.pdf",
        _BOTH,
        drawn=["560 100 40 300 re f", "100 450 100 100 re f", "0 0 1200 800 re f"],
        size=SPREAD,
    )
    turned = printed_pdf(
        tmp_path / "c.pdf",
        _LEFT,
        turned=[(700.0 + 20 * i, 100.0, f"Sideways line {i},234") for i in range(6)],
        size=SPREAD,
    )
    return bound_pdf(tmp_path / "book.pdf", [cover, double, turned])


def test_the_halves_follow_each_other_in_reading_order(book: Path) -> None:
    before = book.read_bytes()
    pdf = pdfium.PdfDocument(str(preparse.copy_of(book)))
    assert preparse.spreads(book) == [1, 2], "one page's numbers speak for the whole PDF"
    assert [pdf.get_page_size(n) for n in range(len(pdf))][:4] == [
        (612.0, 792.0),
        *[(600.0, 800.0)] * 3,
    ]
    assert preparse.printed_pages(book) == {1: 1, 2: 2, 3: 2, 4: 3, 5: 3}
    assert book.read_bytes() == before, "the filed PDF is untouched"


def test_each_half_is_read_alone_and_measured_from_its_own_edge(book: Path) -> None:
    words = read_words(book, [2, 3])
    assert {w for w, _, _ in words[2]} >= {"Left", "12"} and "Right" not in str(words[2])
    assert {w for w, _, _ in words[3]} >= {"Right", "13"} and "Left" not in str(words[3])
    assert min(box[0] for w, box, _ in words[3] if w == "Right") == pytest.approx(60, abs=2)
    counts = {n: sum(len(w) for w, _, _ in words[n]) for n in words}
    assert {n: len(g) for n, g in read_glyphs(book, [2, 3]).items()} == counts
    pdf = pdfium.PdfDocument(str(preparse.copy_of(book)))
    assert {n: len(page_chars(pdf[n - 1])) for n in words} == counts


def test_drawings_are_cut_at_the_edge_of_the_half(book: Path) -> None:
    fills = read_fills(book, [2, 3])
    assert (560.0, 400.0, 600.0, 700.0) in [tuple(round(v, 1) for v in b) for b in fills[2]]
    assert [tuple(round(v, 1) for v in b) for b in fills[3]] == [(0.0, 0.0, 600.0, 800.0)]
    upright = [r.at for r in read_rules(book, [3])[3] if not r.horizontal and r.end - r.start < 200]
    assert not upright, "a box of the other half draws nothing on this one"
    ends = [r.end for rules in read_rules(book, [2, 3]).values() for r in rules if r.horizontal]
    assert ends and max(ends) <= 600.0


def test_a_half_is_turned_without_its_neighbour(book: Path) -> None:
    assert preparse.turns(book) == {4: 90}, "the fifth page of the copy alone"


def test_a_twin_of_a_half_is_reported_on_the_pdfs_page(tmp_path: Path) -> None:
    right = [(x + 600, y, t) for x, y, t in MIXED_LEVEL]
    path = printed_pdf(
        tmp_path / "p.pdf",
        [*FOLIOS, *_LEFT, *right],
        turned=[(x + 600, y, t) for x, y, t in MIXED_SIDEWAYS],
        size=SPREAD,
    )
    assert preparse.twin_pages(path) == {3: 2}, "the copy's third page reprints its second"
    assert preparse.printed_pages(path) == {1: 1, 2: 1, 3: 1}


def test_only_a_pdf_with_a_cut_page_moves_with_the_cutting_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cut = printed_pdf(tmp_path / "cut.pdf", _BOTH, size=SPREAD)
    turned = printed_pdf(tmp_path / "turned.pdf", MIXED_SIDEWAYS, angle=90)
    flat = printed_pdf(tmp_path / "flat.pdf", _LEFT)
    before = {p: corpus.parse_file(p, "d").name for p in (cut, turned, flat)}
    monkeypatch.setattr(preparse, "_SPREAD_FINGERPRINT", "another rule")
    moved = [p.name for p in before if corpus.parse_file(p, "d").name != before[p]]
    assert moved == ["cut.pdf"]


_PRINTED = {1: 1, 2: 2, 3: 2, 4: 3}


def _grid(label: str) -> Grid:
    return Grid(
        rows=(("Particulars", "2025"), (label, "10")), header_rows=1, box=(50, 600, 300, 700)
    )


def test_halves_render_on_their_page_left_then_right() -> None:
    parsed = docling([[_grid(name)] for name in ("cover", "left", "right", "last")])
    pages = elements_of(parsed, _PRINTED)
    assert [[e.text.split()[-2] for e in page] for page in pages] == [
        ["cover"],
        ["left", "right"],
        ["last"],
    ]
    order = [t.prov[0].page_no for t in tables_of(parsed, _PRINTED)]
    assert order == [1, 2, 3, 4]


def test_the_right_half_is_read_as_the_page_after_the_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(preparse, "printed_pages", lambda p: _PRINTED)
    for name in ("read_words", "read_glyphs", "read_rules", "read_fills"):
        monkeypatch.setattr(reading, name, lambda p, pages: {})
    called: list[int] = []
    monkeypatch.setattr(reading, "read_table", lambda page, *rest, **named: called.append(page))
    reading.read_items(tmp_path / "p.pdf", docling([[_grid(n)] for n in "abcd"]))
    assert called == [1, 2, 3, 4]


@pytest.mark.parametrize(
    ("lines", "drawn", "found"),
    [
        pytest.param(_BOTH, [], [], id="two plain pages show no sign"),
        pytest.param(_TABLE, _RULED, ["4 lines level"], id="row lines at the same heights"),
        pytest.param(
            [
                *FOLIOS,
                *[(60.0, 600.0 - 20 * i, f"Item {i}") for i in range(6)],
                *[(660.0, 600.0 - 20 * i, f"{i},234") for i in range(6)],
            ],
            [],
            ["6 rows without a label"],
            id="unlabelled figures beside labelled rows, with no lines drawn",
        ),
    ],
)
def test_signs_that_a_cut_page_belongs_together(
    tmp_path: Path, lines: list[Text], drawn: list[str], found: list[str]
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", lines, drawn=drawn, size=SPREAD)
    assert signs(pdfium.PdfDocument(str(path))[0]) == found
