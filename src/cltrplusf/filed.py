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
from typing import cast

from docling_core.types.doc.document import DoclingDocument

from cltrplusf import config, corpus, geometry, line_rows, preparse, printed, twins
from cltrplusf.chunk import Document, Table
from cltrplusf.config import VERIFY_BAND_MIN_SHARE, VERIFY_LINE_GAP, VERIFY_WRAP_GAP
from cltrplusf.corpus import (
    CACHE_DIR,
    StoredDocument,
    assembled,
    document_from_json,
    elements_of,
    matched,
    parse_cached,
    table_rows,
    tables_of,
    write_cached,
)
from cltrplusf.tables.lines import Glyph, read_glyphs, read_words
from cltrplusf.tables.read import Sources, reading_fingerprint, with_tables
from cltrplusf.tables.rules import read_fills, read_rules

Rows = tuple[tuple[str, ...], ...]


def with_line_rows(
    document: Document,
    parsed: DoclingDocument,
    words: Mapping[int, Sequence[geometry.Word]],
    *,
    printed: Mapping[int, int],
) -> Document:
    """A rendered PDF with each table's body re-rowed from its printed lines (`line_rows`), given
    the words of each page with a table; its captions, footnotes and Docling's header rows kept,
    and a table it cannot re-row left as Docling read it. ValueError when a rendered table
    matches none of Docling's."""
    items = tables_of(parsed, printed)
    tables: list[Table] = []
    for table, match in zip(document.tables, matched(document.tables, items), strict=True):
        if match is None:
            raise ValueError(f"{document.doc_id}: a rendered table matches none of Docling's")
        item, start = items[match[0]], match[1]
        body = table_rows(item.data)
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


# Everything that decides a filed PDF's words: rarely changed, so kept below the re-rowing.
_WORDS_FINGERPRINT = hashlib.sha256(
    (
        "".join(
            inspect.getsource(f)
            for f in (
                geometry.split_runs,
                geometry.page_words,
                geometry.crop_box,
                geometry.displayed,
                geometry.on_display,
                corpus._rendered_items,
                tables_of,
                preparse.opened,
                read_words,
            )
        )
        + f"|{corpus.parse_fingerprint()}|{geometry.GRID}"
    ).encode()
).hexdigest()[:12]


# Everything that decides how a filed PDF's tables are re-rowed, above its words and rendering.
_LINES_FINGERPRINT = hashlib.sha256(
    (
        inspect.getsource(line_rows)
        + "".join(
            inspect.getsource(f)
            for f in (corpus._slice_of, corpus.matched, with_line_rows, printed)
        )
        + f"|{VERIFY_LINE_GAP}|{VERIFY_BAND_MIN_SHARE}|{VERIFY_WRAP_GAP}"
        + f"|{_WORDS_FINGERPRINT}|{corpus.ingest_fingerprint()}"
    ).encode()
).hexdigest()[:12]


def words_file(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> Path:
    """Where a filed PDF's words are kept, keyed by its bytes and the words fingerprint."""
    return cache_dir / f"{doc_id}-words-{preparse.key(path)}-{_WORDS_FINGERPRINT}.json.gz"


def _reader() -> str:
    """`FILED_READER`, checked: the stem its re-rowed files are kept under."""
    if config.FILED_READER not in ("line_rows", "tables"):
        raise ValueError(f"FILED_READER is {config.FILED_READER!r}, not line_rows or tables")
    return "lines" if config.FILED_READER == "line_rows" else "tables"


def lines_file(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> Path:
    """Where a filed PDF re-rowed is kept, keyed by its bytes, the reader and its fingerprint."""
    reader, digest = _reader(), twins.reading_key(path)
    return cache_dir / f"{doc_id}-{reader}-{digest}-{lines_fingerprint()}.json"


def load_words_cached(
    path: Path,
    doc_id: str,
    parsed: DoclingDocument,
    cache_dir: Path = CACHE_DIR,
    read: Callable[[Path, Sequence[int]], dict[int, list[geometry.Word]]] = read_words,
) -> dict[int, list[geometry.Word]]:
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
    pages = sorted({item.prov[0].page_no for item in tables_of(parsed)})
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
    words: Callable[[Path, str, DoclingDocument, Path], dict[int, list[geometry.Word]]] = (
        load_words_cached
    ),
    glyphs: Callable[[Path, Sequence[int]], Mapping[int, Sequence[Glyph]]] = read_glyphs,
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
    twinned = preparse.printed_pages(path)
    document = assembled(doc_id, elements_of(reading, twinned), source=str(path))
    found = words(path, doc_id, reading, cache_dir)
    if _reader() == "lines":
        rebuilt = with_line_rows(document, reading, found, printed=twinned)
    else:
        pages = sorted({item.prov[0].page_no for item in tables_of(reading)})
        drawn = Sources(
            found, glyphs(path, pages), read_rules(path, pages), read_fills(path, pages)
        )
        rebuilt = with_tables(document, reading, drawn, printed=twinned)
    for stale in cache_dir.glob(f"{doc_id}-{_reader()}-*.json"):
        stale.unlink(missing_ok=True)
    write_cached(kept, rebuilt)
    return rebuilt


def words_fingerprint() -> str:
    """The hash of everything that decides a filed PDF's words."""
    return _WORDS_FINGERPRINT


def lines_fingerprint() -> str:
    """The hash of everything that decides how a filed PDF's tables are re-rowed by
    `FILED_READER`: for `tables`, its reading fingerprint too."""
    if _reader() == "lines":
        return _LINES_FINGERPRINT
    return hashlib.sha256(f"{_LINES_FINGERPRINT}|{reading_fingerprint()}".encode()).hexdigest()[:12]
