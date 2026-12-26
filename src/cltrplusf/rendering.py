"""Docling's reading of a PDF rendered as a Document: its text, headings and tables in reading
order, a twin's on the page it prints on, each page normalised and joined while recording the offset
each page begins at, so a citation still names the right page; each table's span and cells kept
beside it. Running headers and page numbers go by how often they repeat. Everything here decides
the rendering, so its fingerprint is this module's source over the parse's."""

from __future__ import annotations

import hashlib
import inspect
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import DocItem
from docling_core.types.doc.items.table.table import TableItem
from docling_core.types.doc.items.table.table_data import TableData
from docling_core.types.doc.items.text import SectionHeaderItem, TextItem, TitleItem
from docling_core.types.doc.labels import DocItemLabel

from cltrplusf import parse, preparse
from cltrplusf.chunk import Document, Heading, Table
from cltrplusf.config import (
    FURNITURE_EDGE_LINES,
    FURNITURE_MIN_PAGES,
    FURNITURE_RATIO,
    PAGE_SEPARATOR,
)

_HYPHENATED_BREAK = re.compile(r"(\w)-\n(\w)")
_RUN_OF_SPACES = re.compile(r" {2,}")
_RUN_OF_BLANK_LINES = re.compile(r"\n{3,}")
_DIGITS = re.compile(r"\d+")


@dataclass(frozen=True)
class Element:
    """One piece of a page as the parser laid it out: a block of text, a heading, or a table with
    its cells row by row."""

    text: str
    rows: tuple[tuple[str, ...], ...] | None = None  # None for text and headings
    heading: bool = False
    header_rows: int = 0  # a table's leading rows of column headers
    sections: tuple[int, ...] = ()  # a table's rows that open a section of it
    running: bool = False  # a running page header: the page's context, never its text

    @property
    def is_table(self) -> bool:
        return self.rows is not None


def table_rows(data: TableData) -> tuple[tuple[str, ...], ...]:
    """A table's cells row by row, a cell spanning several columns given once, in its first."""
    rows: list[tuple[str, ...]] = []
    for row in data.grid:
        cells: list[str] = []
        for column, cell in enumerate(row):
            first = cell.start_col_offset_idx == column or cell.start_col_offset_idx < 0
            cells.append(" ".join(cell.text.split()) if first else "")
        rows.append(tuple(cells))
    return tuple(rows)


def header_rows(data: TableData) -> int:
    """How many of a table's leading rows Docling marked as column headers."""
    marked = {
        row
        for cell in data.table_cells
        if cell.column_header
        for row in range(cell.start_row_offset_idx, cell.end_row_offset_idx)
    }
    count = 0
    while count in marked:
        count += 1
    return count


def section_rows(data: TableData) -> tuple[int, ...]:
    """The rows Docling marked as opening a section of a table, such as "Quoted:"."""
    return tuple(
        sorted({cell.start_row_offset_idx for cell in data.table_cells if cell.row_section})
    )


def _rendered_items(
    document: DoclingDocument, printed: Mapping[int, int]
) -> Iterator[tuple[int, DocItem]]:
    """Each item `elements_of` renders, with the page it prints on, in the document's order: a
    table's captions and footnotes left to their table, an item with no page skipped."""
    attached = {
        ref.cref
        for item, _ in document.iterate_items()
        if isinstance(item, TableItem)
        for ref in (*item.captions, *item.footnotes)
    }
    layers = {ContentLayer.BODY, ContentLayer.FURNITURE}
    for item, _ in document.iterate_items(traverse_pictures=True, included_content_layers=layers):
        if isinstance(item, DocItem) and item.prov and item.self_ref not in attached:
            number = item.prov[0].page_no
            yield printed.get(number, number), item


def tables_of(
    document: DoclingDocument, printed: Mapping[int, int] | None = None
) -> list[TableItem]:
    """Docling's tables in the order `elements_of` renders them: by the page of the PDF each prints
    on (`printed`, as `preparse.printed_pages` gives it), a page's own by the copy's order."""
    found = [
        (number, item)
        for number, item in _rendered_items(document, printed or {})
        if isinstance(item, TableItem) and item.content_layer != ContentLayer.FURNITURE
    ]
    return [item for _, item in sorted(found, key=lambda pair: pair[0])]


def _slice_of(rows: Sequence[tuple[str, ...]], body: Sequence[tuple[str, ...]]) -> int | None:
    """Where `body` sits inside a rendered table's rows, after its caption lines; None if not."""
    for start in range(len(rows) - len(body) + 1):
        if rows[start : start + len(body)] == body:
            return start
    return None


def matched(tables: Sequence[Table], items: Sequence[TableItem]) -> list[tuple[int, int] | None]:
    """Each rendered table's Docling item, as its index in `items` (in the order they render,
    `tables_of`) and where the item's rows start among the table's; None for a table holding none
    of the items after the last one matched. An item with no rows, caption or footnote renders no
    table and matches none."""
    out: list[tuple[int, int] | None] = []
    k = 0
    for table in tables:
        j, start = k, None
        while j < len(items):
            item = items[j]
            body = table_rows(item.data)
            if body or item.captions or item.footnotes:
                start = _slice_of(table.rows, body)
            if start is not None:
                break
            j += 1
        if start is None:
            out.append(None)
            continue
        out.append((j, start))
        k = j + 1
    return out


def elements_of(
    document: DoclingDocument, printed: Mapping[int, int] | None = None
) -> list[list[Element]]:
    """Every page of a Docling document as its elements in reading order: text inside a picture
    included, running page headers kept apart as `running`, a table printed one row a line between
    its caption lines (counted as header rows) and its footnotes, its filled cells joined by
    spaces. A page with nothing on it comes back with no elements, not missing (invariant 19).
    A page `printed` maps to another (a twin, half a double page: `preparse.printed_pages`) has its
    elements on that page and is itself left out.
    """
    printed = printed or {}
    count = max((printed.get(n, n) for n in document.pages), default=0)
    pages: list[list[Element]] = [[] for _ in range(count)]
    for number, item in _rendered_items(document, printed):
        page = pages[number - 1]
        if item.content_layer == ContentLayer.FURNITURE:
            if item.label == DocItemLabel.PAGE_HEADER and isinstance(item, TextItem):
                page.append(Element(item.text, running=True))
        elif isinstance(item, TableItem):
            captions = tuple((line,) for line in parse.notes(item.captions, document))
            footnotes = tuple((line,) for line in parse.notes(item.footnotes, document))
            rows = captions + table_rows(item.data) + footnotes
            text = "\n".join(" ".join(c for c in row if c) for row in rows if any(row))
            page.append(
                Element(
                    text,
                    rows,
                    header_rows=len(captions) + header_rows(item.data),
                    sections=tuple(len(captions) + row for row in section_rows(item.data)),
                )
            )
        elif isinstance(item, (SectionHeaderItem, TitleItem)):
            page.append(Element(item.text, heading=True))
        elif isinstance(item, TextItem) and item.text.strip():
            page.append(Element(item.text))
    return pages


def rendered(path: Path, doc_id: str, reading: DoclingDocument) -> Document:
    """The PDF at `path` as a Document, from Docling's reading of it: each element on the page
    it prints on (`elements_of`), then `assembled`."""
    return assembled(doc_id, elements_of(reading, preparse.printed_pages(path)), source=str(path))


def normalise(text: str) -> str:
    """One page of extracted text, cleaned without dropping a character a quote could land on.

    Ligatures and exotic spaces fold to ASCII, a word hyphenated across a line break is rejoined,
    trailing spaces go, and runs of blank lines collapse to one.
    """
    text = unicodedata.normalize("NFKC", text).replace("\x0c", "\n")
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c)[0] != "C")
    text = _RUN_OF_SPACES.sub(" ", text.replace("\t", " "))
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = _HYPHENATED_BREAK.sub(r"\1\2", text)
    return _RUN_OF_BLANK_LINES.sub("\n\n", text).strip()


def _skeleton(line: str) -> str:
    """A line with its digits masked — how two printings of one running header compare."""
    return _DIGITS.sub("#", line.strip())


def furniture(
    pages: Sequence[str],
    *,
    min_pages: int = FURNITURE_MIN_PAGES,
    edge_lines: int = FURNITURE_EDGE_LINES,
    ratio: float = FURNITURE_RATIO,
) -> set[str]:
    """The running headers, footers and page numbers a PDF repeats, as digit-masked skeletons.

    Only the first and last `edge_lines` of a page are candidates, so a label repeated mid-page is
    content. Candidates are counted with their digits masked, since a header carries the page
    number and so never repeats verbatim; one reaching `ratio` of the pages is furniture. Documents
    of fewer than `min_pages` pages have none.
    """
    if len(pages) < min_pages:
        return set()
    seen: Counter[str] = Counter()
    for page in pages:
        content = [line for line in page.split("\n") if line.strip()]
        edges = content[:edge_lines] + content[-edge_lines:]
        seen.update({_skeleton(line) for line in edges})
    return {line for line, pages_with_it in seen.items() if pages_with_it >= ratio * len(pages)}


def _unfurnished(text: str, found: set[str]) -> str:
    return "\n".join(
        line for line in text.split("\n") if not line.strip() or _skeleton(line) not in found
    ).strip()


def strip_furniture(
    pages: Sequence[str],
    *,
    min_pages: int = FURNITURE_MIN_PAGES,
    edge_lines: int = FURNITURE_EDGE_LINES,
    ratio: float = FURNITURE_RATIO,
) -> list[str]:
    """Pages with their `furniture` gone, wherever on a page it appears. A page that was nothing
    but furniture stays, empty, or every citation after it shifts by one."""
    found = furniture(pages, min_pages=min_pages, edge_lines=edge_lines, ratio=ratio)
    return [_unfurnished(page, found) for page in pages]


def to_document(
    doc_id: str,
    pages: Sequence[str],
    source: str = "",
    separator: str = PAGE_SEPARATOR,
) -> Document:
    """Join pages into one text, recording the offset each one starts at.

    `page_starts` indexes the joined text and is what puts a page number on a citation. An empty
    page still takes its place, or every page after it is cited one too low.
    """
    starts: list[int] = []
    offset = 0
    for index, page in enumerate(pages):
        if index:
            offset += len(separator)
        starts.append(offset)
        offset += len(page)
    return Document(
        doc_id=doc_id,
        text=separator.join(pages),
        source=source,
        page_starts=tuple(starts),
    )


def assembled(doc_id: str, elements: Sequence[Sequence[Element]], source: str = "") -> Document:
    """A document from its pages' elements: each normalised, the furniture stripped from its text
    but never from a heading or a table, and each table's and heading's span recorded as the
    pages are joined. A page's running headers, Docling's and the lines stripped as furniture, are
    kept as its `running` context. An empty page still takes its place, or every page after it is
    cited low."""
    cleaned = [[replace(e, text=normalise(e.text)) for e in page] for page in elements]
    found = furniture(["\n".join(e.text for e in page if not e.running) for page in cleaned])
    pages: list[str] = []
    spans: list[list[tuple[int, int, Element]]] = []
    running: list[str] = []
    for page in cleaned:
        parts: list[str] = []
        page_spans: list[tuple[int, int, Element]] = []
        context = [e.text for e in page if e.running and e.text]
        offset = 0
        for element in page:
            if element.running:
                continue
            if not (element.heading or element.is_table):
                context += [
                    line
                    for line in element.text.split("\n")
                    if line.strip() and _skeleton(line) in found
                ]
            text = (
                element.text
                if element.heading or element.is_table
                else _unfurnished(element.text, found)
            )
            if not text:
                continue
            if parts:
                offset += 1  # the newline joining two elements
            page_spans.append((offset, offset + len(text), element))
            parts.append(text)
            offset += len(text)
        pages.append("\n".join(parts))
        spans.append(page_spans)
        running.append(" · ".join(dict.fromkeys(context)))
    document = to_document(doc_id, pages, source=source)
    tables = tuple(
        Table(start + a, start + b, e.rows, e.header_rows, e.sections)
        for start, page_spans in zip(document.page_starts, spans, strict=True)
        for a, b, e in page_spans
        if e.rows is not None
    )
    headings = tuple(
        Heading(start + a, start + b)
        for start, page_spans in zip(document.page_starts, spans, strict=True)
        for a, b, e in page_spans
        if e.heading
    )
    return replace(document, tables=tables, headings=headings, running=tuple(running))


# This module and its settings over the parse: everything deciding what a PDF renders as.
_FINGERPRINT = hashlib.sha256(
    (
        parse.fingerprint()
        + inspect.getsource(sys.modules[__name__])
        + f"{FURNITURE_MIN_PAGES}|{FURNITURE_EDGE_LINES}|{FURNITURE_RATIO}|{PAGE_SEPARATOR!r}"
    ).encode()
).hexdigest()[:12]


def fingerprint() -> str:
    """The hash of everything that decides what a PDF renders as; part of a derived cache's key."""
    return _FINGERPRINT
