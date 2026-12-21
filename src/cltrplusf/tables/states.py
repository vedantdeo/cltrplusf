"""A table read top to bottom as a state machine (docs/state-machine.md): the evidence at each
printed line and each gap between lines, the scored edges out of each state, the constraints a
reading must keep, and a search taking the best edge first and backing up when a path fails.

So far: where the header opens (below the unit lines and the top border) and where the body opens;
and between tables, the outside state carrying the header above down to a table printing none."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from cltrplusf.chunk import scale_of
from cltrplusf.config import (
    TABLE_EXIT_LINE,
    TABLE_EXIT_LINE_FONT,
    TABLE_EXIT_LINE_SHADED,
    TABLE_EXIT_SECTION,
    TABLE_FILL_BEHIND,
    TABLE_GAP_SLACK,
    TABLE_INHERIT_ALIGN,
    TABLE_SPLIT_VALUE_COST,
    TABLE_STATE_STEPS,
    TABLE_TITLE_WORDS,
)
from cltrplusf.tables import header
from cltrplusf.tables.model import Box, Piece, Rule, Style

Line = Sequence[Piece]
State = Literal["above", "header", "section", "rows"]  # above the table; its header; the body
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


@dataclass(frozen=True)
class Evidence:
    """What the machine reads at each line of a table, worked out once."""

    lines: Sequence[Line]
    edge: float
    rules: Sequence[Rule]
    styles: list[Style | None]
    shaded: list[bool]
    body_style: Style | None

    @classmethod
    def of(
        cls, lines: Sequence[Line], edge: float, rules: Sequence[Rule], fills: Sequence[Box]
    ) -> Evidence:
        styles = [line_style(line) for line in lines]
        body = Counter(
            s for line, s in zip(lines, styles, strict=True) if s and header.body_line(line, edge)
        )
        common = body.most_common(1)
        return cls(
            lines, edge, rules, styles, shaded_lines(lines, fills), common[0][0] if common else None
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

    def section(self, i: int) -> bool:
        """Whether line `i` is a section row (`header.section_row`) while the header is found."""
        return header.section_row(self.lines[i], self.edge, self.banded(i), walls=self.walls(i))

    def overlaps(self, i: int) -> bool:
        """Whether line `i` overlaps the line above it: no state changes between them."""
        return header.overlaps(self.lines[i - 1], self.lines[i])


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


def unit_line(line: Line) -> bool:
    """A line stating only the figures' unit: "(₹ in Crores)", "₹ in Million", once or more."""
    text = rest = " ".join(p.text for p in line)
    while (found := scale_of(rest)) is not None:
        rest = rest.replace(found, "", 1)
    return rest != text and not any(c.isalnum() for c in rest)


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


def section_start(e: Evidence, top: int, n0: int) -> int | None:
    """The section row opening the body: after the last line reaching the body's columns, every
    line up to the first value row a section row; None when there is none."""
    reach = reaches(e.lines[top:n0], body_columns(e.lines, n0, e.rules))
    last = max((top + i for i, r in enumerate(reach) if r), default=None)
    if last is None or last + 1 >= n0:
        return None
    start = last + 1
    return start if all(e.section(i) for i in range(start, n0)) else None


def opens(e: Evidence, at: int, n0: int) -> Into | None:
    """What the body opens on at line `at`: the first value row (rows), or section rows only up to
    it (section); None when anything else lies between, which no exit may leave behind."""
    if at == n0:
        return "rows"
    if all(e.section(i) for i in range(at, n0)):
        return "section"
    return None


def exits(e: Evidence, top: int, n0: int) -> list[Exit]:
    """The header's edges to the body, highest confidence first, ties to the higher line: a drawn
    line confirmed by a change of shading or by header-styled text above, a section row, a drawn
    line confirmed by neither in a table printing no other style."""
    fonted = any(e.styled(i) for i in range(n0))
    found: list[Exit] = []
    for i in range(top + 1, n0 + 1):
        into = opens(e, i, n0)
        if into is None or e.overlaps(i) or not e.drawn(i):
            continue
        if e.shaded[i - 1] != e.shaded[i]:
            found.append(Exit(i, into, TABLE_EXIT_LINE_SHADED, "line, shading changes"))
        elif fonted and any(e.styled(j) for j in range(i)):
            found.append(Exit(i, into, TABLE_EXIT_LINE_FONT, "line, header-styled text above"))
        elif not fonted:
            found.append(Exit(i, into, TABLE_EXIT_LINE, "line, nothing to confirm it"))
    section = section_start(e, top, n0)
    if section is not None and not e.overlaps(section):
        found.append(Exit(section, "section", TABLE_EXIT_SECTION, "a section row opens the body"))
    found = [
        Exit(x.at, x.into, x.score - TABLE_SPLIT_VALUE_COST * kept, f"{x.why}, {kept} kept")
        if (kept := sum(heading_value(e, j) for j in range(top, x.at)))
        else x
        for x in found
    ]
    return sorted(found, key=lambda x: (-x.score, x.at))


TEXT_RULE = "no exit: the text rule"


def splits(e: Evidence, top: int, n0: int | None, text_rule: int) -> list[Exit]:
    """Every header-body split the search may take, in the order it tries them: the exits inside
    the top border, then those from the first line, best first (`exits`), at most
    `TABLE_STATE_STEPS` of them; the text rule's last, always."""
    found: list[Exit] = []
    if n0 is not None:
        for start in dict.fromkeys((top, 0)):
            found += [x for x in exits(e, start, n0) if x not in found]
    rule = Exit(text_rule, _into(e, text_rule, n0), 0.0, TEXT_RULE)
    return [*found[:TABLE_STATE_STEPS], rule]


def refused(e: Evidence, x: Exit, top: int, rules: Sequence[Rule]) -> str | None:
    """Why splitting header from body at `x` breaks a reading, or None: a header not reaching the
    body's columns; for an exit, not the text rule (the last resort), also a body opening on a
    unit line. `splits` never offers a split between overlapping lines, nor one leaving a value
    row that can open the body (`first_value`) in the header."""
    lines, at = e.lines, x.at
    if not any(reaches(lines[top:at], body_columns(lines, at, rules))):
        return "the header does not reach the body's columns"
    if x.why != TEXT_RULE and unit_line(lines[at]):
        return "the body opens on a unit line"
    return None


@dataclass(frozen=True)
class Context:
    """What the outside state carries down the page from the table above to the next: where that
    table ended, the header lines it read under, its value columns' right edges and its unit."""

    page: int
    bottom: float
    header: tuple[tuple[Piece, ...], ...]
    rights: tuple[float, ...]
    unit: str


@dataclass(frozen=True)
class Given:
    """A table's title and unit as printed away from its box, handed to the reader; "" when not."""

    title: str = ""
    unit: str = ""


def value_rights(lines: Sequence[Line], edge: float) -> tuple[float, ...]:
    """The right edges of the value columns: each value's right right of the label column, to the
    point."""
    return tuple(
        sorted(
            {round(p.box[2]) for line in lines for p in line if header.value(p) and p.box[0] > edge}
        )
    )


def aligned(lower: Sequence[float], upper: Sequence[float]) -> bool:
    """Whether a table's value columns line up under another's: all of them, or all but one, end
    within `TABLE_INHERIT_ALIGN` of one of the other's."""
    if not lower or not upper:
        return False
    shared = [x for x in lower if any(abs(x - y) <= TABLE_INHERIT_ALIGN for y in upper)]
    return len(shared) >= max(1, len(lower) - 1)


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
    """The table's title printed above its box: up to two lines right above it that state no unit
    and are not prose (a note, a paragraph); "" when none is."""
    picked: list[Line] = []
    for line in reversed(above):
        if unit_line(line) and not picked:
            continue
        if unit_line(line) or _prose(line) or len(picked) == 2:
            break
        picked.append(line)
    return " ".join(" ".join(p.text for p in line) for line in reversed(picked))


def inherits(
    own: Sequence[Line], edge: float, own_header: int, context: Context | None, page: int
) -> bool:
    """Whether a table enters from the outside state straight into its body under the header
    carried from the table above: same page, no header of its own beyond unit lines, and value
    columns lining up under the carried ones."""
    if context is None or not context.header or context.page != page:
        return False
    if not all(unit_line(line) for line in own[:own_header]):
        return False
    return aligned(value_rights(own[own_header:], edge), context.rights)


def header_extent(
    lines: Sequence[Line],
    edge: float,
    rules: Sequence[Rule] = (),
    fills: Sequence[Box] = (),
    trace: Trace | None = None,
) -> int | None:
    """How many lines are header: the unit lines above the top border, then the header, ending at
    the best exit that keeps every constraint; only the unit lines when the header found does not
    reach the body's columns. None for a table printing no value (a table of text)."""
    e = Evidence.of(lines, edge, rules, fills)
    fallback = header.header_rows(
        lines,
        edge,
        [e.banded(i) for i in range(len(lines))],
        [e.walls(i) for i in range(len(lines))],
    )
    if fallback is None:
        return None
    t = trace or Trace()
    t.top = top = top_border(e)
    n0 = first_value(e)
    end: int | None = None
    for x in splits(e, top, n0, fallback):
        why = refused(e, x, top, rules)
        t.tried.append((x, "kept" if why is None else f"refused: {why}"))
        if why is None:
            end = x.at
            break
    if end is None:
        t.tried.append((Exit(top, _into(e, top, n0), 0.0, "every split refused"), "headerless"))
        end = top
    t.end = end
    rows = n0 if n0 is not None and n0 >= end and _into(e, end, n0) == "section" else end
    t.states = [
        "above" if i < top else "header" if i < end else "section" if i < rows else "rows"
        for i in range(len(lines))
    ]
    return end


def _into(e: Evidence, at: int, n0: int | None) -> Into:
    return "rows" if n0 is None or n0 < at else opens(e, at, n0) or "rows"
