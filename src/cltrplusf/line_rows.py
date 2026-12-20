"""A filed PDF's tables re-rowed by where their printed lines sit: Docling keeps each table's box,
columns and header rows, and each body row is one printed line of the PDF's own text."""

from __future__ import annotations

import re
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.table.table import TableItem

from cltrplusf import rendering
from cltrplusf.chunk import Document, Table
from cltrplusf.config import VERIFY_BAND_MIN_SHARE, VERIFY_LINE_GAP, VERIFY_WRAP_GAP
from cltrplusf.geometry import Box, Word, joined, mid_y, printed_lines, union
from cltrplusf.printed import ENUMERATOR, NIL, figure_row, figures_only, is_figure, split_figures

Rows = tuple[tuple[str, ...], ...]

SEPARATOR = re.compile(r"(?<=\d)\s*([,.])\s*(?=\d)")  # 17 , 009 as an OCR layer prints it


@dataclass(frozen=True)
class Layout:
    """What Docling settled about a table: its box, how many of its rows are header, where its
    body begins, each column's left and right edge, each header cell's row, column, span and box,
    and the columns whose body cells are mostly words."""

    box: Box
    header: int
    body_top: float
    columns: dict[int, tuple[float, float]]
    width: int
    cells: tuple[tuple[int, int, int, Box], ...] = ()
    text: frozenset[int] = frozenset()


def layout(item: TableItem, rows: Rows, height: float) -> Layout | None:
    """A Docling table's layout; None for one split across pages, with no row of two figures, or
    with under two placed columns. Its header is every row above its first of two figures."""
    if len(item.prov) != 1:
        return None
    first = next((i for i, row in enumerate(rows) if figure_row(row)), None)
    if first is None:
        return None
    tops: list[float] = []
    edges: dict[int, list[tuple[float, float]]] = {}
    cells: list[tuple[int, int, int, Box]] = []
    for cell in item.data.table_cells:
        if cell.bbox is None or not cell.text.strip():
            continue
        box = cell.bbox.to_top_left_origin(height)
        if cell.start_row_offset_idx >= first:
            tops.append(box.t)
        elif cell.start_row_offset_idx >= 0 and cell.start_col_offset_idx >= 0:
            span = cell.end_col_offset_idx - cell.start_col_offset_idx
            cells.append(
                (cell.start_row_offset_idx, cell.start_col_offset_idx, span, box.as_tuple())
            )
        if cell.col_span == 1:
            edges.setdefault(cell.start_col_offset_idx, []).append((box.l, box.r))
    if not tops or len(edges) < 2:
        return None
    columns = {
        j: (statistics.median(a for a, _ in spans), statistics.median(b for _, b in spans))
        for j, spans in edges.items()
    }
    box = item.prov[0].bbox.to_top_left_origin(height).as_tuple()
    filled: dict[int, list[str]] = {}
    for row in rows[first:]:
        for j, c in enumerate(row):
            if c:
                filled.setdefault(j, []).append(c)
    text = frozenset(j for j, cs in filled.items() if sum(map(figures_only, cs)) * 2 < len(cs))
    return Layout(
        box, first, min(tops) - 1, columns, item.data.num_cols, tuple(sorted(cells)), text
    )


def _upright(words: Sequence[Word]) -> bool:
    """Whether most words of three or more characters are taller than wide: text run up or down
    the page as displayed."""
    long = [box for text, box, _ in words if len(text) >= 3]
    return sum(b[3] - b[1] > b[2] - b[0] for b in long) * 2 > len(long)


def bands(
    lines: Sequence[Sequence[tuple[str, Box]]],
    height: float,
    min_share: float,
    text: Sequence[tuple[float, float]] = (),
) -> list[tuple[float, float]]:
    """A table body's figure columns as printed, left to right: its figures clustered by right
    edge, neighbours never sharing a line joined, and one on under `min_share` of the lines with
    figures dropped, as is one centred in a `text` column or on fewer lines of two that overlap;
    each spans its figures."""
    figures = sorted(
        ((i, box) for i, line in enumerate(lines) for word, box in line if figures_only(word)),
        key=lambda f: f[1][2],
    )
    clusters: list[list[tuple[int, Box]]] = []
    for figure in figures:
        if clusters and figure[1][2] - clusters[-1][-1][1][2] <= height:
            clusters[-1].append(figure)
        else:
            clusters.append([figure])
    joined_up: list[list[tuple[int, Box]]] = []
    for cluster in clusters:
        if joined_up:
            last = joined_up[-1]
            apart = {i for i, _ in last}.isdisjoint(i for i, _ in cluster)
            mine, theirs = _extent(cluster), _extent(last)
            if apart and mine[0] < theirs[1] and theirs[0] < mine[1]:
                last.extend(cluster)
                continue
        joined_up.append(cluster)
    least = max(2, min_share * len({i for i, _ in figures}))
    kept = sorted(
        (_extent(c), len({i for i, _ in c}))
        for c in joined_up
        if len({i for i, _ in c}) >= least
        and not any(a <= sum(_extent(c)) / 2 <= b for a, b in text)
    )
    while (
        clash := next((k for k in range(len(kept) - 1) if kept[k][0][1] > kept[k + 1][0][0]), None)
    ) is not None:
        del kept[clash if kept[clash][1] < kept[clash + 1][1] else clash + 1]
    return [span for span, _ in kept]


def _extent(figures: Sequence[tuple[int, Box]]) -> tuple[float, float]:
    return min(b[0] for _, b in figures), max(b[2] for _, b in figures)


def _apart(box: Box, span: tuple[float, float]) -> float:
    """How far a box lies from a column's edges; less than zero by as much as they overlap."""
    return max(span[0], box[0]) - min(span[1], box[2])


@dataclass(frozen=True)
class Grid:
    """A table's printed columns left to right: its figure columns (`bands`) and each of Docling's
    columns holding none, as a text column, by the Docling column it was."""

    spans: tuple[tuple[float, float], ...]
    figures: tuple[int, ...]
    text: dict[int, int]

    @property
    def width(self) -> int:
        return len(self.spans)

    def place(self, text: str, box: Box) -> int:
        """The column a piece of text prints in: the figure column it overlaps, a figure, or holds
        the middle of; a word left of every figure its nearest text column there; else the
        nearest column."""
        middle = (box[0] + box[2]) / 2
        bands = [(_apart(box, self.spans[k]), k) for k in self.figures]
        if is_figure(text) and (best := min(bands))[0] < 0:
            return best[1]
        inside = [k for k in self.figures if self.spans[k][0] <= middle <= self.spans[k][1]]
        if inside:
            return inside[0]
        left = self.labels()
        if middle < self.spans[self.figures[0]][0] and left:
            return min(left, key=lambda k: _apart(box, self.spans[k]))
        return min(range(len(self.spans)), key=lambda k: _apart(box, self.spans[k]))

    def labels(self) -> list[int]:
        """The text columns left of every figure column."""
        first = self.spans[self.figures[0]][0]
        return [k for k in self.text.values() if self.spans[k][1] <= first + 2]

    def covered(self, left: float, right: float) -> list[int]:
        """The figure columns whose middles lie between `left` and `right`."""
        return [
            k
            for k in self.figures
            if left - 2 <= (self.spans[k][0] + self.spans[k][1]) / 2 <= right + 2
        ]

    def nearest_figures(self, box: Box) -> int:
        middle = (box[0] + box[2]) / 2
        return min(self.figures, key=lambda k: abs(middle - sum(self.spans[k]) / 2))


def grid_of(table: Layout, figures: list[tuple[float, float]]) -> Grid:
    """The printed columns of a table with these figure columns and Docling's columns of words;
    one text column across its left when Docling placed none there."""
    middles = [(a + b) / 2 for a, b in figures]
    text = {
        j: e
        for j, e in table.columns.items()
        if j in table.text and not any(e[0] <= m <= e[1] for m in middles)
    }
    if not any(b <= figures[0][0] + 2 for _, b in text.values()):
        text[-1] = (table.box[0], figures[0][0])
    placed = sorted(
        [(e, "text", j) for j, e in text.items()]
        + [(e, "figure", k) for k, e in enumerate(figures)]
    )
    return Grid(
        tuple(e for e, _, _ in placed),
        tuple(i for i, (_, kind, _) in enumerate(placed) if kind == "figure"),
        {j: i for i, (_, kind, j) in enumerate(placed) if kind == "text"},
    )


def header_rows(header: Rows, table: Layout, grid: Grid, words: Sequence[Word]) -> Rows:
    """Docling's header rows laid over the printed columns: a text column's cells kept in it, a
    cell over one figure column, or spanning several, given to its first; one Docling merged
    over several split into its stacks of phrases (`stacks`), one over a column given to it and
    one over several placed by `grouped`. A cell Docling
    gave no box is placed by its column."""
    out = [[""] * grid.width for _ in header]

    def put(i: int, k: int, text: str) -> None:
        out[i][k] = f"{out[i][k]} {text}".strip()

    boxed = {(i, j): (span, box) for i, j, span, box in table.cells}
    groups: dict[int, list[tuple[str, list[int]]]] = {}
    for i, row in enumerate(header):
        for j, text in enumerate(row):
            if text and (i, j) not in boxed:
                a, b = table.columns.get(j, grid.spans[grid.figures[0]])
                boxed[i, j] = (1, (a, 0.0, b, 0.0))  # placed by its column alone
    for (i, j), (span, box) in sorted(boxed.items()):
        text = header[i][j] if i < len(header) and j < len(header[i]) else ""
        if not text:
            continue
        if j in grid.text:
            put(i, grid.text[j], text)
            continue
        own = grid.covered(box[0], box[2])
        mine = [
            w
            for w in words
            if box[0] - 1 <= (w[1][0] + w[1][2]) / 2 <= box[2] + 1
            and box[1] - 1 <= mid_y(w[1]) <= box[3] + 1
        ]
        if len(own) < 2 or span > 1 or not mine:
            theirs = grid.covered(*table.columns[j]) if j in table.columns else []
            k = theirs[0] if len(theirs) == 1 else own[0] if own else grid.nearest_figures(box)
            put(i, k, text)
            continue
        lines, height = printed_lines(mine, VERIFY_LINE_GAP)
        found = [
            phrase
            for line in lines
            for phrase in phrases(joined(sorted(line, key=lambda w: w[1][0]), height), height)
        ]
        singles: list[tuple[float, int, str]] = []
        for heading, at in stacks(found):
            over = grid.covered(at[0], at[2])
            if len(over) >= 2:
                groups.setdefault(i, []).append((heading, over))
            else:
                near = min(own, key=lambda k: _apart(at, grid.spans[k]))
                singles.append((at[1], over[0] if over else near, heading))
        for _, k, heading in sorted(singles, key=lambda s: s[0]):  # a column reads top-down
            put(i, k, heading)
    for i, found_ in groups.items():
        free = [k for k in grid.figures if not out[i][k]]  # those no heading of their own names
        for heading, k in grouped(found_, free):
            put(i, k, heading)
    return tuple(tuple(row) for row in out)


def grouped(
    headings: Sequence[tuple[str, list[int]]], figures: Sequence[int]
) -> list[tuple[str, int]]:
    """Group headings, each with the figure columns it is printed over, given the column each
    heads: the first of an equal block of the figure columns when each lies within its own
    block, else the first column it is printed over."""
    size, extra = divmod(len(figures), len(headings))
    blocks = [list(figures[n * size : (n + 1) * size]) for n in range(len(headings))]
    if not extra and all(
        set(over) <= set(b) for (_, over), b in zip(headings, blocks, strict=True)
    ):
        return [(heading, b[0]) for (heading, _), b in zip(headings, blocks, strict=True)]
    return [(heading, over[0]) for heading, over in headings]


_JOINS = re.compile(r"(?:\b(?:of|and|the|in|on|or|to|for|from|by|a|an|with|at)|[,/&-])$")
_OPENS = re.compile(r"(?:less|add|of which)\b")  # a row of its own, though in lower case


def _continues(label: str) -> bool:
    """A label starting in lower case that is not an enumerator, as `receivables considered`."""
    return label[:1].islower() and not ENUMERATOR.match(label) and not _OPENS.match(label)


def wrapped(
    lines: Sequence[tuple[float, tuple[str, ...]]], labels: frozenset[int], pitch: float
) -> Rows:
    """Printed lines as rows, each label wrapped over lines within `pitch` of each other joined
    into one row: one ending in a joining word or starting in lower case, or a pair of label lines
    with the row's figures printed between them."""

    def label(cells: Sequence[str]) -> str:  # a nil dash in a label column is no label text
        return " ".join(
            c for j, c in enumerate(cells) if c and j in labels and not re.fullmatch(NIL, c.strip())
        )

    def figures(cells: Sequence[str]) -> bool:
        return any(c for j, c in enumerate(cells) if j not in labels)

    def siblings(above: Sequence[str], below: Sequence[str]) -> bool:  # (a) then (b), 8. then 9.
        return bool(ENUMERATOR.match(label(above)) and ENUMERATOR.match(label(below)))

    def merge(*parts: Sequence[str]) -> list[str]:
        return [" ".join(p[j] for p in parts if p[j]) for j in range(len(parts[0]))]

    out: list[tuple[float, list[str]]] = []
    k = 0
    while k < len(lines):
        y, cells = lines[k][0], list(lines[k][1])
        if out and k + 1 < len(lines) and figures(cells) and not label(cells):
            (above, prev), (below, nxt) = out[-1], lines[k + 1]
            if (
                label(prev)
                and not figures(prev)
                and label(nxt)
                and not figures(nxt)
                and not siblings(prev, nxt)
                and above < y < below
                and below - above <= pitch
            ):
                out[-1] = (below, merge(prev, cells, nxt))
                k += 2
                continue
        if out and y - out[-1][0] <= pitch and label(cells) and not siblings(out[-1][1], cells):
            above, prev = out[-1]
            if (
                label(prev)
                and not figures(prev)
                and (_JOINS.search(label(prev)) or _continues(label(cells)))
            ):
                out[-1] = (y, merge(prev, cells))
                k += 1
                continue
            if (
                figures(prev)
                and not figures(cells)
                and (_continues(label(cells)) or _JOINS.search(label(prev)))
            ):
                out[-1] = (y, merge(prev, cells))
                k += 1
                continue
        out.append((y, cells))
        k += 1
    return tuple(tuple(cells) for _, cells in out)


def line_rows(
    header: Rows,
    table: Layout,
    words: Sequence[Word],
    gap: float = VERIFY_LINE_GAP,
    min_share: float = VERIFY_BAND_MIN_SHARE,
    wrap: float = VERIFY_WRAP_GAP,
) -> Rows | None:
    """`header` then one row per printed line of the table's body. The columns are the figure
    columns its figures print in (`bands`) among Docling's text columns (`grid_of`), the header over
    them (`header_rows`) and wrapped labels joined (`wrapped`); with no figure column found,
    Docling's columns and header, each word in the column it overlaps most. None when no word
    lies in the body."""
    left, top, right, bottom = table.box
    within = [w for w in words if left - 2 <= (w[1][0] + w[1][2]) / 2 <= right + 2]
    inside = [w for w in within if table.body_top <= mid_y(w[1]) <= bottom + 2]
    if not inside:
        return None
    lines, height = printed_lines(inside, gap)
    pieces = [split_figures(joined(sorted(line, key=lambda w: w[1][0]), height)) for line in lines]
    text = [table.columns[j] for j in table.text if j in table.columns]
    figures = [] if _upright(inside) else bands(pieces, height, min_share, text)
    if not figures:
        rows: list[tuple[str, ...]] = []
        for line in pieces:
            cells = [""] * table.width
            for text, box in line:
                j = column(box, table.columns)
                cells[j] = f"{cells[j]} {text}".strip()
            rows.append(tuple(SEPARATOR.sub(r"\1", cell) for cell in cells))
        return tuple(header) + tuple(rows)
    grid = grid_of(table, figures)
    placed: list[tuple[float, tuple[str, ...]]] = []
    for line, own in zip(pieces, lines, strict=True):
        cells = [""] * grid.width
        for text, box in line:
            k = grid.place(text, box)
            cells[k] = f"{cells[k]} {text}".strip()
        y = statistics.fmean(mid_y(b) for _, b, _ in own)
        placed.append((y, tuple(SEPARATOR.sub(r"\1", cell) for cell in cells)))
    above = [w for w in within if top - 2 <= mid_y(w[1]) < table.body_top]
    read = header_rows(header, table, grid, above) + wrapped(
        placed, frozenset(grid.labels()), height * wrap
    )
    kept = [k for k in range(grid.width) if any(row[k] for row in read)]
    return tuple(tuple(row[k] for k in kept) for row in read)


def phrases(line: Sequence[tuple[str, Box]], height: float) -> list[tuple[str, Box]]:
    """A line's pieces joined into phrases: each starting within `height` of the last's end."""
    out: list[tuple[str, Box]] = []
    for text, box in line:
        if out and box[0] - out[-1][1][2] <= height:
            before, (l0, t0, _, b0) = out[-1]
            out[-1] = (f"{before} {text}", (l0, min(t0, box[1]), box[2], max(b0, box[3])))
        else:
            out.append((text, box))
    return out


def stacks(found: Sequence[tuple[str, Box]]) -> list[tuple[str, Box]]:
    """Phrases, top to bottom, stacked where they overlap across the page: one heading printed
    over several lines, each read in order, boxed by them all."""
    out: list[tuple[list[str], Box]] = []
    for text, box in found:
        hits = [k for k, (_, b) in enumerate(out) if box[0] < b[2] and b[0] < box[2]]
        if not hits:
            out.append(([text], box))
            continue
        texts: list[str] = []
        joined_box = box
        for k in hits:
            texts += out[k][0]
            joined_box = union(joined_box, out[k][1])
        for k in reversed(hits):
            del out[k]
        out.append(([*texts, text], joined_box))
    return sorted(((" ".join(t), b) for t, b in out), key=lambda s: s[1][0])


def column(box: Box, columns: dict[int, tuple[float, float]]) -> int:
    """The column a word overlaps most; for one overlapping none, the column nearest its middle."""
    overlap = {j: min(box[2], b) - max(box[0], a) for j, (a, b) in columns.items()}
    best = max(overlap, key=lambda j: overlap[j])
    if overlap[best] > 0:
        return best
    middle = (box[0] + box[2]) / 2
    return min(columns, key=lambda j: abs(middle - (columns[j][0] + columns[j][1]) / 2))


def with_line_rows(
    document: Document,
    parsed: DoclingDocument,
    words: Mapping[int, Sequence[Word]],
    *,
    printed: Mapping[int, int],
) -> Document:
    """A rendered PDF with each table's body re-rowed from its printed lines (`line_rows`), given
    the words of each page with a table; its captions, footnotes and Docling's header rows kept,
    and a table it cannot re-row left as Docling read it. ValueError when a rendered table
    matches none of Docling's."""
    items = rendering.tables_of(parsed, printed)
    pairs = rendering.matched(document.tables, items)
    tables: list[Table] = []
    for table, match in zip(document.tables, pairs, strict=True):
        if match is None:
            raise ValueError(f"{document.doc_id}: a rendered table matches none of Docling's")
        item, start = items[match[0]], match[1]
        body = rendering.table_rows(item.data)
        page_no = item.prov[0].page_no
        shape = layout(item, body, parsed.pages[page_no].size.height)
        rebuilt = (
            None
            if shape is None
            else line_rows(body[: shape.header], shape, words.get(page_no, ()))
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
