"""A table read from the words its page prints, with Docling's cells for its box and columns."""

from __future__ import annotations

import hashlib
import inspect
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.table.table import TableItem

from cltrplusf import geometry, preparse, printed, rendering
from cltrplusf.chunk import Document
from cltrplusf.chunk import Table as DocumentTable
from cltrplusf.config import TABLE_TEXT_SHARE, TABLE_TITLE_REACH, TABLE_TITLE_SIDE
from cltrplusf.pages import Glyph, read_fills, read_glyphs, read_rules, read_words
from cltrplusf.tables import render
from cltrplusf.tables.columns import detect, detect_departing, label_edge, place
from cltrplusf.tables.header import block_heads, gutter_floor, label_right, section_row, walls
from cltrplusf.tables.lines import lines_in
from cltrplusf.tables.model import Box, Cell, Extent, Piece, Row, Rule, Table
from cltrplusf.tables.nest import nest
from cltrplusf.tables.prior import fold, states_prior_in_brackets
from cltrplusf.tables.rows import Gap, rows_of, ruled_gaps
from cltrplusf.tables.rules import fills_within, within
from cltrplusf.tables.states import (
    Context,
    Given,
    header_extent,
    inherits,
    title_above,
    title_in,
    unit_of,
    value_rights,
)
from cltrplusf.tables.text import docling_rows, text_rows
from cltrplusf.tables.text import header_lines as text_header

Key = tuple[tuple[str, ...], list[Row]]


@dataclass(frozen=True)
class Found:
    """A section of a table: its dotted index ("" at the top level), its path, the row opening it
    (the table's root at the top level) and the rows it holds."""

    index: str
    path: tuple[str, ...]
    node: Row
    rows: list[Row]


def read_table(
    page: int,
    box: Box,
    cells: Sequence[Cell],
    words: Sequence[geometry.Word],
    glyphs: Sequence[Glyph] = (),
    prior_in_brackets: bool = False,
    rules: Sequence[Rule] = (),
    fills: Sequence[Box] = (),
    context: Context | None = None,
    given: Given | None = None,
) -> Table | None:
    """The table in `box`: every word printed there, on its line and in a column, its header
    lines apart. A table of figures has its body as rows nested into sections, a block at a time
    where header lines print mid-table; a table of text (values on fewer than `TABLE_TEXT_SHARE`
    of its labelled rows, and no total adding up) is read flat by Docling's rows. With
    `prior_in_brackets`, a line of bracketed figures under a row is that row's previous year
    (`prior.fold`); `rules` and `fills` the page's drawn lines and shaded areas, kept as those
    across the box. `context`, what the table above left (`next_context`): a table printing no
    header of its own reads under its header (`states.inherits`), and the lines between the two
    may state its unit. `given`, a title and unit printed elsewhere, fill in only what the reading
    finds none of. None when no word lies in the box."""
    kept = within(rules, box)
    shaded = fills_within(fills, box)
    found = _read_table(page, box, cells, words, glyphs, prior_in_brackets, kept, shaded, context)
    if found is not None:
        found.rules = kept
        found.fills = shaded
        above = _above(box, words, glyphs, context, page)
        found.unit = (
            unit_of(found.header)
            or unit_of(above)
            or (context.unit if context is not None and found.inherited else "")
            or (given.unit if given is not None else "")
        )
        found.title = (
            title_above(above or _over(box, words, glyphs, context, page))
            or found.title
            or (given.title if given is not None else "")
        )  # never taken from the table's lines
    return found


class TableArgs(NamedTuple):
    """What `read_table` reads one table from, a chain's tables read in order."""

    page: int
    box: Box
    cells: Sequence[Cell]
    words: Sequence[geometry.Word]
    glyphs: Sequence[Glyph] = ()
    prior_in_brackets: bool = False
    rules: Sequence[Rule] = ()
    fills: Sequence[Box] = ()
    given: Given | None = None


def read_chain(tables: Sequence[TableArgs]) -> list[Table | None]:
    """Tables read in one go, top to bottom: each leaves the outside state its context, and the
    next reads under it (`read_table`)."""
    out: list[Table | None] = []
    context: Context | None = None
    for args in tables:
        found = read_table(*args[:-1], context=context, given=args.given)
        out.append(found)
        context = next_context(found, context, args.page, args.box)
    return out


def next_context(table: Table | None, context: Context | None, page: int, box: Box) -> Context:
    """What the outside state carries on below a table: its header and value columns when it
    printed a header of its own, else those it read under (none for a headerless table under
    none), and where it ended."""
    if table is not None and table.header_lines > table.inherited:
        head = table.lines[: table.header_lines]
        body = table.lines[table.header_lines :]
        rights = value_rights(body, table.label_right)
        return Context(page, box[3], tuple(tuple(line) for line in head), rights, table.unit)
    if context is not None and context.page == page:
        unit = table.unit if table is not None and table.unit else context.unit
        return Context(page, box[3], context.header, context.rights, unit)
    unit = table.unit if table is not None else ""
    return Context(page, box[3], (), (), unit)


def _above(
    box: Box,
    words: Sequence[geometry.Word],
    glyphs: Sequence[Glyph],
    context: Context | None,
    page: int,
) -> list[list[Piece]]:
    """The lines printed between the table above on the page and this one: the above state."""
    if context is None or context.page != page or context.bottom >= box[1]:
        return []
    return lines_in((-1e9, context.bottom, 1e9, box[1] - 1), words, glyphs)


def _over(
    box: Box,
    words: Sequence[geometry.Word],
    glyphs: Sequence[Glyph],
    context: Context | None,
    page: int,
) -> list[list[Piece]]:
    """The lines printed just above a table with no table above it on its page, where its title
    prints; none under a table on the same page (`_above` reads those)."""
    if context is not None and context.page == page:
        return []
    x0, top, x1, _ = box
    near = (x0 - TABLE_TITLE_SIDE, top - TABLE_TITLE_REACH, x1 + TABLE_TITLE_SIDE, top - 1)
    return lines_in(near, words, glyphs)


def _read_table(
    page: int,
    box: Box,
    cells: Sequence[Cell],
    words: Sequence[geometry.Word],
    glyphs: Sequence[Glyph] = (),
    prior_in_brackets: bool = False,
    rules: Sequence[Rule] = (),
    fills: Sequence[Box] = (),
    context: Context | None = None,
) -> Table | None:
    own = lines_in(box, words, glyphs)
    if not own:
        return None
    found = label_right(own)
    edge = label_edge(own, box) if found is None else found
    n = header_extent(own, edge, rules, fills)
    named = (
        title_in(own, edge, n, rules) if n is not None else None
    )  # copied: the line stays the header's
    carried: list[list[Piece]] = []
    if n is not None and inherits(own, edge, n, context, page):
        assert context is not None
        carried = [list(line) for line in context.header]
        n += len(carried)
    lines = [*carried, *own]
    gaps = ruled_gaps(lines, rules)
    at = docling_rows(lines, cells)
    m = text_header(at, cells)  # Docling's header: one figure in a text table makes no header
    flat, flat_departed = detect_departing(lines, m, box, edge, flat=True, rules=rules)
    flat_at = place(lines, flat)
    if n is None:
        table = _text_table(page, box, lines, flat, flat_at, at, m, edge, prior_in_brackets)
        table.departures = flat_departed
        return table
    labelled = place(lines, detect(lines, m, box, edge, rules=rules))  # label column to `edge`
    below = [r for r in rows_of(lines[m:], labelled[m:], edge, ruled=gaps[m:]) if 0 in r.cells]
    if not any(0 in r.cells for r in rows_of(lines[n:], labelled[n:], edge, ruled=gaps[n:])):
        below = []  # a body with no label column is a table of figures
    heads = [(n + a, n + b) for a, b in block_heads(lines[n:], edge)]
    skip = [i for a, b in heads for i in range(a, b)]
    spans, departed = detect_departing(lines, n, box, edge, skip, rules=rules)
    table = _figures_table(page, box, lines, spans, n, heads, edge, prior_in_brackets, gaps, rules)
    table.departures = departed
    if sum(bool(r.values) for r in below) < TABLE_TEXT_SHARE * len(below) and not _sums(table.root):
        table = _text_table(page, box, lines, flat, flat_at, at, m, edge, prior_in_brackets)
        table.departures = flat_departed
    table.inherited = len(carried)
    if named is not None:
        table.title = named[0]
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
    rules: Sequence[Rule] = (),
) -> Table:
    columns = place(lines, spans)
    prior_width = _width(columns, prior)
    blocks = [(0, n), *heads]
    pairs = zip(blocks, blocks[1:], strict=False)
    join = gutter_floor(lines)
    leads = [n] + [_lead(lines, join, end, head, rules) for (_, end), (head, _) in pairs]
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


def _lead(
    lines: Sequence[Sequence[Piece]], join: float, floor: int, head: int, rules: Sequence[Rule] = ()
) -> int:
    """Where a block begins: its header line, less the section rows (`section_row`) right above it,
    in the body under the table's header, so anywhere."""
    lead = head
    while lead > floor and section_row(
        lines[lead - 1], None, floor=join, walls=walls(lines[lead - 1], rules)
    ):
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
    `tables` module, the geometry, page readers and printed figures beneath, and every `TABLE_`
    setting."""
    from cltrplusf import config, pages
    from cltrplusf.tables import (  # module names its own functions shadow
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

    tables = (bands, columns, header, lines, model, nest, prior, render, rows, rules, states, text)
    modules = (geometry, pages, printed, *tables)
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


@dataclass(frozen=True)
class Sources:
    """What the pages of a PDF give `read_table`, by 1-based page: words, glyphs, drawn lines and
    shaded areas."""

    words: Mapping[int, Sequence[geometry.Word]]
    glyphs: Mapping[int, Sequence[Glyph]]
    rules: Mapping[int, Sequence[Rule]] = field(default_factory=dict[int, Sequence[Rule]])
    fills: Mapping[int, Sequence[Box]] = field(default_factory=dict[int, Sequence[Box]])


def sources(path: Path, pages: Sequence[int]) -> Sources:
    """The words, glyphs, drawn lines and shaded areas of these pages of a PDF."""
    return Sources(
        read_words(path, pages),
        read_glyphs(path, pages),
        read_rules(path, pages),
        read_fills(path, pages),
    )


def read_item(
    parsed: DoclingDocument, item: TableItem, found: Sources, prior: bool
) -> Table | None:
    """One Docling table read from what the page Docling read it on prints (`found`), previous
    years in brackets when `prior`; None when its box holds no word."""
    page = item.prov[0].page_no
    return read_table(
        page,
        geometry.box_of(parsed, item),
        cells_of(item, parsed.pages[page].size.height),
        found.words.get(page, ()),
        found.glyphs.get(page, ()),
        prior,
        found.rules.get(page, ()),
        found.fills.get(page, ()),
    )


def read_items(path: Path, parsed: DoclingDocument) -> list[Table | None]:
    """Each table Docling found in a PDF, in the order of the pages they print on
    (`rendering.tables_of`), read from the words of the page Docling read it on and reported on
    the page it prints on, previous years in brackets where the document says so; None for one
    whose box holds no word."""
    prior = states_prior_in_brackets(parsed)
    printed = preparse.printed_pages(path)
    items = rendering.tables_of(parsed, printed)
    found = sources(path, sorted({item.prov[0].page_no for item in items}))
    out: list[Table | None] = []
    for item in items:
        table = read_item(parsed, item, found, prior)
        if table is not None:
            page = item.prov[0].page_no
            table.page = printed.get(page, page)
        out.append(table)
    return out


def with_tables(
    document: Document, parsed: DoclingDocument, found: Sources, *, printed: Mapping[int, int]
) -> Document:
    """A rendered PDF with each table re-rowed by `read_item` from what its page prints (`found`),
    previous years in brackets where the document says so: its header lines, then its body rows in
    print order, and its unit; its captions and footnotes kept, and a table split across pages or
    holding no word left as Docling read it. `printed` is its PDF's twins. ValueError when a
    rendered table matches none of Docling's. Not yet what `filed.load_lines_cached` reads by."""
    prior = states_prior_in_brackets(parsed)
    items = rendering.tables_of(parsed, printed)
    tables: list[DocumentTable] = []
    for table, match in zip(
        document.tables, rendering.matched(document.tables, items), strict=True
    ):
        if match is None:
            raise ValueError(f"{document.doc_id}: a rendered table matches none of Docling's")
        item, start = items[match[0]], match[1]
        if len(item.prov) != 1:
            tables.append(table)
            continue
        body = rendering.table_rows(item.data)
        read = read_item(parsed, item, found, prior)
        if read is None:
            tables.append(table)
            continue
        head, rebuilt = render.grid_rows(read)
        kept = start + len(head)
        tables.append(
            replace(
                table,
                rows=table.rows[:start] + head + rebuilt + table.rows[start + len(body) :],
                header_rows=kept,
                sections=tuple(s for s in table.sections if s < kept),
                unit=read.unit,
            )
        )
    return replace(document, tables=tuple(tables))


def read_tables(path: Path, parsed: DoclingDocument) -> list[Table]:
    """Every table Docling found in a PDF, read from the PDF's own words, in Docling's order."""
    return [table for table in read_items(path, parsed) if table is not None]


def keys(table: Table, title: str) -> list[Key]:
    """The table's innermost sections, each as its path from `title` down and the rows it holds.

    A section whose own sections hold rows gets no key of its own; the rows printed directly
    under it, beside those sections, form a section at its path."""
    return [(found.path, found.rows) for found in sections(table, title)]


def sections(table: Table, title: str) -> list[Found]:
    """`keys`, each with its dotted index and the row opening it. In a table of figures every
    heading is a section, numbered in print order among its siblings, even with no rows under it."""
    return list(_walk(table.root, (title,), "", table.kind == "figures"))


def _opens(row: Row, figures: bool) -> bool:
    return bool(row.children) or (figures and row.section)


def _walk(node: Row, path: tuple[str, ...], index: str, figures: bool) -> Iterator[Found]:
    inner = [c for c in node.children if _opens(c, figures)]
    own = [c for c in node.children if not _opens(c, figures)]
    if node.total is not None:
        own.append(node.total)
    for k, c in enumerate(inner, 1):
        yield from _walk(c, (*path, c.label), f"{index}.{k}" if index else str(k), figures)
    if own or (index and not node.children):  # a heading with nothing under it still counts
        yield Found(index, path, node, own)
