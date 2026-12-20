"""Annual report PDFs into the documents a chunker splits.

Docling per page, its text, headings and tables in reading order, each page normalised, then
joined while recording the offset each page begins at, so a citation still names the right page
after extraction has reflowed the text; each table's span and cells are kept beside it. Running
headers and page numbers go by how often they repeat, since no markup survives a PDF to say what is
furniture.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import unicodedata
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache
from importlib.metadata import version
from pathlib import Path
from typing import TypedDict, cast

from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc.base import BoundingBox
from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.common.reference import ProvenanceItem, RefItem
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import DocItem
from docling_core.types.doc.items.table.table import TableItem
from docling_core.types.doc.items.table.table_data import TableData
from docling_core.types.doc.items.text import SectionHeaderItem, TextItem, TitleItem
from docling_core.types.doc.labels import DocItemLabel

from cltrplusf import preparse, twins
from cltrplusf.chunk import Document, Heading, Table
from cltrplusf.config import (
    DOCLING_DEVICE,
    DOCLING_OCR,
    DOCLING_QUEUE_MAX_SIZE,
    FURNITURE_EDGE_LINES,
    FURNITURE_MIN_PAGES,
    FURNITURE_RATIO,
    PAGE_SEPARATOR,
)

REPO = Path(os.environ.get("CLTRPLUSF_HOME") or Path.cwd()).resolve()  # the project holding corpus/
CORPUS_DIR = REPO / "corpus"
CACHE_DIR = CORPUS_DIR / ".cache"
TRAINING_DIR = CORPUS_DIR / "training"  # the fine-tune's reports; load_corpus never reads it
MANIFEST = REPO / "evals" / "reference" / "corpus-manifest.json"
TRAINING_MANIFEST = MANIFEST.with_name("training-manifest.json")  # never retrieved over
# The reports the published retrieval, RAG and agent numbers were measured over; the capstone reads
# the FY24 reports beside them.
FY25_REPORTS = ("ITC-FY25", "RELIANCE-FY25", "TATAMOTORS-FY25")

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


@cache
def _converter() -> DocumentConverter:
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
        known = set(_notes(table.captions, document))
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
    result = _converter().convert(preparse.docling_input(path))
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


def _notes(refs: Sequence[RefItem], document: DoclingDocument) -> list[str]:
    """The lines of the text items these references point at, in order."""
    return [
        line
        for ref in refs
        if isinstance(item := ref.resolve(document), TextItem)
        for line in item.text.split("\n")
        if line.strip()
    ]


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
    """Docling's tables in the order `elements_of` renders them: by the page each prints on, a
    twin's (`printed`, as `preparse.printed_pages` gives it) after its page's own."""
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
    A page `printed` maps to another (a twin, `preparse.printed_pages`) has its elements on that
    page and is itself left out.
    """
    pages: list[list[Element]] = [[] for _ in range(max(document.pages, default=0))]
    printed = printed or {}
    for number, item in _rendered_items(document, printed):
        page = pages[number - 1]
        if item.content_layer == ContentLayer.FURNITURE:
            if item.label == DocItemLabel.PAGE_HEADER and isinstance(item, TextItem):
                page.append(Element(item.text, running=True))
        elif isinstance(item, TableItem):
            captions = tuple((line,) for line in _notes(item.captions, document))
            footnotes = tuple((line,) for line in _notes(item.footnotes, document))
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
    return [page for number, page in enumerate(pages, start=1) if number not in printed]


def rendered(path: Path, doc_id: str, reading: DoclingDocument) -> Document:
    """The PDF at `path` as a Document, from Docling's reading of it: a twin's elements on the page
    it prints on (`elements_of`), then `assembled`."""
    return assembled(doc_id, elements_of(reading, preparse.printed_pages(path)), source=str(path))


def read_elements(path: Path) -> list[list[Element]]:
    """Every page of a PDF as its elements, as Docling lays them out, read as the cache reads it
    (`parse_cached`) but never kept."""
    return elements_of(twins.levelled(convert(path), path), preparse.printed_pages(path))


def read_pages(path: Path) -> list[str]:
    """Raw extracted text, one string per page: each page's elements, one after another."""
    return ["\n".join(element.text for element in page) for page in read_elements(path)]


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


def load_pdf(path: Path, doc_id: str | None = None) -> Document:
    """One PDF as a Document: read its elements, then `assembled`.

    `doc_id` defaults to the filename stem, which is what every chunk id is then built from.
    """
    return rendered(path, doc_id or path.stem, twins.levelled(convert(path), path))


# Everything that decides what Docling reads a PDF as: hashed, so editing it re-parses on its own.
_PARSE_FINGERPRINT = hashlib.sha256(
    (
        "".join(
            inspect.getsource(function)
            for function in (_converter, _stray_caption, _notes, captions_restored, convert)
        )
        + f"docling {version('docling')}|{DOCLING_OCR}|{preparse.rupee_fingerprint()}"
    ).encode()
).hexdigest()[:12]

# Everything that decides what a PDF turns into: the parse, then the code rendering it as text.
_INGEST_FINGERPRINT = hashlib.sha256(
    (
        _PARSE_FINGERPRINT
        + "".join(
            inspect.getsource(function)
            for function in (
                _notes,
                section_rows,
                table_rows,
                header_rows,
                _rendered_items,
                elements_of,
                rendered,
                normalise,
                _skeleton,
                furniture,
                _unfurnished,
                to_document,
                assembled,
            )
        )
        + f"{FURNITURE_MIN_PAGES}|{FURNITURE_EDGE_LINES}|{FURNITURE_RATIO}|{PAGE_SEPARATOR!r}"
    ).encode()
).hexdigest()[:12]


def parse_fingerprint() -> str:
    """The hash of everything that decides what Docling reads a PDF as; part of a cache's key."""
    return _PARSE_FINGERPRINT


def ingest_fingerprint() -> str:
    """The hash of everything that decides what a PDF renders as; part of a derived cache's key."""
    return _INGEST_FINGERPRINT


def parse_file(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> Path:
    """Where Docling's own reading of this PDF is kept, keyed by its bytes, the pages turned
    upright (`preparse.key`) and the parse alone."""
    return cache_dir / f"{doc_id}.{preparse.key(path)}-{_PARSE_FINGERPRINT}.docling"


def _queue_capped() -> None:
    """Bounds the pages Docling holds between its pipeline stages, `DOCLING_QUEUE_MAX_SIZE`. It
    changes memory, not what a PDF turns into, so it stays out of the parse fingerprint."""
    options = _converter().format_to_options[InputFormat.PDF].pipeline_options
    if not isinstance(options, PdfPipelineOptions):
        raise TypeError(f"Docling's PDF options are {type(options).__name__}")
    options.queue_max_size = DOCLING_QUEUE_MAX_SIZE


def cached_reading(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> DoclingDocument | None:
    """Docling's cached reading of a PDF, each item of a twinned page kept from the copy where it
    reads level (`twins.levelled`); None when it was never parsed. Never parses."""
    kept = parse_file(path, doc_id, cache_dir)
    return twins.levelled(DoclingDocument.load_from_json(kept), path) if kept.exists() else None


def parse_cached(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> DoclingDocument:
    """`convert`, memoised on disk, so a change to rendering never parses a PDF again; each item of
    a twinned page kept from the copy where it reads level (`twins.levelled`)."""
    kept = parse_file(path, doc_id, cache_dir)
    try:
        found = cached_reading(path, doc_id, cache_dir)
        if found is not None:
            return found
    except ValueError:
        kept.unlink(missing_ok=True)
    _queue_capped()
    document = convert(path)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for stale in cache_dir.glob(f"{doc_id}.*.docling"):
        stale.unlink(missing_ok=True)
    partial = kept.with_suffix(".partial")
    document.save_as_json(partial, indent=0)
    partial.replace(kept)
    return twins.levelled(document, path)


def cache_file(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> Path:
    """Where this PDF's extracted text is kept, keyed by its bytes and by the ingestion code.

    Both halves matter. A company republishing a report changes the bytes; editing `normalise`
    changes the fingerprint. Either one makes this a different filename, so stale text is never
    read back — the cost of being wrong here is silent, and the cost of a spare re-parse is 30s.
    """
    return cache_dir / f"{doc_id}-{twins.reading_key(path)}-{_INGEST_FINGERPRINT}.json"


class StoredTable(TypedDict):
    start: int
    end: int
    rows: list[list[str]]
    header_rows: int
    sections: list[int]


class StoredSpan(TypedDict):
    start: int
    end: int


class StoredDocument(TypedDict):
    """A rendered document as the cache stores it, in JSON."""

    doc_id: str
    text: str
    source: str
    page_starts: list[int]
    tables: list[StoredTable]
    headings: list[StoredSpan]
    running: list[str]


def document_json(document: Document) -> StoredDocument:
    """A rendered document as the cache stores it."""
    return {
        "doc_id": document.doc_id,
        "text": document.text,
        "source": document.source,
        "page_starts": list(document.page_starts),
        "tables": [
            {
                "start": t.start,
                "end": t.end,
                "rows": [list(row) for row in t.rows],
                "header_rows": t.header_rows,
                "sections": list(t.sections),
            }
            for t in document.tables
        ],
        "headings": [{"start": h.start, "end": h.end} for h in document.headings],
        "running": list(document.running),
    }


def document_from_json(stored: StoredDocument) -> Document:
    """A rendered document back from the cache; KeyError or TypeError for a malformed one."""
    return Document(
        doc_id=stored["doc_id"],
        text=stored["text"],
        source=stored["source"],
        page_starts=tuple(stored["page_starts"]),
        tables=tuple(
            Table(
                t["start"],
                t["end"],
                tuple(tuple(row) for row in t["rows"]),
                t["header_rows"],
                tuple(t["sections"]),
            )
            for t in stored["tables"]
        ),
        headings=tuple(Heading(h["start"], h["end"]) for h in stored["headings"]),
        running=tuple(stored["running"]),
    )


def write_cached(cached: Path, document: Document) -> None:
    """Writes a rendered document aside and moves it into place, so an interrupted run leaves no
    half-file to be read back as text."""
    cached.parent.mkdir(parents=True, exist_ok=True)
    partial = cached.with_suffix(".partial")
    partial.write_text(json.dumps(document_json(document)), encoding="utf-8")
    partial.replace(cached)


def load_pdf_cached(path: Path, doc_id: str | None = None, cache_dir: Path = CACHE_DIR) -> Document:
    """`load_pdf`, memoised on disk twice: the rendered document, and Docling's parse beneath it
    (`parse_cached`)."""
    name = doc_id or path.stem
    cached = cache_file(path, name, cache_dir)
    if cached.exists():
        try:
            stored = cast(StoredDocument, json.loads(cached.read_text(encoding="utf-8")))
            return document_from_json(stored)
        except (json.JSONDecodeError, KeyError, TypeError):
            cached.unlink(missing_ok=True)

    document = rendered(path, name, parse_cached(path, name, cache_dir))
    cache_dir.mkdir(parents=True, exist_ok=True)
    for stale in cache_dir.glob(f"{name}-*.json"):
        stale.unlink(missing_ok=True)
    write_cached(cached, document)
    return document


def load_corpus(
    directory: Path = CORPUS_DIR, *, cache: bool = False, doc_ids: Collection[str] | None = None
) -> list[Document]:
    """Every PDF directly in a directory, or just the `doc_ids` named, in filename order, so two
    runs build the same chunk ids. A named report that is not there raises.

    A directory with no PDFs raises rather than returning nothing: an empty corpus scores zero
    recall on every question and looks like a bad retriever.

    `cache` is opt-in. Reading the PDFs is always right; a cache is right until it is not, and a
    stale hit is wrong quietly. Ask for it where the 28 seconds is worth that, not everywhere.
    """
    paths = sorted(directory.glob("*.pdf"))
    if not paths:
        raise ValueError(f"no PDFs in {directory} — run ./scripts/fetch-corpus.sh to download them")
    if doc_ids is not None:
        missing = sorted(set(doc_ids) - {path.stem for path in paths})
        if missing:
            raise ValueError(f"{missing} not in {directory} — run ./scripts/fetch-corpus.sh")
        paths = [path for path in paths if path.stem in doc_ids]
    read = load_pdf_cached if cache else load_pdf
    return [read(path) for path in paths]
