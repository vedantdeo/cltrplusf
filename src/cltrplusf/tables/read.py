"""A table read from the words its page prints, with Docling's cells for its box and columns."""

from __future__ import annotations

import hashlib
import inspect
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.table.table import TableItem

from cltrplusf import filed, line_rows
from cltrplusf.config import TABLE_TEXT_SHARE
from cltrplusf.tables.columns import detect, label_edge, place
from cltrplusf.tables.header import block_heads, label_right, one_phrase
from cltrplusf.tables.lines import Glyph, lines_in, read_glyphs
from cltrplusf.tables.model import Box, Cell, Extent, Piece, Row, Rule, Table
from cltrplusf.tables.nest import nest
from cltrplusf.tables.prior import fold, states_prior_in_brackets
from cltrplusf.tables.rows import Gap, rows_of, ruled_gaps
from cltrplusf.tables.rules import fills_within, read_fills, read_rules, within
from cltrplusf.tables.states import header_extent
from cltrplusf.tables.text import docling_rows, text_rows
from cltrplusf.tables.text import header_lines as text_header

Key = tuple[tuple[str, ...], list[Row]]


def read_table(
    page: int,
    box: Box,
    cells: Sequence[Cell],
    words: Sequence[line_rows.Word],
    glyphs: Sequence[Glyph] = (),
    prior_in_brackets: bool = False,
    rules: Sequence[Rule] = (),
    fills: Sequence[Box] = (),
) -> Table | None:
    """The table in `box`: every word printed there, on its line and in a column, its header
    lines apart. A table of figures has its body as rows nested into sections, a block at a time
    where header lines print mid-table; a table of text (values on fewer than `TABLE_TEXT_SHARE`
    of its labelled rows, and no total adding up) is read flat by Docling's rows. With
    `prior_in_brackets`, a line of bracketed figures under a row is that row's previous year
    (`prior.fold`); `rules` and `fills` the page's drawn lines and shaded areas, kept as those
    across the box. None when no word lies in the box."""
    kept = within(rules, box)
    shaded = fills_within(fills, box)
    found = _read_table(page, box, cells, words, glyphs, prior_in_brackets, kept, shaded)
    if found is not None:
        found.rules = kept
        found.fills = shaded
    return found


def _read_table(
    page: int,
    box: Box,
    cells: Sequence[Cell],
    words: Sequence[line_rows.Word],
    glyphs: Sequence[Glyph] = (),
    prior_in_brackets: bool = False,
    rules: Sequence[Rule] = (),
    fills: Sequence[Box] = (),
) -> Table | None:
    lines = lines_in(box, words, glyphs)
    if not lines:
        return None
    gaps = ruled_gaps(lines, rules)
    found = label_right(lines)
    edge = label_edge(lines, box) if found is None else found
    n = header_extent(lines, edge, rules, fills)
    at = docling_rows(lines, cells)
    m = text_header(at, cells)  # Docling's header: one figure in a text table makes no header
    flat = detect(lines, m, box, edge, flat=True)
    flat_at = place(lines, flat)
    if n is None:
        return _text_table(page, box, lines, flat, flat_at, at, m, edge, prior_in_brackets)
    labelled = place(lines, detect(lines, m, box, edge))  # the label column to `edge`
    below = [r for r in rows_of(lines[m:], labelled[m:], edge, ruled=gaps[m:]) if 0 in r.cells]
    if not any(0 in r.cells for r in rows_of(lines[n:], labelled[n:], edge, ruled=gaps[n:])):
        below = []  # a body with no label column is a table of figures
    heads = [(n + a, n + b) for a, b in block_heads(lines[n:], edge)]
    skip = [i for a, b in heads for i in range(a, b)]
    spans = detect(lines, n, box, edge, skip)
    table = _figures_table(page, box, lines, spans, n, heads, edge, prior_in_brackets, gaps)
    if sum(bool(r.values) for r in below) < TABLE_TEXT_SHARE * len(below) and not _sums(table.root):
        return _text_table(page, box, lines, flat, flat_at, at, m, edge, prior_in_brackets)
    return table


def _width(columns: Sequence[Sequence[int]], prior: bool) -> int:
    """With previous years in brackets, where their columns start; else 0, folding nothing."""
    return 1 + max((c for line in columns for c in line), default=0) if prior else 0


def _sums(node: Row) -> bool:
    """Whether any total in the tree adds up: a table of figures, however few its value rows."""
    return (node.total is not None and node.checked == "sum") or any(map(_sums, node.children))


def _figures_table(
    page: int,
    box: Box,
    lines: list[list[Piece]],
    spans: list[Extent],
    n: int,
    heads: list[tuple[int, int]],
    edge: float,
    prior: bool = False,
    gaps: Sequence[Gap] = (),
) -> Table:
    columns = place(lines, spans)
    prior_width = _width(columns, prior)
    blocks = [(0, n), *heads]
    pairs = zip(blocks, blocks[1:], strict=False)
    leads = [n] + [_lead(lines, edge, end, head) for (_, end), (head, _) in pairs]
    rows: list[Row] = []
    root = Row("", {}, {}, 0.0, False, [])
    for k, (lead, (head, start)) in enumerate(zip(leads, blocks, strict=True)):
        end = leads[k + 1] if k + 1 < len(blocks) else len(lines)
        titles = rows_of(lines[lead:head], columns[lead:head], edge, first=lead) if k else []
        for row in titles:  # a figure in a block's title is part of its words ("more than 5%")
            row.values = {}
            row.label = " ".join(row.cells[c] for c in sorted(row.cells))
        ruled = gaps[start : end - 1]
        body = rows_of(lines[start:end], columns[start:end], edge, first=start, ruled=ruled)
        if prior_width:
            body = fold(body, prior_width)
        for row in titles + body:
            row.block = k
        rows.extend(titles + body)
        tree = nest(body).children
        if titles:
            titles[-1].children = tree  # the block's title holds every row of the block
            tree = titles
        root.children.extend(tree)
    return Table(page, box, lines, n, edge, rows, root, "figures", blocks, spans)


def _lead(lines: Sequence[Sequence[Piece]], edge: float, floor: int, head: int) -> int:
    """Where a block begins: its header line, less the one-phrase labels right above it."""
    lead = head
    while lead > floor and one_phrase(lines[lead - 1], edge):
        lead -= 1
    return lead


def _text_table(
    page: int,
    box: Box,
    lines: list[list[Piece]],
    spans: list[Extent],
    columns: list[list[int]],
    at: list[int],
    n: int,
    edge: float,
    prior: bool = False,
) -> Table:
    rows = text_rows(lines[n:], columns[n:], at[n:], edge, first=n)
    prior_width = _width(columns, prior)
    if prior_width:
        rows = fold(rows, prior_width)
    root = Row("", {}, {}, 0.0, False, [], children=list(rows))
    return Table(page, box, lines, n, edge, rows, root, "text", [(0, n)], spans)


def reading_fingerprint() -> str:
    """The hash of everything that decides a reading and how it is printed and scored: every
    `tables` module and every `TABLE_` setting."""
    from cltrplusf import config
    from cltrplusf.tables import (
        bands,
        columns,
        header,
        lines,
        model,
        nest,
        prior,
        render,
        rows,
        rules,
        states,
        text,
    )

    modules = (bands, columns, header, lines, model, nest, prior, render, rows, rules, states, text)
    source = "".join(inspect.getsource(m) for m in (*modules, sys.modules[__name__]))
    settings = sorted((k, v) for k, v in vars(config).items() if k.startswith("TABLE_"))
    return hashlib.sha256(f"{source}|{settings}".encode()).hexdigest()[:12]


def cells_of(item: TableItem, height: float) -> list[Cell]:
    """A Docling table's cells, boxed on a page `height` points tall as displayed."""
    return [
        Cell(
            c.text,
            c.start_row_offset_idx,
            c.start_col_offset_idx,
            c.end_row_offset_idx,
            c.end_col_offset_idx,
            c.bbox.to_top_left_origin(height).as_tuple() if c.bbox else None,
            c.column_header,
        )
        for c in item.data.table_cells
    ]


def read_items(path: Path, parsed: DoclingDocument) -> list[Table | None]:
    """Each table Docling found in a PDF, in Docling's order (`filed._docling_tables`), read from
    the PDF's own words, previous years in brackets where the document says so; None for one
    whose box holds no word."""
    prior = states_prior_in_brackets(parsed)
    items = filed._docling_tables(parsed)
    pages = sorted({item.prov[0].page_no for item in items})
    words = filed.read_words(path, pages)
    glyphs = read_glyphs(path, pages)
    drawn = read_rules(path, pages)
    shaded = read_fills(path, pages)
    out: list[Table | None] = []
    for item in items:
        page = item.prov[0].page_no
        height = parsed.pages[page].size.height
        box = item.prov[0].bbox.to_top_left_origin(height).as_tuple()
        cells = cells_of(item, height)
        found = read_table(
            page,
            box,
            cells,
            words.get(page, []),
            glyphs.get(page, []),
            prior,
            drawn.get(page, ()),
            shaded.get(page, ()),
        )
        out.append(found)
    return out


def read_tables(path: Path, parsed: DoclingDocument) -> list[Table]:
    """Every table Docling found in a PDF, read from the PDF's own words, in Docling's order."""
    return [table for table in read_items(path, parsed) if table is not None]


def keys(table: Table, title: str) -> list[Key]:
    """The table's innermost sections, each as its path from `title` down and the rows it holds.

    A section whose own sections hold rows gets no key of its own; the rows printed directly
    under it, beside those sections, form a section at its path."""
    return [(path, rows) for path, _, rows in sections(table, title)]


def sections(table: Table, title: str) -> list[tuple[tuple[str, ...], Row, list[Row]]]:
    """`keys`, each with the row opening its section (the table's root at the top level)."""
    return list(_walk(table.root, (title,)))


def _walk(node: Row, path: tuple[str, ...]) -> Iterator[tuple[tuple[str, ...], Row, list[Row]]]:
    inner = [c for c in node.children if c.children]
    own = [c for c in node.children if not c.children]
    if node.total is not None:
        own.append(node.total)
    for c in inner:
        yield from _walk(c, (*path, c.label))
    if own:
        yield path, node, own
