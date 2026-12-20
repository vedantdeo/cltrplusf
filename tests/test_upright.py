"""`upright`: each item of a twinned page kept from the copy it reads level in, and placed."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

import pypdfium2 as pdfium
import pytest
from docling_core.types.doc.base import BoundingBox, CoordOrigin, Size
from docling_core.types.doc.common.reference import ProvenanceItem
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import NodeItem
from docling_core.types.doc.items.text import TextItem
from docling_core.types.doc.labels import DocItemLabel

from cltrplusf import corpus, filed, preparse, upright
from cltrplusf.testing import docling, mixed_pdf, printed_pdf

_LINES = [(100.0, 700.0 - 20 * i, f"Revenue from operations {i},234") for i in range(6)]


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
    ("module", "fingerprint", "parse_moves"),
    [
        pytest.param(preparse, "_COPY_FINGERPRINT", True, id="the copy's rules: every cache moves"),
        pytest.param(upright, "_PLACING_FINGERPRINT", False, id="the placing rules: parse stays"),
    ],
)
def test_a_twinned_pdfs_caches_move_with_the_rule_that_decides_them(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    module: ModuleType,
    fingerprint: str,
    parse_moves: bool,
) -> None:
    mixed = mixed_pdf(tmp_path / "m.pdf")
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
    monkeypatch.setattr(module, fingerprint, "another rule")
    after = names()
    moved = {name for name in before if before[name] != after[name]}
    built_on_parse = {"parse", "words"} if parse_moves else set()
    assert moved == built_on_parse | {"rendered", "lines"}, moved
    assert upright.reading_key(turned) == preparse.key(turned), "no twin, nothing placed"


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
    path = mixed_pdf(tmp_path / "m.pdf")
    copy = pdfium.PdfDocument(str(preparse.copy_of(path)))
    assert upright.level_share(copy[page - 1], _region(path, page, marks)) == share


def test_no_character_inside_a_box_is_no_share(tmp_path: Path) -> None:
    path = mixed_pdf(tmp_path / "m.pdf")
    copy = pdfium.PdfDocument(str(preparse.copy_of(path)))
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
    path = mixed_pdf(tmp_path / "m.pdf")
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
    path = mixed_pdf(tmp_path / "m.pdf")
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


_TOP = ("0,234", "1,234", "2,234")  # level lines, read on the twin
_LOW = ("3,234", "4,234", "5,234")
_FIRST = ("0,567", "1,567", "2,567", "3,567")  # sideways lines, read on the turned page
_LAST = ("4,567", "5,567", "6,567", "7,567")

Placed = list[tuple[str, tuple[str, ...]]]  # an item's text and the marks of the words it covers
_NOWHERE = (0.0, 0.0, 5.0, 5.0)


def _texts(document: DoclingDocument) -> list[str]:
    return [t.text for t, _ in document.iterate_items() if isinstance(t, TextItem)]


_BLANK = ()  # an item over no printed character: dropped on the twin


@pytest.mark.parametrize(
    ("twin", "turned", "order"),
    [
        pytest.param(
            [("T", _TOP), ("d1", _FIRST), ("L", _LOW), ("d2", _LAST)],
            [("first", _FIRST), ("last", _LAST)],
            ["T", "first", "L", "last"],
            id="each turned item where the twin's dropped item over it sat",
        ),
        pytest.param(
            [("T", _TOP), ("d1", _FIRST[:1]), ("L", _LOW), ("d2", _FIRST[1:])],
            [("first", _FIRST)],
            ["T", "L", "first"],
            id="under two dropped items, the one covering more of it",
        ),
        pytest.param(
            [("T", _TOP), ("d1", _FIRST), ("L", _LOW), ("d2", _FIRST)],
            [("first", _FIRST)],
            ["T", "first", "L"],
            id="under two covering it alike, the first in the twin's order",
        ),
        pytest.param(
            [("T", _TOP), ("d0", _BLANK), ("d1", _FIRST[:2]), ("L", _LOW), ("d2", _FIRST[2:])],
            [("a", _FIRST[:2]), ("b", _FIRST[2:]), ("c", _LAST)],
            ["T", "a", "L", "b", "c"],
            id="one under no dropped item follows the turned item before it",
        ),
        pytest.param(
            [("T", _TOP), ("d1", _FIRST[:2]), ("L", _LOW), ("d2", _FIRST[2:])],
            [("c", _LAST), ("a", _FIRST[:2]), ("b", _FIRST[2:])],
            ["T", "c", "a", "L", "b"],
            id="the first turned items under none go before the first placed",
        ),
        pytest.param(
            [("T", _TOP), ("L", _LOW)],
            [("first", _FIRST), ("last", _LAST)],
            ["first", "last", "T", "L"],
            id="none placed, the turned page's items come first",
        ),
        pytest.param(
            [("W", _TOP + _FIRST[:1]), ("L", _LOW), ("d1", _FIRST[:1])],
            [("a", _FIRST[:1])],
            ["W", "L", "a"],
            id="a twin item kept over it is no place for it",
        ),
    ],
)
def test_levelled_orders_a_turned_pages_items_as_the_twin_reads_them(
    tmp_path: Path, twin: Placed, turned: Placed, order: list[str]
) -> None:
    path = mixed_pdf(tmp_path / "m.pdf")
    items = [(text, 1, _region(path, 1, marks)) for text, marks in turned]
    items += [(text, 2, _region(path, 2, marks) if marks else _NOWHERE) for text, marks in twin]
    assert _texts(upright.levelled(_document(path, items), path)) == order


Node = list[tuple[str, int, tuple[str, ...]]]  # one item under the body, or a group of them


@pytest.mark.parametrize(
    ("nodes", "order"),
    [
        pytest.param(
            [[("d1", 2, _FIRST)], [("L", 2, _LOW)], [("a", 1, _FIRST), ("b", 1, _LAST)]],
            ["a", "b", "L"],
            id="a group all on the turned page moves whole",
        ),
        pytest.param(
            [[("d1", 2, _FIRST)], [("L", 2, _LOW)], [("a", 1, _FIRST), ("T", 2, _TOP)]],
            ["L", "a", "T"],
            id="a group straddling the pages stays",
        ),
        pytest.param(
            [[("T", 2, _TOP)], [("L", 2, _LOW), ("d1", 2, _FIRST)], [("a", 1, _FIRST)]],
            ["T", "a", "L"],
            id="before the twin's group holding its dropped item",
        ),
    ],
)
def test_a_turned_items_top_node_moves_unless_it_holds_another_pages_items(
    tmp_path: Path, nodes: list[Node], order: list[str]
) -> None:
    path = mixed_pdf(tmp_path / "m.pdf")
    document = _document(path, [])
    for node in nodes:
        group = document.add_group() if len(node) > 1 else None
        for text, number, marks in node:
            left, top, right, bottom = _region(path, number, marks)
            box = BoundingBox(l=left, t=top, r=right, b=bottom, coord_origin=CoordOrigin.TOPLEFT)
            prov = ProvenanceItem(page_no=number, bbox=box, charspan=(0, len(text)))
            document.add_text(DocItemLabel.TEXT, text, prov=prov, parent=group)
    assert _texts(upright.levelled(document, path)) == order


def test_printed_order_puts_a_twins_items_after_its_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "p.pdf"
    path.write_bytes(b"%PDF")
    monkeypatch.setattr(preparse, "printed_pages", lambda p: {3: 1})
    texts = docling([["on page 1"], ["on page 2"], ["on the twin of page 1"]]).texts
    assert [t.text for t in upright.printed_order(texts, path)] == [
        "on page 1",
        "on the twin of page 1",
        "on page 2",
    ]
