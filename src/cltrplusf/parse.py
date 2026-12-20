"""Docling's parse of a PDF: what it reads (`preparse.docling_input`), with the captions its cell
matching dropped restored. Everything here decides the parse, so its fingerprint is this module's
source; the cache it keys lives in `corpus`."""

from __future__ import annotations

import hashlib
import inspect
import sys
from collections.abc import Mapping, Sequence
from functools import cache
from importlib.metadata import version
from pathlib import Path

from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc.base import BoundingBox
from docling_core.types.doc.common.reference import ProvenanceItem, RefItem
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.table.table import TableItem
from docling_core.types.doc.items.text import TextItem
from docling_core.types.doc.labels import DocItemLabel

from cltrplusf import preparse
from cltrplusf.config import DOCLING_DEVICE, DOCLING_OCR


@cache
def converter() -> DocumentConverter:
    options = PdfPipelineOptions(do_ocr=DOCLING_OCR, do_table_structure=True)
    options.generate_parsed_pages = True  # its printed lines, for `captions_restored`
    options.accelerator_options = AcceleratorOptions(device=AcceleratorDevice(DOCLING_DEVICE))
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


Line = tuple[str, BoundingBox]  # a printed line and its box, origin bottom-left


def _stray_caption(table: TableItem, height: float, lines: Sequence[Line]) -> list[Line]:
    """The lines printed in a table's box, in none of its cells and level with or above its first
    row, top to bottom."""
    box = table.prov[0].bbox.to_bottom_left_origin(height)
    cells = [
        (cell.start_row_offset_idx, cell.bbox.to_bottom_left_origin(height))
        for cell in table.data.table_cells
        if cell.bbox is not None
    ]
    first_row = [cell for row, cell in cells if row == 0]
    if not first_row:
        return []
    floor = min(cell.b for cell in first_row)
    found: list[Line] = []
    for text, line in lines:
        x, y = (line.l + line.r) / 2, (line.b + line.t) / 2
        inside = box.l <= x <= box.r and floor <= y <= box.t
        if inside and not any(c.l <= x <= c.r and c.b <= y <= c.t for _, c in cells):
            found.append((text, line))
    return sorted(found, key=lambda found_line: (-found_line[1].t, found_line[1].l))


def captions_restored(
    document: DoclingDocument, lines: Mapping[int, Sequence[Line]]
) -> DoclingDocument:
    """The document with the lines Docling's cell matching dropped from each table's box
    (`_stray_caption`) made that table's caption; `lines` are each page's, by number."""
    tables = [
        item for item, _ in document.iterate_items() if isinstance(item, TableItem) and item.prov
    ]
    for table in tables:
        number = table.prov[0].page_no
        height = document.pages[number].size.height
        known = set(notes(table.captions, document))
        caption = [
            (text, box)
            for text, box in _stray_caption(table, height, lines.get(number, ()))
            if text not in known
        ]
        if caption:
            text = "\n".join(line for line, _ in caption)
            box = BoundingBox.enclosing_bbox([box for _, box in caption])
            item = document.add_text(
                label=DocItemLabel.CAPTION,
                text=text,
                prov=ProvenanceItem(page_no=number, bbox=box, charspan=(0, len(text))),
                parent=table,
            )
            table.captions.append(item.get_ref())
    return document


def convert(path: Path) -> DoclingDocument:
    """The PDF at `path` as Docling reads it (`preparse.docling_input`), dropped captions restored.
    The only function here that touches the parser."""
    result = converter().convert(preparse.docling_input(path))
    lines = {
        page.page_no: [
            (cell.text, cell.rect.to_bounding_box().to_bottom_left_origin(page.size.height))
            for cell in page.parsed_page.textline_cells
            if cell.text.strip()
        ]
        for page in result.pages
        if page.parsed_page is not None and page.size is not None
    }
    return captions_restored(result.document, lines)


def notes(refs: Sequence[RefItem], document: DoclingDocument) -> list[str]:
    """The lines of the text items these references point at, in order."""
    return [
        line
        for ref in refs
        if isinstance(item := ref.resolve(document), TextItem)
        for line in item.text.split("\n")
        if line.strip()
    ]


# This module, Docling's version and settings, and the ₹ rules: everything deciding a parse.
_FINGERPRINT = hashlib.sha256(
    (
        inspect.getsource(sys.modules[__name__])
        + f"docling {version('docling')}|{DOCLING_OCR}|{preparse.rupee_fingerprint()}"
    ).encode()
).hexdigest()[:12]


def fingerprint() -> str:
    """The hash of everything that decides what Docling reads a PDF as; part of a cache's key."""
    return _FINGERPRINT
