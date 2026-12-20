"""Pages drawn sideways turned upright before a parse: a page whose characters mostly sit at 90 or
270 degrees, counted with its own `/Rotate`, gets the rotation that shows it upright, in a
temporary copy. A turned page still printing a share level gets a twin appended, as printed, and
each item Docling reads there is kept from the copy where it reads level (`levelled`). A PDF with
no such page is used as it is, under its own key."""

from __future__ import annotations

import atexit
import functools
import hashlib
import inspect
import json
import math
import shutil
import tempfile
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import cast

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import DocItem, NodeItem
from docling_core.types.doc.labels import DocItemLabel
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, NumberObject

from cltrplusf import line_rows
from cltrplusf.config import (
    UPRIGHT_MIN_CHARS,
    UPRIGHT_SHARE,
    UPRIGHT_TWIN_SHARE,
)
from cltrplusf.line_rows import Box, PdfBox

Turns = dict[int, int]  # a 0-based page index, and the /Rotate that shows it upright


def _angles(page: pdfium.PdfPage) -> Counter[int]:
    """How many printed characters a page draws at each quarter turn, in its unrotated frame."""
    text = page.get_textpage()
    out: Counter[int] = Counter()
    for i in range(text.count_chars()):
        if pdfium_c.FPDFText_GetUnicode(text, i) <= 32:
            continue
        angle = pdfium_c.FPDFText_GetCharAngle(text, i)
        if angle >= 0:
            out[round(math.degrees(angle) / 90) % 4 * 90] += 1
    return out


def turns_of(path: Path) -> Turns:
    """Each sideways page and the `/Rotate` that shows it upright: its characters' main angle and
    its own rotation, added, at 90 or 270 on at least `UPRIGHT_SHARE` of its characters."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        out: Turns = {}
        for n in range(len(pdf)):
            page = pdf[n]
            rotation = page.get_rotation()
            shown: Counter[int] = Counter()
            for angle, count in _angles(page).items():
                shown[(angle + rotation) % 360] += count
            total = sum(shown.values())
            sideways = max((90, 270), key=lambda a: shown[a])
            if total >= UPRIGHT_MIN_CHARS and shown[sideways] > UPRIGHT_SHARE * total:
                out[n] = (rotation + (90 if sideways == 270 else 270)) % 360
        return out
    finally:
        pdf.close()


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _write_copy(path: Path, found: Turns, copy: Path) -> None:
    writer = PdfWriter(clone_from=path)
    for n, rotation in found.items():
        writer.pages[n][NameObject("/Rotate")] = NumberObject(rotation)
    partial = copy.with_suffix(".partial")
    with partial.open("wb") as out:
        writer.write(out)
    partial.replace(copy)


# Everything that decides the pre-parse: the turn rule, its settings, and how the copy is written.
_FINGERPRINT = hashlib.sha256(
    (
        "".join(inspect.getsource(f) for f in (_angles, turns_of, _write_copy))
        + f"|{UPRIGHT_MIN_CHARS}|{UPRIGHT_SHARE}"
    ).encode()
).hexdigest()[:8]


def twins_of(path: Path, turned: Turns) -> list[int]:
    """The turned pages (0-based) still printing at least `UPRIGHT_TWIN_SHARE` of their characters
    level, counted with their own `/Rotate`: a level table beside a sideways one."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        out: list[int] = []
        for n in sorted(turned):
            page = pdf[n]
            counts = _angles(page)
            level = sum(c for a, c in counts.items() if (a + page.get_rotation()) % 180 == 0)
            if level >= UPRIGHT_TWIN_SHARE * sum(counts.values()):
                out.append(n)
        return out
    finally:
        pdf.close()


def _append_twins(path: Path, twins: Sequence[int], copy: Path) -> None:
    """Each of `twins` (0-based pages of `path`) appended to the end of `copy`, as printed."""
    writer = PdfWriter(clone_from=copy)
    source = PdfReader(str(path))
    for n in twins:
        writer.add_page(source.pages[n])
    partial = copy.with_suffix(".partial")
    with partial.open("wb") as out:
        writer.write(out)
    partial.replace(copy)


_WORK = Path(tempfile.mkdtemp(prefix="cltrplusf-upright-"))  # turned copies, this process only
atexit.register(shutil.rmtree, _WORK, ignore_errors=True)


@functools.cache
def _preparse(
    path: Path, digest: str
) -> tuple[tuple[tuple[int, int], ...], tuple[tuple[int, int], ...], Path]:
    found = turns_of(path)
    if not found:
        return (), (), path
    copy = _WORK / f"{digest}-{_FINGERPRINT}.pdf"
    _write_copy(path, found, copy)
    twins = twins_of(path, found)
    if twins:
        _append_twins(path, twins, copy)
    count = len(PdfReader(str(path)).pages)
    printed = tuple((count + k + 1, n + 1) for k, n in enumerate(twins))
    return tuple(sorted(found.items())), printed, copy


def preparse(path: Path) -> tuple[Turns, Path]:
    """The pages turned and the PDF Docling reads: a temporary copy with those pages upright, or
    the path itself when none turns. Worked out each time, not cached; held for this process."""
    found, _, read = _preparse(path, _digest(path))
    return dict(found), read


def printed_pages(path: Path) -> dict[int, int]:
    """Each twin page of the copy (1-based) and the page of `path` it reprints; empty for none."""
    return dict(_preparse(path, _digest(path))[1])


def turns(path: Path) -> Turns:
    """The pages the pre-parse turns, and to which `/Rotate`."""
    return preparse(path)[0]


def upright(path: Path) -> Path:
    """The PDF Docling reads: the pre-parse's copy, or the path itself when no page turns."""
    return preparse(path)[1]


def key(path: Path) -> str:
    """The PDF's bytes as a cache key: its digest, and for a PDF the pre-parse turns, a mark of
    the pages turned and the pre-parse's fingerprint."""
    found = turns(path)
    if not found:
        return _digest(path)
    made = json.dumps(sorted(found.items())) + _FINGERPRINT
    if twins := printed_pages(path):
        made += json.dumps(sorted(twins.items())) + _COPY_FINGERPRINT
    return f"{_digest(path)}u{hashlib.sha256(made.encode()).hexdigest()[:6]}"


def reading_key(path: Path) -> str:
    """`key`, and for a PDF with a twin the placing fingerprint too: the key of a cache built from
    the levelled, placed reading rather than from Docling's parse."""
    found = key(path)
    return f"{found}p{_PLACING_FINGERPRINT}" if printed_pages(path) else found


def fingerprint() -> str:
    """The hash of everything that decides the pre-parse."""
    return _FINGERPRINT


def level_share(page: pdfium.PdfPage, box: tuple[float, float, float, float]) -> float | None:
    """The share of a page's characters inside `box` (top-left origin, the page as displayed) that
    print level there; None when none prints inside it."""
    rotation = page.get_rotation()
    left, bottom, right, top = line_rows.crop_box(page)
    text = page.get_textpage()
    level = total = 0
    for i in range(text.count_chars()):
        if pdfium_c.FPDFText_GetUnicode(text, i) <= 32:
            continue
        angle = pdfium_c.FPDFText_GetCharAngle(text, i)
        if angle < 0:
            continue
        a, b, c, d = text.get_charbox(i)
        x0, y0, x1, y1 = line_rows.displayed(
            (a - left, b - bottom, c - left, d - bottom), rotation, right - left, top - bottom
        )
        if box[0] <= (x0 + x1) / 2 <= box[2] and box[1] <= (y0 + y1) / 2 <= box[3]:
            total += 1
            level += (round(math.degrees(angle) / 90) % 4 * 90 + rotation) % 180 == 0
    return level / total if total else None


def levelled(document: DoclingDocument, path: Path) -> DoclingDocument:
    """`document`, Docling's reading of `path`'s pre-parse copy, with each item on a twinned page or
    its twin kept only from the copy where most of its characters print level (`level_share`); an
    item printing none is kept on the original page. A picture, or an item printing nothing, is
    also kept in a copy while it holds an item kept there. Unchanged for a PDF with no twin."""
    printed = printed_pages(path)
    if not printed:
        return document
    pages = set(printed) | set(printed.values())
    layers = {ContentLayer.BODY, ContentLayer.FURNITURE}
    pdf = pdfium.PdfDocument(str(upright(path)))
    try:
        dropped: dict[str, DocItem] = {}
        hollow: set[str] = set()
        for item, _ in document.iterate_items(
            traverse_pictures=True, included_content_layers=layers
        ):
            if not isinstance(item, DocItem) or not item.prov:
                continue
            number = item.prov[0].page_no
            if number not in pages:
                continue
            share = level_share(pdf[number - 1], box_of(document, item))
            if share is None or item.label == DocItemLabel.PICTURE:
                hollow.add(item.self_ref)
            if (share is None and number in printed) or (share is not None and share <= 0.5):
                dropped[item.self_ref] = item
        gone: list[NodeItem] = [
            item
            for ref, item in dropped.items()
            if ref not in hollow or not _holds(document, item, dropped, hollow)
        ]
        for twin, page in printed.items():
            _order_twin(document, pdf, page, twin, {item.self_ref for item in gone})
        if gone:
            document.delete_items(node_items=gone)
        return document
    finally:
        pdf.close()


def _holds(
    document: DoclingDocument, node: NodeItem, dropped: dict[str, DocItem], hollow: set[str]
) -> bool:
    """Whether `node` holds, at any depth, an item with text of its own that `levelled` keeps."""
    for child in (ref.resolve(document) for ref in node.children):
        ref = child.self_ref
        if not isinstance(child, DocItem) or ref in hollow:
            if _holds(document, child, dropped, hollow):
                return True
        elif ref not in dropped:
            return True
    return False


def _raw_of(box: Box, rotation: int, width: float, height: float) -> PdfBox:
    """`line_rows.displayed` undone: a box on the page as displayed back in the page's own space."""
    x1, y1, x2, y2 = box
    return {
        0: (x1, height - y2, x2, height - y1),
        90: (y1, x1, y2, x2),
        180: (width - x2, y1, width - x1, y2),
        270: (width - y2, height - x2, width - y1, height - x1),
    }[rotation % 360]


def printed_box(box: Box, turned: pdfium.PdfPage, printed: pdfium.PdfPage) -> Box:
    """A box on a turned page, as displayed, on the same page displayed as `printed` shows it."""
    left, bottom, right, top = line_rows.crop_box(printed)
    width, height = right - left, top - bottom
    raw = _raw_of(box, turned.get_rotation(), width, height)
    return line_rows.displayed(raw, printed.get_rotation(), width, height)


def box_of(document: DoclingDocument, item: DocItem) -> Box:
    """An item's box on its page as Docling displays it, from the top left."""
    number = item.prov[0].page_no
    return item.prov[0].bbox.to_top_left_origin(document.pages[number].size.height).as_tuple()


def _top(document: DoclingDocument, item: NodeItem) -> NodeItem:
    """The ancestor of `item` (or `item`) directly under its layer's root."""
    while item.parent is not None and item.parent.cref != document.body.self_ref:
        item = item.parent.resolve(document)
    return item


def _order_twin(
    document: DoclingDocument, pdf: pdfium.PdfDocument, page: int, twin: int, gone: set[str]
) -> None:
    """Moves the body's top nodes kept from turned `page` into the twin's reading order, each just
    before the twin's dropped item covering most of it; unmoved when none is covered."""
    body = document.body.self_ref
    kept: dict[str, list[Box]] = {}  # a top node's items kept from the turned page, as printed
    stays: set[str] = set()  # top nodes holding items of another page, kept or not
    anchors: list[tuple[str, Box]] = []  # the twin's dropped body items, by top node
    for item, _ in document.iterate_items(traverse_pictures=True):
        if not isinstance(item, DocItem) or not item.prov:
            continue
        node = _top(document, item)
        if node.parent is None or node.parent.cref != body:
            continue
        number = item.prov[0].page_no
        if number != page:
            stays.add(node.self_ref)
        elif item.self_ref not in gone:
            shown = printed_box(box_of(document, item), pdf[page - 1], pdf[twin - 1])
            kept.setdefault(node.self_ref, []).append(shown)
        if number == twin and item.self_ref in gone:
            anchors.append((node.self_ref, box_of(document, item)))
    moving = [ref for ref in kept if ref not in stays]
    found: list[str | None] = []
    for ref in moving:
        shares = [(_covered(kept[ref], box), anchor) for anchor, box in anchors]
        best = max(shares, key=lambda found: found[0], default=(0.0, None))
        found.append(best[1] if best[0] > 0 else None)
    if not any(found):
        return
    lead = next(a for a in found if a)  # the first unanchored go before the first anchored
    last: str | None = None
    for i, anchor in enumerate(found):
        found[i] = last = anchor or last or lead  # the rest follow the one before them
    before: dict[str, list[str]] = {}
    for ref, anchor in zip(moving, found, strict=True):
        before.setdefault(cast(str, anchor), []).append(ref)
    children = [r for r in document.body.children if r.cref not in set(moving)]
    refs = {r.cref: r for r in document.body.children}
    document.body.children = [
        moved for r in children for moved in [*(refs[m] for m in before.get(r.cref, [])), r]
    ]


def _covered(boxes: Sequence[Box], box: Box) -> float:
    """The share of the area of `boxes` that `box` covers."""
    area = sum((b[2] - b[0]) * (b[3] - b[1]) for b in boxes)
    inside = sum(
        max(0.0, min(b[2], box[2]) - max(b[0], box[0]))
        * max(0.0, min(b[3], box[3]) - max(b[1], box[1]))
        for b in boxes
    )
    return inside / area if area > 0 else 0.0


def printed_order[T: DocItem](items: Sequence[T], path: Path) -> list[T]:
    """Docling's items in the order of the pages they print on, a twin's items after its page's;
    as they are for no PDF at `path`."""
    printed = printed_pages(path) if path.is_file() else {}
    return sorted(items, key=lambda item: printed.get(item.prov[0].page_no, item.prov[0].page_no))


# What decides the copy Docling reads, apart from `_FINGERPRINT`: a PDF with no twin keeps its key.
_COPY_FINGERPRINT = hashlib.sha256(
    (
        "".join(inspect.getsource(f) for f in (twins_of, _append_twins)) + f"|{UPRIGHT_TWIN_SHARE}"
    ).encode()
).hexdigest()[:8]

# What decides which items are kept from the copies and where they go; never part of `key`.
_PLACING_FINGERPRINT = hashlib.sha256(
    "".join(
        inspect.getsource(f)
        for f in (
            level_share,
            levelled,
            _holds,
            _raw_of,
            printed_box,
            box_of,
            _top,
            _order_twin,
            _covered,
            printed_order,
        )
    ).encode()
).hexdigest()[:8]


def copy_fingerprint() -> str:
    """The hash of everything deciding which turned pages get a twin and how it is appended."""
    return _COPY_FINGERPRINT


def placing_fingerprint() -> str:
    """The hash of everything deciding which twinned items are kept and where they are placed."""
    return _PLACING_FINGERPRINT
