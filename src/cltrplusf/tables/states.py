"""A table read top to bottom as a state machine (docs/state-machine.md): the evidence at each
printed line and each gap between lines, the scored edges out of each state, the constraints a
reading must keep, and a search taking the best edge first and backing up when a path fails.

So far: where the header opens (below the unit lines and the top border) and where the body opens;
and between tables, the outside state: into the body of a table printing no header, under the one
carried from above (`inherits`), or back into the table above over a page break (`joins`); and out
of a body where the next table's title and unit print (`leaves`)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from cltrplusf.chunk import scale_of
from cltrplusf.config import (
    TABLE_EXIT_LEAST,
    TABLE_EXIT_PASSED_COST,
    TABLE_EXIT_POINTS,
    TABLE_FILL_BEHIND,
    TABLE_GAP_SLACK,
    TABLE_SPLIT_VALUE_COST,
    TABLE_STATE_STEPS,
    TABLE_TITLE_WORDS,
)
from cltrplusf.tables import header
from cltrplusf.tables.columns import detect_departing, label_end, place
from cltrplusf.tables.header import unit_line
from cltrplusf.tables.model import Box, Departure, Extent, Piece, Rule, Span, Style, Table
from cltrplusf.tables.rows import holds_value

Line = Sequence[Piece]
CONTINUED = re.compile(r"(?i)\(?\b(?:contd|cont'd|continued)\b\.?\)?")
_RAISED = re.compile(r"<sup>.*?</sup>")
_RAISED_MARK = re.compile(r"<sup>(.*?)</sup>")
_CLOSING_MARK = re.compile(r"(?:^|\w\)?\s?)([*#$@^®™†‡§]+)$")
_NOTE_MARK = re.compile(r"(?:<sup>)?(\(?\d{1,2}\)?|[*#$@^®™†‡§]+)(?:</sup>)?")
State = Literal["above", "header", "section", "rows"]  # above the table; its header; the body
Holds = Literal["figures", "words", ""]  # what a column holds; "" when every row leaves it empty
Into = Literal["rows", "section"]  # the body opens on a row of values, or on section rows first


@dataclass(frozen=True)
class Exit:
    """An edge out of the header: the body opening at line `at`, straight onto rows or onto
    section rows first, its confidence and why."""

    at: int
    into: Into
    score: float
    why: str


@dataclass
class Trace:
    """How a table's header was found: each exit tried, in order, with what became of it, and the
    state each line was read in."""

    top: int = 0
    tried: list[tuple[Exit, str]] = field(default_factory=list[tuple[Exit, str]])
    end: int | None = None
    states: list[State] = field(default_factory=list[State])


_WORD = re.compile(r"[A-Za-z]{3}")
# What a second line of headings prints beside its words: markup, column numbers, dates, periods
_DATED = re.compile(
    r"<[^>]*>|\(?\b[ivx]+\b\)?|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
    r"|\W?\w{0,2}audited\W?|\b(year|quarter|months?|ended|as at|as on|crores?|lakhs?|millions?)\b",
    re.I,
)


@dataclass(frozen=True)
class Evidence:
    """What the machine reads at each line of a table, worked out once."""

    lines: list[list[Piece]]
    edge: float
    rules: Sequence[Rule]
    styles: list[Style | None]
    shaded: list[bool]
    body_style: Style | None

    @classmethod
    def of(
        cls, lines: list[list[Piece]], edge: float, rules: Sequence[Rule], fills: Sequence[Box]
    ) -> Evidence:
        styles = [line_style(line) for line in lines]
        body = Counter(
            s for line, s in zip(lines, styles, strict=True) if s and header.body_line(line, edge)
        )
        common = body.most_common(1)
        return cls(
            lines, edge, rules, styles, shaded_lines(lines, fills), common[0][0] if common else None
        )

    def under(self, carried: Sequence[Line]) -> Evidence:
        """This evidence with a header carried from the table above put on top of its lines."""
        return replace(
            self,
            lines=[*(list(line) for line in carried), *self.lines],
            styles=[*map(line_style, carried), *self.styles],
            shaded=[*(False for _ in carried), *self.shaded],
        )

    def drawn(self, i: int) -> bool:
        """Whether a horizontal line is drawn in the gap above line `i`."""
        lo = max(p.box[3] for p in self.lines[i - 1])
        hi = min(p.box[1] for p in self.lines[i])
        return any(
            r.horizontal
            and lo - TABLE_GAP_SLACK <= r.at <= hi + TABLE_GAP_SLACK
            and r.end > r.start
            for r in self.rules
        )

    def styled(self, i: int) -> bool:
        """Whether line `i` prints in a style other than the body's (never when it has none)."""
        s = self.styles[i]
        return self.body_style is not None and s is not None and s != self.body_style

    def set_off(self, i: int) -> bool:
        """Whether line `i` is set off from the text above it: a line drawn or the shading changing
        between them."""
        return i > 0 and (self.drawn(i) or self.shaded[i - 1] != self.shaded[i])

    def banded(self, i: int) -> bool:
        """Whether line `i` prints in a band of its own: set off from the lines above and below."""
        return self.set_off(i) and i + 1 < len(self.lines) and self.set_off(i + 1)

    def walls(self, i: int) -> list[float]:
        """The x of vertical lines drawn through line `i`'s height (`header.walls`)."""
        return header.walls(self.lines[i], self.rules)

    def overlaps(self, i: int) -> bool:
        """Whether line `i` overlaps the line above it: no state changes between them."""
        return header.overlaps(self.lines[i - 1], self.lines[i])


@dataclass(frozen=True)
class Header:
    """The header state: the evidence it reads and the line it opens at. It has no columns yet."""

    seen: Evidence
    top: int = 0

    def section(self, i: int) -> bool:
        """Whether line `i` is a section row (`header.section_row`) while the header is found."""
        e = self.seen
        return header.section_row(
            e.lines[i], "header", edge=e.edge, set_off=e.banded(i), walls=e.walls(i)
        )


@dataclass(frozen=True)
class Body:
    """The body state: the evidence passed on to it, the line it opens at, its columns (`serials`
    whether the first holds serial numbers), the headers printed inside it and its gutter width."""

    seen: Evidence
    start: int
    columns: list[Extent]
    departures: tuple[Departure, ...]
    serials: bool
    heads: list[Span]
    gutter: float

    def section(self, i: int) -> bool:
        """Whether line `i` is a section row (`header.section_row`) in the body, so anywhere."""
        return header.section_row(
            self.seen.lines[i], "body", gap=self.gutter, walls=self.seen.walls(i)
        )


def line_style(line: Line) -> Style | None:
    """The style most of a line's characters print in."""
    counts: Counter[Style] = Counter()
    for p in line:
        if p.style is not None:
            counts[p.style] += len(p.text.replace(" ", "")) or 1
    common = counts.most_common(1)
    return common[0][0] if common else None


def shaded_lines(lines: Sequence[Line], fills: Sequence[Box]) -> list[bool]:
    """Whether most of each line's pieces sit on a shaded area; one behind the whole table (within
    `TABLE_FILL_BEHIND`) is the page's background, not shading."""
    if not lines:
        return []
    left = min(p.box[0] for line in lines for p in line)
    top = min(p.box[1] for line in lines for p in line)
    right = max(p.box[2] for line in lines for p in line)
    bottom = max(p.box[3] for line in lines for p in line)
    slack = TABLE_FILL_BEHIND
    shading = [
        f
        for f in fills
        if not (
            f[0] <= left + slack
            and f[2] >= right - slack
            and f[1] <= top + slack
            and f[3] >= bottom - slack
        )
    ]
    out: list[bool] = []
    for line in lines:
        on = sum(any(_on(p.box, f) for f in shading) for p in line)
        out.append(2 * on > len(line))
    return out


def _on(box: Box, fill: Box) -> bool:
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return fill[0] - 0.5 <= x <= fill[2] + 0.5 and fill[1] - 0.5 <= y <= fill[3] + 0.5


def value_row(line: Line, edge: float) -> bool:
    """A line printing a value standing in a phrase of values ("Of 6, number of complaints"
    prints none), or a labelled row whose values are all dashes."""
    if not header.body_line(line, edge):
        return False
    labelled = header.row_label(line, edge)
    values = {id(p) for p in line if not header.headerish(p.text, small_ok=not labelled)}
    return not values or any(
        header.value_phrase(ph) and any(id(p) in values for p in ph) for ph in header.phrases(line)
    )


def heading_value(e: Evidence, i: int) -> bool:
    """Whether line `i` is a value row printed as a heading: no row label, in a style other than
    the body's ("2026) | 2025)", "10% | 10%")."""
    line = e.lines[i]
    return value_row(line, e.edge) and not header.row_label(line, e.edge) and e.styled(i)


def first_value(e: Evidence) -> int | None:
    """The first value row that can open the body (`heading_value` rows passed over while a later
    value row can), with the lines overlapping it."""
    rows = [i for i, line in enumerate(e.lines) if value_row(line, e.edge)]
    opening = [i for i in rows if not heading_value(e, i)]
    n = opening[0] if opening else rows[0] if rows else None
    while n and e.overlaps(n):
        n -= 1
    return n


def top_border(e: Evidence) -> int:
    """Where the header opens: below the unit lines a drawn line closes off; 0 when none does."""
    for i in range(1, len(e.lines)):
        if not unit_line(e.lines[i - 1]):
            return 0
        if e.drawn(i):
            return i
    return 0


def body_columns(lines: Sequence[Line], start: int, rules: Sequence[Rule] = ()) -> float | None:
    """Where the body's columns beyond the label begin: on each line from `start`, the start of
    its second phrase (numbering aside); the median of them."""
    starts = sorted(
        ph[1][0].box[0]
        for line in lines[start:]
        if len(ph := header.phrases(header.unnumbered(line), header.walls(line, rules))) > 1
    )
    return starts[len(starts) // 2] if starts else None


def reaches(lines: Sequence[Line], first: float | None) -> list[bool]:
    """Whether each line prints text ending right of where the body's columns begin."""
    return [first is not None and any(p.box[2] > first for p in line) for line in lines]


def section_start(h: Header, n0: int) -> int | None:
    """The section row opening the body: after the last line reaching the body's columns, every
    line up to the first value row a section row; None when there is none."""
    e, top = h.seen, h.top
    reach = reaches(e.lines[top:n0], body_columns(e.lines, n0, e.rules))
    last = max((top + i for i, r in enumerate(reach) if r), default=None)
    if last is None or last + 1 >= n0:
        return None
    start = last + 1
    return start if all(h.section(i) for i in range(start, n0)) else None


def opens(h: Header, at: int, n0: int) -> Into | None:
    """What the body opens on at line `at`: the first value row (rows), or section rows only up to
    it (section); None when anything else lies between, which no exit may leave behind."""
    if at == n0:
        return "rows"
    if all(h.section(i) for i in range(at, n0)):
        return "section"
    return None


def carries_on(line: Line, into: Into | None) -> bool:
    """Whether a line that is no value row prints headings carrying on: a unit, a heading's name
    ("Particulars"), or, where no value follows, only dates, column numbers and "(Unaudited)"."""
    if into == "rows":
        return False
    if unit_line(line) or header.HEADING_WORDS.match(min(line, key=lambda p: p.box[0]).text):
        return True
    said = _DATED.sub(" ", " ".join(p.text for p in line))
    return into is None and not _WORD.search(said)


def signals(h: Header, i: int, n0: int | None) -> list[str]:
    """What speaks for the body opening at line `i` and against it, by its name in
    `TABLE_EXIT_POINTS`."""
    e, top = h.seen, h.top
    line = e.lines[i]
    into = None if n0 is None else opens(h, i, n0)
    heading = carries_on(line, into)
    placed = e.drawn(i) or (n0 is not None and section_start(h, n0) == i)
    section = placed and not heading and (h.section(i) if n0 is None else into == "section")
    first = min(line, key=lambda p: p.box[0])
    said = {
        "a line is drawn above": e.drawn(i),
        "the shading stops": e.shaded[i - 1] and not e.shaded[i],
        "the header's style stops": e.styles[i] is not None
        and not e.styled(i)
        and all(e.styled(j) for j in range(top, i)),
        "a section row": section,
        "leads to the values": into is not None,
        "words from the label column": not heading
        and first.box[0] < e.edge
        and not header.HEADING_WORDS.match(first.text)
        and any(_WORD.search(p.text) for p in line),
        "still in the header's style": into is None and not section and e.styled(i),
        "headings carry on": heading,
    }
    return [name for name, on in said.items() if on]


def exits(h: Header, n0: int | None) -> list[Exit]:
    """The header's edges to the body, down to the first value row when there is one: the lines
    whose `signals` add up to `TABLE_EXIT_LEAST`, most points first, ties to the higher line. An
    earlier line under a drawn line with the points itself costs, as does a heading value kept."""
    e, top = h.seen, h.top
    found: list[Exit] = []
    passed = 0
    for i in range(top + 1, len(e.lines) if n0 is None else n0 + 1):
        if e.overlaps(i):
            continue
        said = signals(h, i, n0)
        own = sum(TABLE_EXIT_POINTS[name] for name in said)
        kept = sum(heading_value(e, j) for j in range(top, i))
        score = own - TABLE_EXIT_PASSED_COST * passed - TABLE_SPLIT_VALUE_COST * kept
        if score >= TABLE_EXIT_LEAST:
            into = "rows" if n0 is None else opens(h, i, n0) or "rows"
            costs = [f"{n} {what}" for n, what in ((passed, "passed"), (kept, "kept")) if n]
            found.append(Exit(i, into, score, ", ".join([*said, *costs])))
        passed += own >= TABLE_EXIT_LEAST and e.drawn(i)
    return sorted(found, key=lambda x: (-x.score, x.at))


TEXT_RULE = "no exit: the text rule"


def splits(h: Header, n0: int | None, text_rule: int) -> list[Exit]:
    """Every header-body split the search may take, in the order it tries them: the exits inside
    the top border, then those from the first line, best first (`exits`), at most
    `TABLE_STATE_STEPS` of them; the text rule's last, always."""
    found: list[Exit] = []
    for state in (h, replace(h, top=0)) if h.top else (h,):
        found += [x for x in exits(state, n0) if x not in found]
    rule = Exit(text_rule, _into(h, text_rule, n0), 0.0, TEXT_RULE)
    return [*found[:TABLE_STATE_STEPS], rule]


def refused(h: Header, x: Exit, n0: int | None, box: Box) -> str | None:
    """Why splitting header from body at `x` breaks a reading, or None: a header not reaching the
    body's columns; for an exit, not the text rule (the last resort), also a body opening on a
    unit line or on column headings (`opens_on_headings`). `splits` never offers a split between
    overlapping lines, nor one leaving a value row that can open the body (`first_value`) in the
    header."""
    lines, at = h.seen.lines, x.at
    if not any(reaches(lines[h.top : at], body_columns(lines, at, h.seen.rules))):
        return "the header does not reach the body's columns"
    if x.why != TEXT_RULE and unit_line(lines[at]):
        return "the body opens on a unit line"
    if x.why != TEXT_RULE and opens_on_headings(h, at, n0, box):
        return "the body opens on column headings"
    return None


def opens_on_headings(h: Header, at: int, n0: int | None, box: Box) -> bool:
    """Whether a body opening at line `at` opens on column headings: a line with nothing in the
    label column, most of the figure columns it gives (two or more) starting with text above the
    first value row `n0`; a phrase across several columns counts in its first only."""
    e = h.seen
    if n0 is None or at >= n0 or min(p.box[0] for p in e.lines[at]) < e.edge:
        return False
    body = into_body(e, at, box)
    placed = place(e.lines, body.columns)
    opens: dict[int, bool] = {}  # whether each column's first phrase is a value
    for line, columns in zip(e.lines[at:n0], placed[at:n0], strict=True):
        column = {id(p): j for p, j in zip(line, columns, strict=True)}
        for phrase in header.phrases(line, header.walls(line, e.rules)):
            value = all(holds_value(p, body.seen.edge) for p in phrase)
            opens.setdefault(column[id(phrase[0])], value)
    held: dict[int, list[bool]] = {}
    for line, columns in zip(e.lines[n0:], placed[n0:], strict=True):
        for p, j in zip(line, columns, strict=True):
            held.setdefault(j, []).append(holds_value(p, body.seen.edge))
    figures = [j for j, values in held.items() if _holds(values) == "figures"]
    texts = sum(opens.get(j) is False for j in figures)
    return texts > 1 and 2 * texts > len(figures)


@dataclass(frozen=True)
class Context:
    """What the outside state carries down the page from the table above to the next: where that
    table ended, the header lines it read under and its unit; and of the table printing that header,
    each column, what it holds (`kinds_of`), the box's left and right, and whether its serial
    numbers are a column of their own (`Table.serials`)."""

    page: int
    bottom: float
    header: tuple[tuple[Piece, ...], ...]
    columns: tuple[Extent, ...]
    unit: str
    kinds: tuple[Holds, ...] = ()
    sides: Extent = (0.0, 0.0)
    serials: bool = False


@dataclass(frozen=True)
class Given:
    """A table's title and unit as printed away from its box, handed to the reader; "" when not."""

    title: str = ""
    unit: str = ""


def unit_of(lines: Sequence[Line]) -> str:
    """The first unit stated in these lines ("(₹ in Crores)"); "" when none is."""
    for line in lines:
        found = scale_of(" ".join(p.text for p in line))
        if found is not None:
            return found
    return ""


def split_unit(line: Line) -> tuple[list[Piece], str]:
    """A line less the unit printed at its end ("Total Advances (₹ in crores)"), and that unit."""
    for k in range(len(line)):
        tail = " ".join(p.text for p in line[k:])
        if scale_of(tail) == tail.strip():
            return list(line[:k]), tail
    return list(line), ""


def title_in(
    own: Sequence[Line], edge: float, own_header: int, rules: Sequence[Rule] = ()
) -> tuple[str, str] | None:
    """The table's title printed as the first line of its header: one phrase set in the label
    column, not a heading word, its unit aside, reaching none of the body's columns; with that
    unit. None when the header opens on anything else. A copy: the line stays the header's."""
    if own_header < 1:
        return None
    rest, unit = split_unit(own[0])
    parted = header.phrases(header.unnumbered(rest), header.walls(rest, rules)) if rest else []
    if not rest or rest[0].box[0] > edge or len(parted) != 1:
        return None
    if header.HEADING_WORDS.match(rest[0].text.strip()):
        return None
    if any(reaches([rest], body_columns(own, own_header, rules))):
        return None
    return " ".join(p.text for p in rest), unit


def _prose(line: Line) -> bool:
    text = " ".join(p.text for p in line).strip()
    return text.endswith(".") or len(text.split()) > TABLE_TITLE_WORDS or text[:1] in "*@#^"


def title_above(above: Sequence[Line]) -> str:
    """The table's title printed above its box (`_title_lines`); "" when none is."""
    return " ".join(" ".join(p.text for p in line) for line in _title_lines(above))


def _title_lines(above: Sequence[Line]) -> list[Line]:
    """Up to two lines right above a table, its unit lines aside, that state no unit and are not
    prose (a note, a paragraph)."""
    picked: list[Line] = []
    for line in reversed(above):
        if unit_line(line) and not picked:
            continue
        if unit_line(line) or _prose(line) or len(picked) == 2:
            break
        picked.append(line)
    return picked[::-1]


def leaves(lines: Sequence[Line], start: int, edge: float) -> Iterator[tuple[int, int]]:
    """Where a body opening at line `start` may leave for the outside state: at a unit line below a
    body row (never below column headings, whose unit it is), with the title right above it. Each
    as the first line left outside and the first after them."""
    for i in range(start + 1, len(lines) - 1):
        if not unit_line(lines[i]):
            continue
        out = i
        for line in reversed(_title_lines(lines[start + 1 : i])):
            if not header.section_row(line, "header", edge=edge):
                break
            out -= 1
        above = lines[out - 1]
        if header.body_line(above, edge) or header.section_row(above, "header", edge=edge):
            yield out, i + 1


def inherits(
    own: Sequence[Line],
    own_header: int,
    context: Context | None,
    page: int,
    box: Box,
) -> float | None:
    """How far right the header carried from the table above is moved when a table enters from the
    outside state straight into its body under it, None when it does not: no header of its own
    beyond unit lines, strictly below that table or on the next page, and its values fitting that
    header's columns (`_fits`)."""
    if context is None or not context.header or context.page not in (page, page - 1):
        return None
    if context.page == page and box[1] <= context.bottom:
        return None
    if not any(context.kinds):  # an empty body above: nothing to compare
        return None
    if not all(unit_line(line) for line in own[:own_header]):
        return None
    return _fits(own[own_header:], context, box)


def _fits(body: Sequence[Line], context: Context, box: Box) -> float | None:
    """How far right a body prints the carried columns, None when it has not got them: its pieces
    put in them, as they print or with either side of the boxes lined up, leave each holding the
    same kind of data, and none of figures empty or holding two figures on most of its lines (two
    columns)."""
    for shift in (0.0, box[0] - context.sides[0], box[2] - context.sides[1]):
        columns = [(left + shift, right + shift) for left, right in context.columns]
        edge = label_end(columns, context.serials)
        held: list[list[bool]] = [[] for _ in columns]
        figures: list[Counter[int]] = [Counter() for _ in columns]  # by line, in each column
        for k, (line, at) in enumerate(zip(body, place(body, columns), strict=True)):
            for p, j in zip(line, at, strict=True):
                held[j].append(holds_value(p, edge))
                figures[j][k] += held[j][-1]
        found: list[Holds] = [_holds(column) for column in held]
        of_figures = [j for j, kind in enumerate(context.kinds) if kind == "figures"]
        whole = all(found[j] == "figures" and not _two(figures[j]) for j in of_figures)
        # a table of words prints in every column the one above does
        filled = of_figures or all(found[j] for j, kind in enumerate(context.kinds) if kind)
        if filled and whole and same_columns(context.kinds, found):
            return shift
    return None


def _two(figures: Counter[int]) -> bool:
    """Whether a column holds two figures or more on most of the lines giving it any."""
    counts = [n for n in figures.values() if n]
    return 2 * sum(n > 1 for n in counts) > len(counts)


def joins(above: Table, found: Table, clear: bool) -> bool:
    """Whether the outside state goes back into the table above, `found` its next piece: a page
    on with only page furniture between (`clear`), and read under its header, or with the
    same columns and that header again (its last lines will do) or, a table of text, none."""
    if not clear:
        return False
    if found.inherited:
        return True
    if not same_columns(kinds_of(above), kinds_of(found)):
        return False
    if found.kind == "text" and not found.header_lines:
        return True
    words = _said(found.header)
    heads = above.header
    return any(words == _said(heads[k:]) for k in range(len(heads)))


def unnoted(lines: Sequence[Line], table: Table) -> list[Line]:
    """The lines printed below a table that are not its notes: a note opens with a mark the table
    prints (`_marks`), and runs on over the lines set right under it."""
    marks = _marks(table)
    out: list[Line] = []
    foot = float("-inf")  # of the note being read
    for line in lines:
        top, bottom = min(p.box[1] for p in line), max(p.box[3] for p in line)
        opens = _NOTE_MARK.match("".join(p.text for p in line))
        if (opens and opens[1] in marks) or top - foot < bottom - top:
            foot = bottom
        else:
            out.append(line)
    return out


def _marks(table: Table) -> set[str]:
    """The note marks a table and its parts print: raised ones, and symbols closing a phrase."""
    said = [p.text for t in (table, *table.parts) for line in t.lines for p in line]
    raised = {m for text in said for m in _RAISED_MARK.findall(text)}
    return raised | {m[1] for text in said if (m := _CLOSING_MARK.search(text))}


def kinds_of(table: Table) -> tuple[Holds, ...]:
    """What each of a table's columns holds down its body."""
    width = max(1, len(table.columns))
    return tuple(
        _holds([j in r.values for r in table.rows if r.cells.get(j, "").strip()])
        for j in range(width)
    )


def _holds(values: Sequence[bool]) -> Holds:
    """What a column holds, from whether each of its filled cells is a figure: what most are."""
    return "" if not values else "figures" if 2 * sum(values) > len(values) else "words"


def same_columns(upper: Sequence[Holds], lower: Sequence[Holds]) -> bool:
    """As many columns, each holding the same kind of data where both hold any."""
    return len(upper) == len(lower) and all(
        a == b or not a or not b for a, b in zip(upper, lower, strict=True)
    )


def _said(lines: Sequence[Line]) -> Counter[str]:
    """A header's words, its unit lines, continued marks and raised marks aside."""
    text = " ".join(p.text for line in lines if not unit_line(line) for p in line)
    return Counter(CONTINUED.sub(" ", _RAISED.sub(" ", text)).casefold().split())


def into_body(seen: Evidence, start: int, box: Box, serials: bool | None = None) -> Body:
    """The edge from the header into a body opening at line `start`: its columns are found here
    (`serials` as in `detect_departing`), and its label edge moves to where its labels end."""
    lines = seen.lines
    heads = [(start + a, start + b) for a, b in header.block_heads(lines[start:], seen.edge)]
    skip = [i for a, b in heads for i in range(a, b)]
    columns, departures, apart = detect_departing(
        lines, start, box, seen.edge, skip, rules=seen.rules, serials=serials
    )
    if (end := label_end(columns, apart)) < columns[-1][1]:
        seen = replace(seen, edge=end)
    return Body(seen, start, columns, departures, apart, heads, header.gutter_floor(lines))


def header_extent(e: Evidence, box: Box, trace: Trace | None = None) -> int | None:
    """How many lines are header: the unit lines above the top border, then the header, ending at
    the best exit that keeps every constraint; only the unit lines when the header found does not
    reach the body's columns. None for a table printing no value (a table of text)."""
    lines = e.lines
    fallback = header.header_rows(
        lines,
        e.edge,
        [e.banded(i) for i in range(len(lines))],
        [e.walls(i) for i in range(len(lines))],
    )
    if fallback is None:
        return None
    t = trace or Trace()
    h = Header(e, top_border(e))
    t.top = top = h.top
    n0 = first_value(e)
    end: int | None = None
    for x in splits(h, n0, fallback):
        why = refused(h, x, n0, box)
        t.tried.append((x, "kept" if why is None else f"refused: {why}"))
        if why is None:
            end = x.at
            break
    if end is None:
        t.tried.append((Exit(top, _into(h, top, n0), 0.0, "every split refused"), "headerless"))
        end = top
    t.end = end
    rows = n0 if n0 is not None and n0 >= end and _into(h, end, n0) == "section" else end
    t.states = [
        "above" if i < top else "header" if i < end else "section" if i < rows else "rows"
        for i in range(len(lines))
    ]
    return end


def _into(h: Header, at: int, n0: int | None) -> Into:
    return "rows" if n0 is None or n0 < at else opens(h, at, n0) or "rows"
