"""Section search: the keyed search finds a report's best chunks, then the table rows they print
are reranked by their path ("table › section › row label · years"), and each comes back with its
innermost section (`tables.keys`) and the chunk that prints it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from docling_core.types.doc.document import DoclingDocument

from cltrplusf import corpus, filed, preparse, tables, twins
from cltrplusf.chunk import Chunk, Document, Inventory, Table, squeeze
from cltrplusf.config import SECTION_CHUNKS, SECTION_ROWS
from cltrplusf.corpus import CACHE_DIR, parse_file, table_rows
from cltrplusf.embed import Embedder
from cltrplusf.keys import column_headers, keyed_search, table_context, years_in
from cltrplusf.rank import Ranker, Scope
from cltrplusf.rerank import LocalReranker, Reranker
from cltrplusf.tables.model import Checked

_TABLE = "[Table"
_PATH = " › "

Reading = Callable[[Path, str], DoclingDocument | None]


@dataclass(frozen=True)
class SectionRow:
    """One body row: its label, its printed cells by column, the chunk printing it, and its key."""

    label: str
    cells: Mapping[int, str]
    chunk_id: str
    key: str


@dataclass(frozen=True)
class Section:
    """An innermost section of one table: its path from the table's title, its dotted index in the
    table's tree ("" at the top level; never in `key`, which the models read), the years its
    columns name (its own block's, under a header printed mid-table), how its total was placed
    (None at a table's top level), and its rows in print order, none for an empty heading."""

    id: str
    doc_id: str
    page: int
    path: tuple[str, ...]
    index: str
    years: tuple[str, ...]
    checked: Checked | None
    rows: tuple[SectionRow, ...]
    key: str


@dataclass(frozen=True)
class RowHit:
    """A row found, its section, and the reranker's score for it."""

    row: SectionRow
    section: Section
    score: float


def _when(years: Sequence[str]) -> str:
    return f" · {', '.join(years)}" if years else ""


def _years(reading: tables.Table, block: int) -> tuple[str, ...]:
    """The years a later block's own header names; nothing for the first block, whose years are
    Docling's column headings."""
    if block == 0:
        return ()
    return tuple(years_in([p.text for line in reading.block_header(block) for p in line]))


def row_home(row: tables.Row, pieces: Sequence[Chunk], printed: Sequence[str]) -> str:
    """The piece of a split table printing every cell of the row, else its label, else the first."""
    wanted = [squeeze(row.cells[c]) for c in sorted(row.cells) if row.cells[c].strip()]
    label = squeeze(row.label)
    for needles in (wanted, [label] if label else []):
        for piece, text in zip(pieces, printed, strict=True):
            if all(needle in text for needle in needles):
                return piece.id
    return pieces[0].id


def paired(
    document: Document,
    parsed: DoclingDocument,
    read: Sequence[tables.Table | None],
    *,
    printed: Mapping[int, int],
) -> tuple[list[tuple[Table, tables.Table]], int]:
    """Each of the document's tables with its reading from the printed words (`read`, in Docling's
    order, `printed` its PDF's twins), and how many found no reading: Docling's rows not in it, or
    a box holding no word."""
    items = corpus.tables_of(parsed, printed)
    out: list[tuple[Table, tables.Table]] = []
    skipped, k = 0, 0
    for table in document.tables:
        j = k
        while j < len(items) and filed._slice_of(table.rows, table_rows(items[j].data)) is None:
            j += 1
        reading = read[j] if j < len(items) else None
        if reading is None:
            skipped += 1
            continue
        out.append((table, reading))
        k = j + 1
    return out, skipped


def build_sections(
    document: Document, chunks: Inventory, readings: Sequence[tuple[Table, tables.Table]]
) -> list[Section]:
    """Every innermost section of each paired table, its rows mapped to the chunks printing them.
    A table no chunk prints is left out."""
    own = [c for c in chunks.chunks if c.doc_id == document.doc_id and c.text.startswith(_TABLE)]
    out: list[Section] = []
    for table, reading in readings:
        pieces = [c for c in own if table.start <= c.start < table.end]
        if not pieces:
            continue
        printed = [squeeze(piece.text) for piece in pieces]
        title = table_context(pieces[0].text.split("\n", 1)[0]) or f"Table p.{reading.page}"
        table_years = tuple(years_in(column_headers(table)))
        for found in tables.sections(reading, title):
            path, rows = found.path, found.rows
            years = _years(reading, rows[0].block if rows else found.node.block) or table_years
            out.append(
                Section(
                    id=f"{document.doc_id}#s{len(out):05d}",
                    doc_id=document.doc_id,
                    page=reading.page,
                    path=path,
                    index=found.index,
                    years=years,
                    checked=None if found.node is reading.root else found.node.checked,
                    rows=tuple(
                        SectionRow(
                            row.label,
                            dict(row.cells),
                            row_home(row, pieces, printed),
                            _PATH.join((*path, row.label or "total")) + _when(years),
                        )
                        for row in rows
                    ),
                    key=_PATH.join(path) + _when(years),
                )
            )
    return out


@dataclass(frozen=True)
class SectionIndex:
    """The keyed search's best chunks, then the rows they print reranked, each with its section."""

    sections: Mapping[str, Section]
    rows_in: Mapping[str, Sequence[tuple[SectionRow, Section]]]  # chunk id -> rows it prints
    base: Ranker
    reranker: Reranker
    skipped: int = 0
    chunks: int = SECTION_CHUNKS

    def search(self, query: str, k: int = SECTION_ROWS, *, doc_id: Scope = None) -> list[RowHit]:
        """The best `k` rows printed in the base's best `chunks` chunks, by the reranker, ties kept
        in the base's order. Nothing when those chunks print no table row."""
        hits = self.base.rank(query, self.chunks, doc_id=doc_id)
        rows = [pair for hit in hits for pair in self.rows_in.get(hit.chunk_id, ())]
        if not rows:
            return []
        scores = self.reranker.scores(query, [row.key for row, _ in rows])
        order = sorted(range(len(rows)), key=lambda i: (-scores[i], i))
        return [RowHit(rows[i][0], rows[i][1], scores[i]) for i in order[:k]]


def cached_reading(path: Path, doc_id: str, cache_dir: Path = CACHE_DIR) -> DoclingDocument | None:
    """Docling's cached reading of a PDF, or None when it was never parsed; never parses."""
    kept = parse_file(path, doc_id, cache_dir)
    return twins.levelled(DoclingDocument.load_from_json(kept), path) if kept.exists() else None


def section_search(
    name: str,
    documents: Sequence[Document],
    *,
    cache: bool,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
    reading: Reading = cached_reading,
    read: Callable[[Path, DoclingDocument], list[tables.Table | None]] = tables.read_items,
) -> tuple[Inventory, SectionIndex]:
    """`keyed_search` over `documents`, with their tables read by section from each PDF's printed
    words and Docling's cached reading; a document never parsed is a ValueError. Loads the local
    models unless handed them."""
    model = reranker if reranker is not None else LocalReranker()
    chunks, ranker = keyed_search(name, documents, cache=cache, embedder=embedder, reranker=model)
    found: list[Section] = []
    skipped = 0
    for document in documents:
        path = Path(document.source)
        parsed = reading(path, document.doc_id)
        if parsed is None:
            raise ValueError(f"{document.doc_id}: no cached Docling reading of {path}")
        found_tables = read(path, parsed)
        pairs, missed = paired(document, parsed, found_tables, printed=preparse.printed_pages(path))
        skipped += missed
        found.extend(build_sections(document, chunks, pairs))
    rows_in: dict[str, list[tuple[SectionRow, Section]]] = {}
    for section in found:
        for row in section.rows:
            rows_in.setdefault(row.chunk_id, []).append((row, section))
    index = SectionIndex({s.id: s for s in found}, rows_in, ranker, model, skipped)
    return chunks, index
