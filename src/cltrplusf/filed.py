"""A filed PDF's words, read as Docling read it, and its tables re-rowed by their printed lines;
both memoised on disk beside Docling's cached reading."""

from __future__ import annotations

import gzip
import hashlib
import inspect
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pypdfium2 as pdfium
from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.table.table import TableItem

from cltrplusf import config, corpus, line_rows, printed, upright
from cltrplusf.chunk import Document, Table
from cltrplusf.config import VERIFY_BAND_MIN_SHARE, VERIFY_LINE_GAP, VERIFY_WRAP_GAP
from cltrplusf.corpus import (
    CACHE_DIR,
    StoredDocument,
    assembled,
    document_from_json,
    elements_of,
    parse_cached,
    rupees_decoded,
    table_rows,
    write_cached,
)

if TYPE_CHECKING:
    from cltrplusf.tables.lines import Glyph
    from cltrplusf.tables.model import Box, Rule

Rows = tuple[tuple[str, ...], ...]


def _docling_tables(parsed: DoclingDocument) -> list[TableItem]:
    """Docling's tables in the order `elements_of` renders them: page by page, reading order."""
    attached = {
        ref.cref
        for item, _ in parsed.iterate_items()
        if isinstance(item, TableItem)
        for ref in (*item.captions, *item.footnotes)
    }
    layers = {ContentLayer.BODY, ContentLayer.FURNITURE}
    found = [
        item
        for item, _ in parsed.iterate_items(traverse_pictures=True, included_content_layers=layers)
        if isinstance(item, TableItem)
        and item.prov
        and item.self_ref not in attached
        and item.content_layer != ContentLayer.FURNITURE
    ]
    return sorted(found, key=lambda item: item.prov[0].page_no)


def items_in_print_order(document: Document, parsed: DoclingDocument) -> list[TableItem]:
    """Docling's tables of `document`'s PDF in the order its rendered tables print in: by the
    page each prints on, a twin page's after its page's (`upright.printed_order`)."""
    return upright.printed_order(_docling_tables(parsed), Path(document.source))


def _slice_of(rows: Rows, body: Rows) -> int | None:
    """Where `body` sits inside a rendered table's rows, after its caption lines; None if not."""
    for start in range(len(rows) - len(body) + 1):
        if rows[start : start + len(body)] == body:
            return start
    return None


def with_line_rows(
    document: Document, parsed: DoclingDocument, words: Mapping[int, Sequence[line_rows.Word]]
) -> Document:
    """A rendered PDF with each table's body re-rowed from its printed lines (`line_rows`), given
    the words of each page with a table; its captions, footnotes and Docling's header rows kept,
    and a table it cannot re-row left as Docling read it. ValueError when a rendered table
    matches none of Docling's."""
    items = items_in_print_order(document, parsed)
    tables: list[Table] = []
    k = 0
    for table in document.tables:
        while k < len(items) and _slice_of(table.rows, table_rows(items[k].data)) is None:
            k += 1
        if k == len(items):
            raise ValueError(f"{document.doc_id}: a rendered table matches none of Docling's")
        item, k = items[k], k + 1
        body = table_rows(item.data)
        start = _slice_of(table.rows, body) or 0
        page_no = item.prov[0].page_no
        shape = line_rows.layout(item, body, parsed.pages[page_no].size.height)
        rebuilt = (
            None
            if shape is None
            else line_rows.line_rows(body[: shape.header], shape, words.get(page_no, ()))
        )
        if shape is None or rebuilt is None:
            tables.append(table)
            continue
        kept = start + shape.header
        tables.append(
            replace(
                table,
                rows=table.rows[:start] + rebuilt + table.rows[start + len(body) :],
                header_rows=min(table.header_rows, kept),
                sections=tuple(s for s in table.sections if s < kept),
            )
        )
    return replace(document, tables=tuple(tables))


def with_tables(
    document: Document,
    parsed: DoclingDocument,
    words: Mapping[int, Sequence[line_rows.Word]],
    glyphs: Mapping[int, Sequence[Glyph]],
    rules: Mapping[int, Sequence[Rule]] | None = None,
    fills: Mapping[int, Sequence[Box]] | None = None,
) -> Document:
    """A rendered PDF with each table re-rowed from the words, glyphs, drawn lines and shaded areas
    of its page by `tables.read_table`, previous years in brackets where the document says so: its
    header lines, then its body rows in print order; its captions and footnotes kept, and a table
    split across pages or holding no word left as Docling read it.
    ValueError when a rendered table matches none of Docling's. Not yet what `load_lines_cached`
    reads by."""
    from cltrplusf.tables import read, render  # tables reads its words through this module
    from cltrplusf.tables.prior import states_prior_in_brackets

    prior = states_prior_in_brackets(parsed)
    items = items_in_print_order(document, parsed)
    tables: list[Table] = []
    k = 0
    for table in document.tables:
        while k < len(items) and _slice_of(table.rows, table_rows(items[k].data)) is None:
            k += 1
        if k == len(items):
            raise ValueError(f"{document.doc_id}: a rendered table matches none of Docling's")
        item, k = items[k], k + 1
        if len(item.prov) != 1:
            tables.append(table)
            continue
        body = table_rows(item.data)
        start = _slice_of(table.rows, body) or 0
        page_no = item.prov[0].page_no
        height = parsed.pages[page_no].size.height
        cells = read.cells_of(item, height)
        box = item.prov[0].bbox.to_top_left_origin(height).as_tuple()
        found = read.read_table(
            page_no,
            box,
            cells,
            words.get(page_no, ()),
            glyphs.get(page_no, ()),
            prior,
            (rules or {}).get(page_no, ()),
            (fills or {}).get(page_no, ()),
        )
        if found is None:
            tables.append(table)
            continue
        head, rebuilt = render.grid_rows(found)
        kept = start + len(head)
        tables.append(
            replace(
                table,
                rows=table.rows[:start] + head + rebuilt + table.rows[start + len(body) :],
                header_rows=kept,
                sections=tuple(s for s in table.sections if s < kept),
            )
        )
    return replace(document, tables=tuple(tables))


def _opened(path: Path) -> pdfium.PdfDocument:
    """A PDF opened with its sideways pages turned upright and its rupee fonts read as ₹, as
    Docling read it."""
    decoded = rupees_decoded(upright.upright(path))
    return pdfium.PdfDocument(decoded if isinstance(decoded, Path) else decoded.stream.getvalue())


def read_words(path: Path, pages: Sequence[int]) -> dict[int, list[line_rows.Word]]:
    """The words of these 1-based pages of a PDF, placed on each page as displayed, boxes rounded
    to a hundredth of a point."""
    pdf = _opened(path)
    try:
        out: dict[int, list[line_rows.Word]] = {}
        for page_no in pages:
            page = pdf[page_no - 1]
            left, bottom, right, top = line_rows.crop_box(page)
            placed = line_rows.on_display(
                line_rows.page_words(page), page.get_rotation(), right - left, top - bottom
            )
            out[page_no] = [
                (text, (round(a, 2), round(b, 2), round(c, 2), round(d, 2)), spaced)
                for text, (a, b, c, d), spaced in placed
            ]
        return out
    finally:
        pdf.close()


# Everything that decides a filed PDF's words: rarely changed, so kept below the re-rowing.
_WORDS_FINGERPRINT = hashlib.sha256(
    (
        "".join(
            inspect.getsource(f)
            for f in (
                line_rows.split_runs,
                line_rows.page_words,
                line_rows.crop_box,
                line_rows.displayed,
                line_rows.on_display,
                _docling_tables,
                _opened,
                read_words,
            )
        )
        + f"|{corpus.parse_fingerprint()}|{line_rows.GRID}"
    ).encode()
).hexdigest()[:12]


# Everything that decides how a filed PDF's tables are re-rowed, above its words and rendering.
_LINES_FINGERPRINT = hashlib.sha256(
    (
        inspect.getsource(line_rows)
        + "".join(inspect.getsource(f) for f in (_slice_of, with_line_rows, printed))
        + f"|{VERIFY_LINE_GAP}|{VERIFY_BAND_MIN_SHARE}|{VERIFY_WRAP_GAP}"
        + f"|{_WORDS_FINGERPRINT}|{corpus.ingest_fingerprint()}"
    ).encode()
).hexdigest()[:12]


def words_file(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> Path:
    """Where a filed PDF's words are kept, keyed by its bytes and the words fingerprint."""
    return cache_dir / f"{doc_id}-words-{upright.key(path)}-{_WORDS_FINGERPRINT}.json.gz"


def _reader() -> str:
    """`FILED_READER`, checked: the stem its re-rowed files are kept under."""
    if config.FILED_READER not in ("line_rows", "tables"):
        raise ValueError(f"FILED_READER is {config.FILED_READER!r}, not line_rows or tables")
    return "lines" if config.FILED_READER == "line_rows" else "tables"


def lines_file(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> Path:
    """Where a filed PDF re-rowed is kept, keyed by its bytes, the reader and its fingerprint."""
    reader, digest = _reader(), upright.reading_key(path)
    return cache_dir / f"{doc_id}-{reader}-{digest}-{lines_fingerprint()}.json"


def load_words_cached(
    path: Path,
    doc_id: str,
    parsed: DoclingDocument,
    cache_dir: Path = CACHE_DIR,
    read: Callable[[Path, Sequence[int]], dict[int, list[line_rows.Word]]] = read_words,
) -> dict[int, list[line_rows.Word]]:
    """The words of each page of a filed PDF that Docling found a table on (`read_words`),
    memoised on disk, gzipped; a file that does not read back is rebuilt, superseded ones swept."""
    kept = words_file(path, doc_id, cache_dir)
    if kept.exists():
        try:
            stored = json.loads(gzip.decompress(kept.read_bytes()))
            return {
                int(page): [(str(t), (b[0], b[1], b[2], b[3]), bool(s)) for t, b, s in words]
                for page, words in stored.items()
            }
        except (OSError, ValueError, TypeError, IndexError):
            kept.unlink(missing_ok=True)
    pages = sorted({item.prov[0].page_no for item in _docling_tables(parsed)})
    words = read(path, pages)
    for stale in cache_dir.glob(f"{doc_id}-words-*.json.gz"):
        stale.unlink(missing_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    partial = kept.with_suffix(".partial")
    partial.write_bytes(gzip.compress(json.dumps(words).encode()))
    partial.replace(kept)
    return words


def load_lines_cached(
    path: Path,
    doc_id: str,
    cache_dir: Path = CACHE_DIR,
    parsed: Callable[[Path, str, Path], DoclingDocument] = parse_cached,
    words: Callable[[Path, str, DoclingDocument, Path], dict[int, list[line_rows.Word]]] = (
        load_words_cached
    ),
    glyphs: Callable[[Path, Sequence[int]], Mapping[int, Sequence[Glyph]]] | None = None,
) -> Document:
    """A filed PDF as the cross-check reads it: rendered from Docling's cached reading, its tables
    re-rowed from its cached words by `FILED_READER` (`with_line_rows`, or `with_tables` with its
    glyphs), memoised on disk; a file that does not read back is rebuilt, superseded ones of the
    same reader swept."""
    kept = lines_file(path, doc_id, cache_dir)
    if kept.exists():
        try:
            return document_from_json(cast(StoredDocument, json.loads(kept.read_text("utf-8"))))
        except (json.JSONDecodeError, KeyError, TypeError):
            kept.unlink(missing_ok=True)
    reading = parsed(path, doc_id, cache_dir)
    document = assembled(doc_id, upright.on_printed(elements_of(reading), path), source=str(path))
    found = words(path, doc_id, reading, cache_dir)
    if _reader() == "lines":
        rebuilt = with_line_rows(document, reading, found)
    else:
        if glyphs is None:
            from cltrplusf.tables.lines import read_glyphs as glyphs
        from cltrplusf.tables.rules import read_fills, read_rules

        pages = sorted({item.prov[0].page_no for item in _docling_tables(reading)})
        rebuilt = with_tables(
            document,
            reading,
            found,
            glyphs(path, pages),
            read_rules(path, pages),
            read_fills(path, pages),
        )
    for stale in cache_dir.glob(f"{doc_id}-{_reader()}-*.json"):
        stale.unlink(missing_ok=True)
    write_cached(kept, rebuilt)
    return rebuilt


def words_fingerprint() -> str:
    """The hash of everything that decides a filed PDF's words."""
    return _WORDS_FINGERPRINT


def lines_fingerprint() -> str:
    """The hash of everything that decides how a filed PDF's tables are re-rowed by
    `FILED_READER`: for `tables`, its reading fingerprint and `with_tables` too."""
    if _reader() == "lines":
        return _LINES_FINGERPRINT
    from cltrplusf.tables.read import reading_fingerprint  # tables imports this module

    mine = inspect.getsource(with_tables) + reading_fingerprint()
    return hashlib.sha256(f"{_LINES_FINGERPRINT}|{mine}".encode()).hexdigest()[:12]
