"""A filed PDF's words, read as Docling read it, and its tables re-rowed by their printed lines;
both memoised on disk beside Docling's cached reading."""

from __future__ import annotations

import gzip
import hashlib
import inspect
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import cast

from docling_core.types.doc.document import DoclingDocument

from cltrplusf import (
    config,
    corpus,
    geometry,
    line_rows,
    pages,
    parse,
    preparse,
    printed,
    rendering,
    twins,
)
from cltrplusf.chunk import Document
from cltrplusf.config import VERIFY_BAND_MIN_SHARE, VERIFY_LINE_GAP, VERIFY_WRAP_GAP
from cltrplusf.corpus import CACHE_DIR, StoredDocument, document_from_json, write_cached
from cltrplusf.pages import Glyph, read_fills, read_glyphs, read_rules, read_words
from cltrplusf.rendering import rendered, tables_of
from cltrplusf.tables.read import Sources, reading_fingerprint, with_tables

Rows = tuple[tuple[str, ...], ...]


# Everything that decides a filed PDF's words: rarely changed, so kept below the re-rowing.
_WORDS_FINGERPRINT = hashlib.sha256(
    (
        "".join(inspect.getsource(m) for m in (pages, geometry))
        + "".join(
            inspect.getsource(f) for f in (preparse.opened, rendering._rendered_items, tables_of)
        )
        + f"|{parse.fingerprint()}"
    ).encode()
).hexdigest()[:12]


# Everything that decides how a filed PDF's tables are re-rowed, above its words and rendering.
_LINES_FINGERPRINT = hashlib.sha256(
    (
        "".join(inspect.getsource(m) for m in (line_rows, printed))
        + f"|{VERIFY_LINE_GAP}|{VERIFY_BAND_MIN_SHARE}|{VERIFY_WRAP_GAP}"
        + f"|{_WORDS_FINGERPRINT}|{rendering.fingerprint()}"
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
    numbers = sorted({item.prov[0].page_no for item in tables_of(parsed)})
    words = read(path, numbers)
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
    parsed: Callable[[Path, str, Path], DoclingDocument] = corpus.reading,
    words: Callable[[Path, str, DoclingDocument, Path], dict[int, list[geometry.Word]]] = (
        load_words_cached
    ),
    glyphs: Callable[[Path, Sequence[int]], Mapping[int, Sequence[Glyph]]] = read_glyphs,
) -> Document:
    """A filed PDF as the cross-check reads it: rendered from Docling's cached reading, its tables
    re-rowed from its cached words by `FILED_READER` (`line_rows.with_line_rows`, or `with_tables`
    with its glyphs), memoised on disk; a file that does not read back is rebuilt, superseded ones
    of the same reader swept."""
    kept = lines_file(path, doc_id, cache_dir)
    if kept.exists():
        try:
            return document_from_json(cast(StoredDocument, json.loads(kept.read_text("utf-8"))))
        except (json.JSONDecodeError, KeyError, TypeError):
            kept.unlink(missing_ok=True)
    reading = parsed(path, doc_id, cache_dir)
    twinned = preparse.printed_pages(path)
    document = rendered(path, doc_id, reading)
    found = words(path, doc_id, reading, cache_dir)
    if _reader() == "lines":
        rebuilt = line_rows.with_line_rows(document, reading, found, printed=twinned)
    else:
        numbers = sorted({item.prov[0].page_no for item in tables_of(reading)})
        drawn = Sources(
            found, glyphs(path, numbers), read_rules(path, numbers), read_fills(path, numbers)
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
