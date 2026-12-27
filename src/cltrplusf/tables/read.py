"""A table read from the words its page prints, with Docling's cells for its box and columns."""

from __future__ import annotations

import hashlib
import inspect
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import DocItem
from docling_core.types.doc.items.table.table import TableItem
from docling_core.types.doc.items.text import TextItem

from cltrplusf import geometry, preparse, printed, rendering
from cltrplusf.chunk import Document
from cltrplusf.chunk import Table as DocumentTable
from cltrplusf.config import (
    FURNITURE_EDGE_LINES,
    TABLE_RUNNING_LINES,
    TABLE_TEXT_SHARE,
    TABLE_TITLE_REACH,
    TABLE_TITLE_SIDE,
)
from cltrplusf.pages import Glyph, read_fills, read_glyphs, read_rules, read_words
from cltrplusf.tables import render
from cltrplusf.tables.columns import detect, detect_departing, label_edge, label_end, place
from cltrplusf.tables.header import block_heads, gutter_floor, label_right, section_row, walls
from cltrplusf.tables.lines import lines_in
from cltrplusf.tables.model import Box, Cell, Extent, Piece, Row, Rule, Table
from cltrplusf.tables.nest import nest
from cltrplusf.tables.prior import fold, states_prior_in_brackets
from cltrplusf.tables.rows import alone, rows_of, ruled_gaps
from cltrplusf.tables.rules import fills_within, straightened, within
from cltrplusf.tables.states import (
    CONTINUED,
    Context,
    Given,
    header_extent,
    inherits,
    joins,
    kinds_of,
    leaves,
    title_above,
    title_in,
    unit_line,
    unit_of,
    unnoted,
)
from cltrplusf.tables.text import docling_rows, text_rows
from cltrplusf.tables.text import header_lines as text_header

Key = tuple[tuple[str, ...], list[Row]]
_DIGITS = re.compile(r"\d+")
_CLEAR = 0.1  # points a box ends above, or opens above, the line it is cut at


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
    """The table in `box`: every word printed there, on its line and in a column, its header lines
    apart. A table of figures has its body as rows nested into sections, a block at a time where
    header lines print mid-table; a table of text (figures on fewer than `TABLE_TEXT_SHARE` of its
    labelled rows, and no total adding up) is read flat by Docling's rows. With `prior_in_brackets`,
    a line of bracketed figures under a row is that row's previous year (`prior.fold`); `rules` and
    `fills` the page's drawn lines and shaded areas, kept as those across the box, a leaning line as
    one (`rules.straightened`). `context`, what the table above left (`next_context`): a table
    printing no header of its own reads under its header (`states.inherits`), and the lines between
    the two may state its unit. `given`, a title and unit printed elsewhere, fill in only what the
    reading finds none of. None when no word lies in the box."""
    kept = straightened(within(rules, box), lines_in(box, words, glyphs))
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
    furniture: Sequence[Box] = ()  # the page's running heads, page numbers and footers
    running: frozenset[str] = frozenset()  # what the document repeats at its pages' edges


def read_box(args: TableArgs, context: Context | None = None) -> list[Table]:
    """The tables a box holds, top to bottom: usually one, read by `read_table`; where its body may
    leave (`states.leaves`), the lines below are read as the next table, if they print a header of
    their own. Empty when no word lies in the box."""
    found = read_table(*args[:8], context=context, given=args.given)
    if found is None:
        return []
    lines = found.lines[found.inherited :]
    left, top, right, bottom = args.box
    for i, j in leaves(lines, found.header_lines - found.inherited, found.label_right):
        foot, head = (min(p.box[1] for p in lines[k]) - _CLEAR for k in (i, j))
        box = (left, top, right, foot)
        upper = read_table(*args._replace(box=box)[:8], context=context, given=args.given)
        if upper is None:
            continue
        rest = args._replace(box=(left, head, right, bottom), given=None)
        below = read_box(rest, next_context(upper, context, args.page, box))
        if below and below[0].header_lines and not below[0].inherited:
            return [upper, *below]
    return [found]


def read_chain(tables: Sequence[TableArgs]) -> list[list[Table]]:
    """The tables each box holds (`read_box`), read in one go, top to bottom: each leaves the
    outside state its context, and the next reads under it. A box opening on the rest of the table
    above, from the page before (`states.joins`), adds to its `parts` and holds that table again."""
    out: list[list[Table]] = []
    context: Context | None = None
    before: TableArgs | None = None
    for args in tables:
        found = read_box(args, context)
        above = out[-1][-1] if out and out[-1] else None
        joined = False
        if above is not None and found and before is not None:
            joined = joins(above, found[0], _clear(before, args, above))
            if joined:
                above.parts.append(found[0])
        out.append([above, *found[1:]] if joined and above is not None else found)
        last = found[-1] if found else None
        context = next_context(last, context, args.page, args.box, joined and len(found) == 1)
        before = args
    return out


def _clear(before: TableArgs, args: TableArgs, table: Table) -> bool:
    """Whether the next table is a page on with only page furniture printed between the two, and
    the notes of the first, `table` (`states.unnoted`); a title
    marking itself continued, or the unit, may print again over that one."""
    if before.page != args.page - 1:
        return False
    below = lines_in((-1e9, before.box[3] + 1, 1e9, 1e9), before.words, before.glyphs)
    if unnoted(_unfurnished(below, before.furniture, _edges(args) | before.running), table):
        return False
    above = lines_in((-1e9, -1e9, 1e9, args.box[1] - 1), args.words, args.glyphs)
    kept = _unfurnished(above, args.furniture, _edges(before) | args.running)
    return all(_restated(line) for line in kept)


def _edges(args: TableArgs) -> frozenset[str]:
    """The lines at the top and foot of a box's page, and each phrase of them, digits masked:
    where its running heads, page numbers and footers print."""
    lines = lines_in((-1e9, -1e9, 1e9, 1e9), args.words, args.glyphs)
    k = TABLE_RUNNING_LINES
    edge = [*lines[:k], *lines[-k:]]
    return frozenset([_masked(" ".join(p.text for p in line)) for line in edge]) | frozenset(
        _masked(p.text) for line in edge for p in line
    )


def _unfurnished(
    lines: Sequence[Sequence[Piece]], furniture: Sequence[Box], known: frozenset[str]
) -> list[Sequence[Piece]]:
    """The lines a page prints that are not its furniture: a line is, whole or phrase by phrase,
    when inside Docling's furniture boxes or `known` as furniture, digits masked."""
    return [
        line
        for line in lines
        if _masked(" ".join(p.text for p in line)) not in known
        and not all(
            any(_mid_in(p.box, f) for f in furniture) or _masked(p.text) in known for p in line
        )
    ]


def _restated(line: Sequence[Piece]) -> bool:
    """A line a continued table prints again over its next box: its unit, or a title marking
    itself continued."""
    return unit_line(list(line)) or bool(CONTINUED.search(" ".join(p.text for p in line)))


def _masked(text: str) -> str:
    return _DIGITS.sub("#", text.strip())  # page numbers masked, as `rendering.furniture` does


def running_lines(parsed: DoclingDocument) -> frozenset[str]:
    """What a document repeats at its pages' edges (`rendering.furniture`), digits masked: running
    heads and page numbers Docling did not set aside among them."""
    pages = rendering.elements_of(parsed)
    return frozenset(rendering.furniture(["\n".join(e.text for e in page) for page in pages]))


def _mid_in(box: Box, outer: Box) -> bool:
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return outer[0] <= x <= outer[2] and outer[1] <= y <= outer[3]


def next_context(
    table: Table | None, context: Context | None, page: int, box: Box, joined: bool = False
) -> Context:
    """What the outside state carries on below a table: its header and columns when it printed a
    header of its own, those it read under when it read under any or was `joined` to the table
    printing them, else none; and where it ended. A box with no words leaves them, on its page."""
    if table is not None and not all(map(unit_line, table.header[table.inherited :])):
        lines = tuple(tuple(line) for line in table.header)
        sides = (box[0], box[2])
        columns = tuple(table.columns)
        return Context(
            page, box[3], lines, columns, table.unit, kinds_of(table), sides, table.serials
        )
    stays = context is not None and context.page == page
    if context is not None and (stays if table is None else joined or table.inherited):
        unit = table.unit if table is not None and table.unit else context.unit
        return replace(context, page=page, bottom=box[3], unit=unit)
    unit = table.unit if table is not None else ""
    return Context(page, box[3], (), (), unit)


def furniture_boxes(parsed: DoclingDocument) -> dict[int, list[Box]]:
    """The boxes of each page's furniture, by the page Docling read it on: what it reads as running
    heads, page numbers and footers, and the heads and feet a side of a spread repeats
    (`_side_heads`)."""
    out: dict[int, list[Box]] = {}
    body: dict[int, list[tuple[str, Box]]] = {}
    layers = {ContentLayer.BODY, ContentLayer.FURNITURE}
    for item, _ in parsed.iterate_items(included_content_layers=layers):
        if not isinstance(item, DocItem) or not item.prov:
            continue
        page, box = item.prov[0].page_no, geometry.box_of(parsed, item)
        if item.content_layer == ContentLayer.FURNITURE:
            out.setdefault(page, []).append(box)
        elif isinstance(item, TextItem):
            body.setdefault(page, []).append((_masked(item.text), box))
    for page, boxes in _side_heads(body).items():
        out.setdefault(page, []).extend(boxes)
    return out


def _side_heads(body: Mapping[int, Sequence[tuple[str, Box]]]) -> dict[int, list[Box]]:
    """The boxes of the text at a page's top or foot that the page two before or after prints at
    its own, at the same height: left and right pages alternate, each side with heads of its own."""
    k = FURNITURE_EDGE_LINES
    edges: dict[int, list[tuple[str, Box]]] = {}
    for page, items in body.items():
        down = sorted(items, key=lambda item: item[1][1])
        edges[page] = [*down[:k], *down[k:][-k:]]
    out: dict[int, list[Box]] = {}
    for page, items in edges.items():
        across = [*edges.get(page - 2, ()), *edges.get(page + 2, ())]
        for text, box in items:
            if any(text == t and box[1] < b[3] and b[1] < box[3] for t, b in across):
                out.setdefault(page, []).append(box)
    return out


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
    serials: bool | None = None  # under a carried header, as in the table above
    # how far right of the table above this one prints, when read under its header
    shift = None if n is None else inherits(own, n, context, page, box)
    if n is not None and shift is not None:
        assert context is not None
        carried = [[_moved(p, shift) for p in line] for line in context.header]
        serials = context.serials
        n += len(carried)
    lines = [*carried, *own]
    gaps = ruled_gaps(lines, rules)
    at = docling_rows(lines, cells)
    # Docling's header: one figure in a text table makes no header
    m = len(carried) + text_header(at[len(carried) :], cells)
    flat, flat_departed, flat_apart = detect_departing(
        lines, m, box, edge, flat=True, rules=rules, serials=serials
    )
    flat_at = place(lines, flat)
    if n is None:
        table = _text_table(page, box, lines, flat, flat_at, at, m, edge, prior_in_brackets, gaps)
        table.departures, table.serials = flat_departed, flat_apart
        return table
    labelled = place(
        lines, detect(lines, m, box, edge, rules=rules, serials=serials)
    )  # label column to `edge`
    below = [
        r
        for r in rows_of(lines[m:], labelled[m:], edge, first=m, ruled=gaps[m:], docling=at[m:])
        if 0 in r.cells
    ]
    figured = [  # whether each prints a number standing alone in a column, not among words
        any(r.values.keys() & alone(lines[i], labelled[i], edge) for i in r.lines) for r in below
    ]
    if not any(
        0 in r.cells for r in rows_of(lines[n:], labelled[n:], edge, ruled=gaps[n:], docling=at[n:])
    ):
        figured = []  # a body with no label column is a table of figures
    heads = [(n + a, n + b) for a, b in block_heads(lines[n:], edge)]
    skip = [i for a, b in heads for i in range(a, b)]
    spans, departed, apart = detect_departing(
        lines, n, box, edge, skip, rules=rules, serials=serials
    )
    if (end := label_end(spans, apart)) < spans[-1][1]:
        edge = end  # the columns are known: the labels are the label column
    table = _figures_table(
        page, box, lines, spans, n, heads, edge, prior_in_brackets, gaps, rules, at
    )
    table.departures, table.serials = departed, apart
    if sum(figured) < TABLE_TEXT_SHARE * len(figured) and not _sums(table.root):
        table = _text_table(page, box, lines, flat, flat_at, at, m, edge, prior_in_brackets, gaps)
        table.departures, table.serials = flat_departed, flat_apart
    table.inherited = len(carried)
    if named is not None:
        table.title = named[0]
    return table


def _moved(piece: Piece, x: float) -> Piece:
    """A piece printed x points to the right."""
    left, top, right, bottom = piece.box
    return replace(piece, box=(left + x, top, right + x, bottom))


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
    gaps: Sequence[bool] = (),
    rules: Sequence[Rule] = (),
    at: Sequence[int] = (),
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
        titles = (
            rows_of(lines[lead:head], columns[lead:head], edge, first=lead, docling=at[lead:head])
            if k
            else []
        )
        for row in titles:  # a figure in a block's title is part of its words ("more than 5%")
            row.values = {}
            row.label = " ".join(row.cells[c] for c in sorted(row.cells))
        ruled = gaps[start : end - 1]
        body = rows_of(
            lines[start:end],
            columns[start:end],
            edge,
            first=start,
            ruled=ruled,
            docling=at[start:end],
            rules=rules,
        )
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
        lines[lead - 1], "body", gap=join, walls=walls(lines[lead - 1], rules)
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
    gaps: Sequence[bool] = (),
) -> Table:
    rows = text_rows(lines[n:], columns[n:], at[n:], edge, first=n, ruled=gaps[n:])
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


def read_items(path: Path, parsed: DoclingDocument) -> list[list[Table]]:
    """The tables opening in each box Docling found in a PDF, in the order of the pages they print
    on (`rendering.tables_of`), read as one chain (`read_chained`) and reported on the page they
    print on; none for a box holding no word, or only the rest of the table before it."""
    printed = preparse.printed_pages(path)
    items = rendering.tables_of(parsed, printed)
    found = sources(path, sorted({item.prov[0].page_no for item in items}))
    out = _opening(read_chained(parsed, items, found))
    for item, tables in zip(items, out, strict=True):
        page = item.prov[0].page_no
        for table in tables:
            table.page = printed.get(page, page)
    return out


def _opening(reads: Sequence[Sequence[Table]]) -> list[list[Table]]:
    """The tables opening in each box, less one it continues from the box above (`read_chain`)."""
    return [
        [t for t in tables if not (k and any(t is u for u in reads[k - 1]))]
        for k, tables in enumerate(reads)
    ]


def read_chained(
    parsed: DoclingDocument, items: Sequence[TableItem], found: Sources
) -> list[list[Table]]:
    """Docling's tables of a PDF read top to bottom as one chain (`read_chain`), each from what
    the page Docling read it on prints, previous years in brackets where the document says so; a
    box continuing the table above holds that table again."""
    prior = states_prior_in_brackets(parsed)
    furniture = furniture_boxes(parsed)
    running = running_lines(parsed)
    args: list[TableArgs] = []
    for item in items:
        page = item.prov[0].page_no
        args.append(
            TableArgs(
                page,
                geometry.box_of(parsed, item),
                cells_of(item, parsed.pages[page].size.height),
                found.words.get(page, ()),
                found.glyphs.get(page, ()),
                prior,
                found.rules.get(page, ()),
                found.fills.get(page, ()),
                None,
                furniture.get(page, ()),
                running,
            )
        )
    return read_chain(args)


def with_tables(
    document: Document, parsed: DoclingDocument, found: Sources, *, printed: Mapping[int, int]
) -> Document:
    """A rendered PDF with each table re-rowed from what its page prints (`found`), read as one
    chain (`read_chained`): its header lines, then its body rows in print order, and its unit; its
    captions and footnotes kept. A table continued on the boxes after it holds them all, and those
    are dropped; the tables a box holds below its first follow it (`render.stacked_rows`); one
    Docling joined across pages, or holding no word, is left as Docling read it. `printed` is its
    PDF's twins. ValueError when a rendered table matches none of Docling's. Not yet what
    `filed.load_lines_cached` reads by."""
    items = rendering.tables_of(parsed, printed)
    reads = read_chained(parsed, items, found)
    opening = _opening(reads)
    tables: list[DocumentTable] = []
    for table, match in zip(
        document.tables, rendering.matched(document.tables, items), strict=True
    ):
        if match is None:
            raise ValueError(f"{document.doc_id}: a rendered table matches none of Docling's")
        item, start = items[match[0]], match[1]
        own = opening[match[0]]
        if reads[match[0]] and not own:
            continue  # a later box of the table above, read with it
        if len(item.prov) != 1 or not own:
            tables.append(table)
            continue
        body = rendering.table_rows(item.data)
        head, rebuilt = render.stacked_rows(own)
        kept = start + len(head)
        tables.append(
            replace(
                table,
                rows=table.rows[:start] + head + rebuilt + table.rows[start + len(body) :],
                header_rows=kept,
                sections=tuple(s for s in table.sections if s < kept),
                unit=own[0].unit,
            )
        )
    return replace(document, tables=tuple(tables))


def read_tables(path: Path, parsed: DoclingDocument) -> list[Table]:
    """Every table in the boxes Docling found in a PDF, read from the PDF's own words, in order."""
    return [table for tables in read_items(path, parsed) for table in tables]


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
