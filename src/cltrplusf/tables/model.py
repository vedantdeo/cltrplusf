"""What a table read from its printed words is: pieces of text on lines, rows with their cells, and
the section tree over the rows."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from cltrplusf.geometry import Box, Rule

Checked = Literal["sum", "layout"]
Kind = Literal["figures", "text"]
Phase = Literal["header", "body"]  # finding the header, or reading under one already found
Span = tuple[int, int]  # table lines [start, end)
Extent = tuple[float, float]  # left and right on the page
Style = tuple[float, int, bool]  # type size in points, fill colour as 0xRRGGBB, bold


@dataclass(frozen=True)
class Piece:
    """A run of words printed together on one line, its box, whether most of it is bold, and the
    style most of its characters print in (None when none was read)."""

    text: str
    box: Box
    bold: bool = False
    style: Style | None = None


@dataclass(frozen=True)
class Cell:
    """One of Docling's cells, boxed, and whether Docling read it as a column heading."""

    text: str
    row: int
    col: int
    row_end: int
    col_end: int
    box: Box | None
    header: bool = False


@dataclass
class Row:
    """A body row: its label, its cells by column, where it sits, and its place in the tree.

    `values` holds each column's printed number (value, decimal places); `children` the rows of the
    section it opens; `total` the row that closes that section, and `checked` how the tree knows;
    `block` which of the table's header blocks the row prints under; `titled` whether each of its
    lines is a section row (`header.section_row`)."""

    label: str
    cells: dict[int, str]
    values: dict[int, tuple[float, int]]
    x: float
    bold: bool
    lines: list[int]
    children: list[Row] = field(default_factory=list["Row"])
    total: Row | None = None
    checked: Checked = "layout"
    block: int = 0
    titled: bool = True

    @property
    def section(self) -> bool:
        """A row of words set as one phrase: a label opening the rows below it."""
        return self.titled and not self.values


@dataclass(frozen=True)
class Departure:
    """A column line we deliberately do not draw where Docling does: the decision's name (a key of
    `columns.DOCLING_DEPARTURES`) and the line's x."""

    name: str
    at: float


@dataclass
class Table:
    """A table read from its printed words: every printed line in it, how many of them are header,
    where its label column ends, its body rows in print order, and the root of its section tree
    (a row with no label whose children are the top level).

    `kind` is "text" for a table printing a figure on fewer than `TABLE_TEXT_SHARE` of its rows,
    read flat by Docling's rows. `blocks` holds the header lines of each block: the first is the
    table's header, the rest header lines printed mid-table, each opening a block of rows; `columns`
    each column's left and right, the label column first (`columns.detect`); `rules` the lines
    drawn across its box (`rules.within`); `fills` the areas shaded across it
    (`rules.fills_within`); `inherited` how many of its first lines are the header of the table
    above, which it prints none of; `unit` the unit its figures are stated in; `title` its
    title, "" when none is; `serials` whether its first column holds serial numbers, its labels in
    the next; `departures` the column lines it leaves out by decision; and `parts`
    the boxes it continues into below or on the next page, each read as a table of its own."""

    page: int
    box: Box
    lines: list[list[Piece]]
    header_lines: int
    label_right: float
    rows: list[Row]
    root: Row
    kind: Kind = "figures"
    blocks: list[Span] = field(default_factory=list[Span])
    columns: list[Extent] = field(default_factory=list[Extent])
    rules: tuple[Rule, ...] = ()
    fills: tuple[Box, ...] = ()
    inherited: int = 0
    unit: str = ""
    title: str = ""
    serials: bool = False
    departures: tuple[Departure, ...] = ()
    parts: list[Table] = field(default_factory=list["Table"])

    @property
    def header(self) -> list[list[Piece]]:
        return self.lines[: self.header_lines]

    def block_header(self, block: int) -> list[list[Piece]]:
        """The header lines a block of rows prints under; the table's header for block 0."""
        if block == 0 or block >= len(self.blocks):
            return self.header
        start, end = self.blocks[block]
        return self.lines[start:end]


@dataclass(frozen=True)
class GridCell:
    """A cell of a table's grid: its first row and column, its text, and how many rows and columns
    it spans."""

    row: int
    col: int
    text: str
    rows: int = 1
    cols: int = 1


@dataclass(frozen=True)
class Note:
    """A footnote printed with a table: the mark its cells carry raised or inline, and its text."""

    mark: str
    text: str


@dataclass(frozen=True)
class Grid:
    """A table as printed: its cells (a raised mark as `<sup>…</sup>`), how many leading rows are
    its header, the unit its figures are stated in, its title ("" when none is printed) and the
    notes its marks point to."""

    cells: tuple[GridCell, ...]
    header: int
    unit: str = ""
    title: str = ""
    notes: tuple[Note, ...] = ()
