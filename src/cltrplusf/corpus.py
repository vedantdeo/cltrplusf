"""Annual report PDFs into the documents a chunker splits.

Docling per page, its text, headings and tables in reading order, each page normalised, then
joined while recording the offset each page begins at, so a citation still names the right page
after extraction has reflowed the text; each table's span and cells are kept beside it. Running
headers and page numbers go by how often they repeat, since no markup survives a PDF to say what is
furniture.
"""

from __future__ import annotations

import json
import os
from collections.abc import Collection
from pathlib import Path
from typing import TypedDict, cast

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling_core.types.doc.document import DoclingDocument

from cltrplusf import parse, preparse, rendering, twins
from cltrplusf.chunk import Document, Heading, Table
from cltrplusf.config import (
    DOCLING_QUEUE_MAX_SIZE,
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


def read_elements(path: Path) -> list[list[rendering.Element]]:
    """Every page of a PDF as its elements, as Docling lays them out, read as the cache reads it
    (`reading`) but never kept."""
    return rendering.elements_of(
        twins.levelled(parse.convert(path), path), preparse.printed_pages(path)
    )


def read_pages(path: Path) -> list[str]:
    """Raw extracted text, one string per page: each page's elements, one after another."""
    return ["\n".join(element.text for element in page) for page in read_elements(path)]


def load_pdf(path: Path, doc_id: str | None = None) -> Document:
    """One PDF as a Document: read its elements, then `assembled`.

    `doc_id` defaults to the filename stem, which is what every chunk id is then built from.
    """
    return rendering.rendered(path, doc_id or path.stem, twins.levelled(parse.convert(path), path))


def parse_file(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> Path:
    """Where Docling's own reading of this PDF is kept, keyed by its bytes, the pages turned
    upright (`preparse.key`) and the parse alone."""
    return cache_dir / f"{doc_id}.{preparse.key(path)}-{parse.fingerprint()}.docling"


def _queue_capped() -> None:
    """Bounds the pages Docling holds between its pipeline stages, `DOCLING_QUEUE_MAX_SIZE`. It
    changes memory, not what a PDF turns into, so it stays out of the parse fingerprint."""
    options = parse.converter().format_to_options[InputFormat.PDF].pipeline_options
    if not isinstance(options, PdfPipelineOptions):
        raise TypeError(f"Docling's PDF options are {type(options).__name__}")
    options.queue_max_size = DOCLING_QUEUE_MAX_SIZE


def cached_parse(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> DoclingDocument:
    """`parse.convert`, memoised on disk, so a change above the parse never parses a PDF again; a
    file that does not read back is parsed again, superseded ones swept."""
    kept = parse_file(path, doc_id, cache_dir)
    if kept.exists():
        try:
            return DoclingDocument.load_from_json(kept)
        except ValueError:
            kept.unlink(missing_ok=True)
    _queue_capped()
    document = parse.convert(path)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for stale in cache_dir.glob(f"{doc_id}.*.docling"):
        stale.unlink(missing_ok=True)
    partial = kept.with_suffix(".partial")
    document.save_as_json(partial, indent=0)
    partial.replace(kept)
    return document


def reading(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> DoclingDocument:
    """Docling's reading of a PDF (`cached_parse`), each item of a twinned page kept from the copy
    where it reads level (`twins.levelled`)."""
    return twins.levelled(cached_parse(path, doc_id, cache_dir), path)


def cached_reading(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> DoclingDocument | None:
    """`reading` when the PDF was parsed before, else None; never parses."""
    kept = parse_file(path, doc_id, cache_dir)
    return twins.levelled(DoclingDocument.load_from_json(kept), path) if kept.exists() else None


def cache_file(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> Path:
    """Where this PDF's extracted text is kept, keyed by its bytes and by the ingestion code.

    Both halves matter. A company republishing a report changes the bytes; editing `normalise`
    changes the fingerprint. Either one makes this a different filename, so stale text is never
    read back — the cost of being wrong here is silent, and the cost of a spare re-parse is 30s.
    """
    return cache_dir / f"{doc_id}-{twins.reading_key(path)}-{rendering.fingerprint()}.json"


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
    (`reading`)."""
    name = doc_id or path.stem
    cached = cache_file(path, name, cache_dir)
    if cached.exists():
        try:
            stored = cast(StoredDocument, json.loads(cached.read_text(encoding="utf-8")))
            return document_from_json(stored)
        except (json.JSONDecodeError, KeyError, TypeError):
            cached.unlink(missing_ok=True)

    document = rendering.rendered(path, name, reading(path, name, cache_dir))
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
