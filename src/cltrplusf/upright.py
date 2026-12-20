"""Docling's reading of a PDF with twins (`preparse.printed_pages`), settled: each item kept from
the copy where it reads level (`levelled`), the turned page's items placed in the twin's reading
order, tables by the page they print on (`printed_order`); `reading_key` names caches built from
it."""

from __future__ import annotations

import hashlib
import inspect
from collections.abc import Sequence
from pathlib import Path
from typing import cast

import pypdfium2 as pdfium
from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import DocItem, NodeItem
from docling_core.types.doc.labels import DocItemLabel

from cltrplusf import geometry, preparse
from cltrplusf.geometry import Box, box_of, page_chars, printed_box


def reading_key(path: Path) -> str:
    """`key`, and for a PDF with a twin the placing fingerprint too: the key of a cache built from
    the levelled, placed reading rather than from Docling's parse."""
    found = preparse.key(path)
    return f"{found}p{_PLACING_FINGERPRINT}" if preparse.printed_pages(path) else found


def level_share(page: pdfium.PdfPage, box: Box) -> float | None:
    """The share of a page's characters inside `box` (top-left origin, the page as displayed) that
    print level there; None when none prints inside it."""
    rotation = page.get_rotation()
    level = total = 0
    for _, x, y, turn in page_chars(page):
        if turn is not None and box[0] <= x <= box[2] and box[1] <= y <= box[3]:
            total += 1
            level += (turn + rotation) % 180 == 0
    return level / total if total else None


def levelled(document: DoclingDocument, path: Path) -> DoclingDocument:
    """`document`, Docling's reading of `path`'s pre-parse copy, with each item on a twinned page or
    its twin kept only from the copy where most of its characters print level (`level_share`); an
    item printing none is kept on the original page. A picture, or an item printing nothing, is
    also kept in a copy while it holds an item kept there. Unchanged for a PDF with no twin."""
    printed = preparse.printed_pages(path)
    if not printed:
        return document
    pages = set(printed) | set(printed.values())
    layers = {ContentLayer.BODY, ContentLayer.FURNITURE}
    pdf = pdfium.PdfDocument(str(preparse.copy_of(path)))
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
    printed = preparse.printed_pages(path) if path.is_file() else {}
    return sorted(items, key=lambda item: printed.get(item.prov[0].page_no, item.prov[0].page_no))


# What decides which items are kept from the copies and where they go; never part of `key`.
_PLACING_FINGERPRINT = hashlib.sha256(
    "".join(
        inspect.getsource(f)
        for f in (level_share, levelled, _holds, _top, _order_twin, _covered, printed_order)
    ).encode()
    + inspect.getsource(geometry).encode()
).hexdigest()[:8]


def placing_fingerprint() -> str:
    """The hash of everything deciding which twinned items are kept and where they are placed."""
    return _PLACING_FINGERPRINT
