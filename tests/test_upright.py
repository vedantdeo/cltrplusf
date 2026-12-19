"""`upright`: sideways pages turned upright before a parse."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
import pytest
from docling_core.types.doc.base import BoundingBox, CoordOrigin, Size
from docling_core.types.doc.common.reference import ProvenanceItem
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import NodeItem
from docling_core.types.doc.labels import DocItemLabel

from cltrplusf import corpus, filed, upright
from cltrplusf.testing import docling, printed_pdf

_LINES = [(100.0, 700.0 - 20 * i, f"Revenue from operations {i},234") for i in range(6)]


@pytest.mark.parametrize(
    ("angle", "rotate", "turns"),
    [
        pytest.param(0, 0, {}, id="an upright page stays"),
        pytest.param(90, 0, {0: 90}, id="text drawn up the page is turned a quarter right"),
        pytest.param(270, 0, {0: 270}, id="text drawn down the page is turned a quarter left"),
        pytest.param(90, 90, {}, id="a page its own rotation already shows upright stays"),
        pytest.param(90, 180, {0: 90}, id="the page's own rotation counts"),
    ],
)
def test_turns_of(tmp_path: Path, angle: int, rotate: int, turns: dict[int, int]) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=angle, rotate=rotate)
    assert upright.turns_of(path) == turns


def test_a_page_with_a_few_sideways_words_or_too_little_text_stays(tmp_path: Path) -> None:
    few = printed_pdf(tmp_path / "few.pdf", [(100.0, 700.0, "Total 5")], angle=90)
    assert upright.turns_of(few) == {}, "under UPRIGHT_MIN_CHARS characters"
    header = [(40.0, 300.0, "Year ended 31 March 2026")]
    mixed = printed_pdf(tmp_path / "mixed.pdf", _LINES, turned=header)
    assert upright.turns_of(mixed) == {}, "a sideways header over an upright table"
    most = printed_pdf(tmp_path / "most.pdf", _LINES[:1], turned=[(40.0, 300.0, "x" * 200)])
    assert upright.turns_of(most) == {0: 90}, "a page mostly sideways is turned"


def test_a_pdf_with_nothing_to_turn_is_used_as_it_is(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES)
    assert upright.upright(path) == path
    assert "u" not in upright.key(path)


def test_a_sideways_page_is_turned_in_a_temporary_copy(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    copy = upright.upright(path)
    assert copy != path and copy.parent != tmp_path, "the copy is a working file, not beside it"
    assert pdfium.PdfDocument(str(copy))[0].get_rotation() == 90
    assert upright.turns_of(copy) == {}, "the copy shows every page upright"
    assert pdfium.PdfDocument(str(path))[0].get_rotation() == 0, "the filed PDF is untouched"
    plain, turned = upright.key(path).split("u")
    assert plain and turned


def test_nothing_is_written_beside_the_pdf_or_kept_on_disk(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    upright.key(path)
    upright.upright(path)
    assert [p.name for p in tmp_path.iterdir()] == ["p.pdf"]


def test_turns_are_worked_out_once_a_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    calls: list[Path] = []
    real = upright.turns_of

    def counted(p: Path) -> dict[int, int]:
        calls.append(p)
        return real(p)

    monkeypatch.setattr(upright, "turns_of", counted)
    upright._preparse.cache_clear()
    first = upright.key(path)
    assert upright.key(path) == first
    assert upright.upright(path) == upright.upright(path)
    assert len(calls) == 1


def test_the_key_moves_with_the_pre_parse_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    flat = printed_pdf(tmp_path / "flat.pdf", _LINES)
    before, plain = upright.key(path), upright.key(flat)
    monkeypatch.setattr(upright, "_FINGERPRINT", "another rule or copy")
    assert upright.key(path) != before
    assert upright.key(flat) == plain, "a PDF with nothing to turn keeps its key"


_LEVEL = [(60.0, 760.0 - 14 * i, f"Revenue {i},234,000") for i in range(6)]
_SIDEWAYS = [(300.0 + 16 * i, 120.0, f"Income from operations {i},567") for i in range(8)]


def _mixed(tmp_path: Path, level: list[tuple[float, float, str]] = _LEVEL) -> Path:
    """A page printing a few lines level and more sideways: turned, the level ones read twice."""
    return printed_pdf(tmp_path / "m.pdf", level, turned=_SIDEWAYS)


def _region(path: Path, page: int, marks: tuple[str, ...]) -> tuple[float, float, float, float]:
    """The box, on a page of the copy as displayed, round the words holding any of `marks`."""
    boxes = [
        b for text, b, _ in filed.read_words(path, [page])[page] if any(m in text for m in marks)
    ]
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


@pytest.mark.parametrize(
    ("level", "twins"),
    [
        pytest.param(_LEVEL, [0], id="a quarter of its characters still level: twinned"),
        pytest.param(_LEVEL[:1], [], id="a running head's worth level: not"),
    ],
)
def test_twins_of(tmp_path: Path, level: list[tuple[float, float, str]], twins: list[int]) -> None:
    path = _mixed(tmp_path, level)
    assert upright.twins_of(path, upright.turns_of(path)) == twins


def test_a_twinned_page_is_appended_as_printed(tmp_path: Path) -> None:
    path = _mixed(tmp_path)
    pdf = pdfium.PdfDocument(str(upright.upright(path)))
    assert len(pdf) == 2
    assert pdf[0].get_rotation() == upright.turns(path)[0], "the page itself is turned"
    assert pdf[1].get_rotation() == 0, "its twin is as printed"
    assert upright.printed_pages(path) == {2: 1}


@pytest.mark.parametrize(
    ("fingerprint", "parse_moves"),
    [
        pytest.param("_COPY_FINGERPRINT", True, id="the copy's rules: every cache moves"),
        pytest.param("_PLACING_FINGERPRINT", False, id="the placing rules: the parse stays"),
    ],
)
def test_a_twinned_pdfs_caches_move_with_the_rule_that_decides_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fingerprint: str, parse_moves: bool
) -> None:
    mixed = _mixed(tmp_path)
    turned = printed_pdf(tmp_path / "t.pdf", _LINES, angle=90)

    def names() -> dict[str, str]:
        return {
            "parse": corpus.parse_file(mixed, "m").name,
            "words": filed.words_file(mixed, "m").name,
            "rendered": corpus.cache_file(mixed, "m").name,
            "lines": filed.lines_file(mixed, "m").name,
            "untwinned": upright.reading_key(turned),
        }

    before = names()
    monkeypatch.setattr(upright, fingerprint, "another rule")
    after = names()
    moved = {name for name in before if before[name] != after[name]}
    built_on_parse = {"parse", "words"} if parse_moves else set()
    assert moved == built_on_parse | {"rendered", "lines"}, moved
    assert upright.reading_key(turned) == upright.key(turned), "no twin, nothing placed"


@pytest.mark.parametrize(
    ("page", "marks", "share"),
    [
        pytest.param(1, ("Income",), 1.0, id="sideways lines, read on the turned page"),
        pytest.param(1, ("Revenue",), 0.0, id="level lines, read on the turned page"),
        pytest.param(2, ("Revenue",), 1.0, id="level lines, read on the twin"),
        pytest.param(2, ("Income",), 0.0, id="sideways lines, read on the twin"),
    ],
)
def test_level_share(tmp_path: Path, page: int, marks: tuple[str, ...], share: float) -> None:
    path = _mixed(tmp_path)
    copy = pdfium.PdfDocument(str(upright.upright(path)))
    assert upright.level_share(copy[page - 1], _region(path, page, marks)) == share


def test_no_character_inside_a_box_is_no_share(tmp_path: Path) -> None:
    path = _mixed(tmp_path)
    copy = pdfium.PdfDocument(str(upright.upright(path)))
    assert upright.level_share(copy[1], (0.0, 0.0, 5.0, 5.0)) is None


def _document(
    path: Path, items: list[tuple[str, int, tuple[float, float, float, float]]]
) -> DoclingDocument:
    document = DoclingDocument(name="m")
    for number in (1, 2):
        document.add_page(page_no=number, size=Size(width=792, height=792))
    for text, number, (left, top, right, bottom) in items:
        box = BoundingBox(l=left, t=top, r=right, b=bottom, coord_origin=CoordOrigin.TOPLEFT)
        prov = ProvenanceItem(page_no=number, bbox=box, charspan=(0, len(text)))
        document.add_text(label=DocItemLabel.TEXT, text=text, prov=prov)
    return document


def test_levelled_keeps_each_item_from_the_copy_it_reads_level_in(tmp_path: Path) -> None:
    path = _mixed(tmp_path)
    document = _document(
        path,
        [
            ("level lines, turned page", 1, _region(path, 1, ("Revenue",))),
            ("sideways lines, turned page", 1, _region(path, 1, ("Income",))),
            ("level lines, twin", 2, _region(path, 2, ("Revenue",))),
            ("sideways lines, twin", 2, _region(path, 2, ("Income",))),
            ("nothing printed, turned page", 1, (0.0, 0.0, 5.0, 5.0)),
            ("nothing printed, twin", 2, (0.0, 0.0, 5.0, 5.0)),
        ],
    )
    kept = [t.text for t in upright.levelled(document, path).texts]
    assert kept == [
        "sideways lines, turned page",
        "level lines, twin",
        "nothing printed, turned page",
    ]


_LEVEL_TEXT = ("Revenue",)
_SIDEWAYS_TEXT = ("Income",)


@pytest.mark.parametrize(
    ("holder", "prints", "depth", "held", "kept"),
    [
        pytest.param("picture", None, 1, _LEVEL_TEXT, True, id="a picture holding level text"),
        pytest.param("picture", None, 1, _SIDEWAYS_TEXT, False, id="one holding sideways text"),
        pytest.param("picture", None, 1, None, False, id="a picture holding nothing"),
        pytest.param("picture", None, 2, _LEVEL_TEXT, True, id="nested pictures, level text"),
        pytest.param("picture", None, 2, None, False, id="a picture holding an empty one"),
        pytest.param(
            "picture", _SIDEWAYS_TEXT, 1, _LEVEL_TEXT, True, id="a sideways chart, level title"
        ),
        pytest.param("picture", _SIDEWAYS_TEXT, 1, None, False, id="a sideways chart alone"),
        pytest.param(
            "text", _SIDEWAYS_TEXT, 1, _LEVEL_TEXT, False, id="sideways text holding level text"
        ),
    ],
)
def test_on_the_twin_a_picture_or_blank_stays_while_it_holds_an_item_kept_there(
    tmp_path: Path,
    holder: str,
    prints: tuple[str, ...] | None,
    depth: int,
    held: tuple[str, ...] | None,
    kept: bool,
) -> None:
    path = _mixed(tmp_path)
    document = _document(path, [])

    def prov(marks: tuple[str, ...] | None) -> ProvenanceItem:
        left, top, right, bottom = _region(path, 2, marks) if marks else (0.0, 0.0, 5.0, 5.0)
        box = BoundingBox(l=left, t=top, r=right, b=bottom, coord_origin=CoordOrigin.TOPLEFT)
        return ProvenanceItem(page_no=2, bbox=box, charspan=(0, 0))

    parent: NodeItem | None = None
    for _ in range(depth):
        if holder == "picture":
            parent = document.add_picture(prov=prov(prints), parent=parent)
        else:
            parent = document.add_text(
                DocItemLabel.TEXT, "holder", prov=prov(prints), parent=parent
            )
    if held:
        document.add_text(DocItemLabel.TEXT, "held", prov=prov(held), parent=parent)
    result = upright.levelled(document, path)
    survivors = [t.text for t in result.texts] + ["picture"] * len(result.pictures)
    expected = (["holder"] * depth if holder == "text" else []) + ["held"]
    expected += ["picture"] * depth if holder == "picture" else []
    assert survivors == (expected if kept else []), survivors


def test_levelled_leaves_a_pdf_with_no_twin_alone(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "t.pdf", _LINES, angle=90)
    document = _document(path, [("anything", 1, (0.0, 0.0, 5.0, 5.0))])
    assert [t.text for t in upright.levelled(document, path).texts] == ["anything"]


@pytest.mark.parametrize("on_disk", [True, False], ids=["a twinned PDF", "no PDF at the path"])
def test_on_printed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, on_disk: bool) -> None:
    path = tmp_path / "p.pdf"
    if on_disk:
        path.write_bytes(b"%PDF")
    monkeypatch.setattr(upright, "printed_pages", lambda p: {3: 1})
    pages = [["a"], ["b"], ["c"]]
    expected = [["a", "c"], ["b"]] if on_disk else pages
    assert upright.on_printed(pages, path) == expected


def test_printed_order_puts_a_twins_items_after_its_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "p.pdf"
    path.write_bytes(b"%PDF")
    monkeypatch.setattr(upright, "printed_pages", lambda p: {3: 1})
    texts = docling([["on page 1"], ["on page 2"], ["on the twin of page 1"]]).texts
    assert [t.text for t in upright.printed_order(texts, path)] == [
        "on page 1",
        "on the twin of page 1",
        "on page 2",
    ]
