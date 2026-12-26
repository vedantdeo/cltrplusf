"""Sanity checks over the gold tables: each takes a gold table (the page checks also what its page
prints) and returns its findings. `ACCEPTED` holds findings checked against the page and kept."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import product

from gold import Gold, Key

from cltrplusf.chunk import scale_of
from cltrplusf.printed import is_figure, number
from cltrplusf.tables.header import NUMBERING
from cltrplusf.tables.model import Grid, GridCell

_SUP = re.compile(r"<sup>(.*?)</sup>")
_TAG = re.compile(r"</?(?!sup>)[a-zA-Z][^<>]*>")
_SUMS = re.compile(
    r"(?i)^(?:(?:grand\s+|sub[-–\s]?)?total\b|net\W*$|(?:\w+\s+)?balance\s+as\s+at\b"
    r"|closing\s+balance\b|balance\s+at\s+the\s+end\b)"
)
_SPACED = re.compile(r"\(?-?\d{1,3}(?: \d{2,3})+(?:\.\d+)?\)?")
_LESS = re.compile(r"(?i)^less\b")
_RESULT = re.compile(r"(?i)^(?:\w+\s+)?(?:net\s+)?(?:profit|loss|\(loss\))\b")
_NAMED = re.compile(
    r"[(\[]\s*((?:\(?[A-Za-z0-9]{1,4}\)?\s*[+\-–]\s*)+\(?[A-Za-z0-9]{1,4}\)?)\s*[)\]]"
)
_LEAD_MARK = re.compile(
    r"^(?:\(([ivxlcdm]+|[a-z]|\d{1,2})\)|([ivxlcdm]+|[a-z]|\d{1,2})[.)]|([IVXLC]+|[A-Z]))\s+"
)
_TAIL_MARK = re.compile(r"\(([A-Z]|[ivxlc]+)\)\s*$")
_RATIO = re.compile(r"(?i)\b(?:intensity|ratio)\b|(?<!\bas )\bper\s+(?!cent\b)")
_RATIO_HEAD = re.compile(
    r"(?i)\(\s*[A-Z]\s*/\s*[A-Z]\s*\)|%\s*(?:change|growth)|(?:change|growth)\s*%"
)
_TAKEN = re.compile(r"(?i)^(?:less\b|(?:de|re)ductions?\b|write[-\s]?(?:offs?|backs?)\b)")
_LEADS = re.compile(r"(\(?-?[\d,]*\d(?:\.\d+)?\)?)\s+(?=\(?[A-Za-z]{3,})")  # a figure, then words
_IN_UNIT = re.compile(r"\(\s*in\s+[^()]+\)", re.IGNORECASE)
_DASHES = re.compile(r"[‐‑‒–—―−]")
_BULLETS = frozenset("●•▪◦■□➢►-")
_MARK = re.compile(
    r"<sup>.*?</sup>|(?<=\w)[*#^$@†‡§]{1,2}(?![*#^$@†‡§])|(?<![\w*#^$@†‡§])[*#^$@†‡§]{1,2}(?=\s|$)"
)


@dataclass(frozen=True)
class Finding:
    """One check failing on one gold table, and what it found."""

    key: Key
    check: str
    detail: str

    @property
    def where(self) -> str:
        """The part of the detail before its colon: the row and column, or what kind of finding."""
        return self.detail.split(":")[0]


@dataclass(frozen=True)
class Printed:
    """What the page prints for a gold table: the lines in its boxes, first box first, and the
    words of each page an outside title or unit names, as one text per page."""

    lines: tuple[str, ...]
    pages: Mapping[int, str] = field(default_factory=dict[int, str])


@dataclass(frozen=True)
class Form:
    """A statutory format: under a title it matches, its fields found in this order (one row after
    another where `adjacent`), its total adds its parts, each with its sign, across sections."""

    name: str
    title: str  # a pattern the table's title starts with
    fields: tuple[str, ...]  # patterns for whole labels, a bracketed tail allowed
    total: int  # the field that adds the parts
    parts: tuple[tuple[int, int], ...]  # (sign, field)
    adjacent: bool = False
    last: frozenset[int] = frozenset()  # fields taking their last match, not their first


FORMS: tuple[Form, ...] = (  # by name
    Form(
        "AOC-1 Part A",
        r"part\s*[\"“”']?a[\"“”']?\s*:?\s*subsidiaries\b",
        (
            r"share\s+capital",
            r"reserves\s*(?:&|and)\s*surplus",
            r"total\s+assets",
            r"total\s+liabilities",
        ),
        total=2,
        parts=((1, 0), (1, 1), (1, 3)),
        adjacent=True,
    ),
    Form(
        "Changes in inventories",
        r"(?:\d+\.\s*)?changes\s+in\s+inventories\b",
        (
            r"inventories\s*(?:\(\s*at\s+(?:the\s+)?close\s*\)|at\s+the\s+(?:close|end)(?:\s+of\s+the\s+year)?)",
            r"total",
            r"inventories\s*(?:\(\s*at\s+(?:the\s+)?commencement\s*\)"
            r"|at\s+the\s+(?:commencement|beginning)(?:\s+of\s+the\s+year)?)",
            r"total",
            r"total",
        ),
        total=4,
        parts=((1, 3), (-1, 1)),  # opening less closing
        last=frozenset({3, 4}),
    ),
)


ACCEPTED: dict[tuple[Key, str, str], str] = {  # (table, check, where): why it stands, by key
}


def _plain(text: str) -> str:
    return _SUP.sub(r"\1", text)


def _rows(grid: Grid) -> dict[int, dict[int, GridCell]]:
    out: dict[int, dict[int, GridCell]] = {}
    for c in grid.cells:
        out.setdefault(c.row, {})[c.col] = c
    return out


def _size(grid: Grid) -> tuple[int, int]:
    return (
        max((c.row + c.rows for c in grid.cells), default=0),
        max((c.col + c.cols for c in grid.cells), default=0),
    )


def check_grid(gold: Gold) -> list[str]:
    """Spans of at least one, no two cells over one position, the header no longer than the grid."""
    out: list[str] = []
    seen: set[tuple[int, int]] = set()
    for c in gold.grid.cells:
        if c.rows < 1 or c.cols < 1:
            out.append(f"cell {c.row},{c.col} spans {c.rows}x{c.cols}")
        for r in range(c.row, c.row + c.rows):
            for k in range(c.col, c.col + c.cols):
                if (r, k) in seen:
                    out.append(f"two cells at {r},{k}")
                seen.add((r, k))
    rows, _ = _size(gold.grid)
    if gold.grid.header > rows:
        out.append(f"header of {gold.grid.header} rows in a grid of {rows}")
    return out


def check_empty(gold: Gold) -> list[str]:
    """No body row and no column without a word."""
    grid = gold.grid
    rows, cols = _size(grid)
    worded = [c for c in grid.cells if c.text.strip()]
    filled_rows = {r for c in worded for r in range(c.row, c.row + c.rows)}
    filled_cols = {k for c in worded for k in range(c.col, c.col + c.cols)}
    empty = [f"row {r}" for r in range(grid.header, rows) if r not in filled_rows]
    return [*empty, *(f"column {k}" for k in range(cols) if k not in filled_cols)]


def _split_marks(raised: str, marks: Iterable[str]) -> bool:
    """Whether a raised run is one note's mark or several printed together."""
    known = sorted({m for m in marks if m}, key=len, reverse=True)
    return (
        bool(known) and re.fullmatch(f"(?:{'|'.join(map(re.escape, known))})+", raised) is not None
    )


def check_notes(gold: Gold) -> list[str]:
    """Every raised mark has its note, ®, ™ and © aside, and every note's mark prints in a cell or
    the title."""
    marks = [n.mark for n in gold.grid.notes]
    raised = {m for c in gold.grid.cells for m in _SUP.findall(c.text) if m.strip("®™© ")}
    texts = [_plain(c.text) for c in gold.grid.cells] + [_plain(gold.grid.title)]
    out = [f"mark {m!r} has no note" for m in sorted(raised) if not _split_marks(m, marks)]
    out += [f"note {m!r} marks no cell" for m in marks if m and not any(m in t for t in texts)]
    return out


def check_title(gold: Gold) -> list[str]:
    """The title is no header row, and a title printed outside the box is stated."""
    grid = gold.grid
    rows = _rows(grid)
    heads = [
        " ".join(rows[r][k].text for k in sorted(rows[r])) for r in range(grid.header) if r in rows
    ]
    out = (
        [f"title {grid.title[:40]!r} is a header row"] if grid.title and grid.title in heads else []
    )
    if gold.outside.title is not None and not grid.title:
        out.append(f"title printed on p{gold.outside.title} but none stated")
    return out


def check_unit(gold: Gold) -> list[str]:
    """A stated unit is a scale or an "(in ...)" unit, and one printed outside the box is stated."""
    unit = gold.grid.unit
    stated = bool(scale_of(unit) or _IN_UNIT.fullmatch(unit))
    out = [f"unit {unit!r} states no scale"] if unit and not stated else []
    if gold.outside.unit is not None and not unit:
        out.append(f"unit printed on p{gold.outside.unit} but none stated")
    return out


def _unclean(text: str) -> bool:
    return text != text.strip() or "  " in text or "\n" in text or bool(_TAG.search(text))


def check_text(gold: Gold) -> list[str]:
    """No text with spaces at an end, two spaces, a line break or a tag but <sup>."""
    grid = gold.grid
    out = [f"cell {c.row},{c.col} {c.text[:40]!r}" for c in grid.cells if _unclean(c.text)]
    named = [("title", grid.title), ("unit", grid.unit), *(("note", n.text) for n in grid.notes)]
    return out + [f"{what} {text[:40]!r}" for what, text in named if _unclean(text)]


def serial_column(grid: Grid) -> bool:
    """Whether the first column holds serial numbers beside words: most of its body cells numbering
    marks, most of the second's words."""
    first = [
        c
        for c in grid.cells
        if c.col == 0 and c.cols == 1 and c.row >= grid.header and c.text.strip()
    ]
    if (
        len(first) < 2
        or sum(bool(NUMBERING.match(c.text.strip())) for c in first) * 5 < len(first) * 3
    ):
        return False
    second = [c for c in grid.cells if c.col == 1 and c.row >= grid.header and c.text.strip()]
    return bool(second) and sum(any(ch.isalpha() for ch in c.text) for c in second) * 2 >= len(
        second
    )


def headed_serials(grid: Grid) -> bool:
    """Whether a header row prints a heading over the first column alone."""
    return any(
        c.row < grid.header and c.col == 0 and c.cols == 1 and c.text.strip() for c in grid.cells
    )


def check_serial(gold: Gold) -> list[str]:
    """A serial column prints under a heading of its own; one with none joins its labels."""
    grid = gold.grid
    return (
        ["serial column with no heading of its own"]
        if serial_column(grid) and not headed_serials(grid)
        else []
    )


def _value(cell: GridCell | None) -> tuple[float, int] | None:
    """A cell's figure and its decimals, a percentage as its number; None for words."""
    text = re.sub(r"<sup>.*?</sup>", "", cell.text).strip() if cell else ""
    text = text.replace(" ", ",") if _SPACED.fullmatch(text) else text  # 88 777 groups by space
    text = lead.group(1) if (lead := _LEADS.match(text)) else text
    if not is_figure(text):
        return None
    read = number(text)
    return None if read is None else (read[0], read[1])


def _label(cells: Mapping[int, GridCell]) -> str:
    return next(
        (_plain(c.text) for _, c in sorted(cells.items()) if re.search(r"[A-Za-z]", c.text)), ""
    )


def _adds_up(total: tuple[float, int], items: Sequence[float]) -> bool:
    """Whether items add to a total, give or take half a unit in its last printed place for each
    rounded figure, the total's own included."""
    return abs(sum(items) - total[0]) <= 10 ** -total[1] * (len(items) + 1) / 2 + 1e-9


def _label_column(grid: Grid) -> int:
    """The column most body rows print their first words in."""
    rows = _rows(grid)
    firsts = Counter(
        min(k for k, c in cells.items() if re.search(r"[A-Za-z]", c.text))
        for r, cells in rows.items()
        if r >= grid.header and any(re.search(r"[A-Za-z]", c.text) for c in cells.values())
    )
    return firsts.most_common(1)[0][0] if firsts else 0


def _references(grid: Grid, col: int) -> bool:
    """Whether a column numbers its rows, (i), (ii), or under Sr. No., names their notes or
    schedules, or holds a ratio, % (B/A) or % change, rather than amounts."""
    head = " ".join(_plain(c.text) for c in grid.cells if c.col == col and c.row < grid.header)
    body = [_plain(c.text).strip() for c in grid.cells if c.col == col and c.row >= grid.header]
    numbers = any(NUMBERING.fullmatch(t) and not is_figure(t) for t in body if t)
    return (
        numbers
        or bool(_RATIO_HEAD.search(head))
        or bool(re.search(r"(?i)\b(?:notes?|sch(?:edule)?|s[lr]\.?\s*no)\b", head))
    )


def _mark(text: str) -> str:
    return text.strip("()[]. ").lower()


@dataclass(frozen=True)
class _Sheet:
    """A gold grid read for its sums: its body rows, label column, columns of amounts and of
    reference marks, each row's name with its leading mark cut, and the marks each row bears."""

    grid: Grid
    rows: dict[int, dict[int, GridCell]]
    label: int
    amounts: tuple[int, ...]
    names: dict[int, str]
    marks: dict[int, frozenset[str]]

    def figure(self, r: int, k: int) -> tuple[float, int] | None:
        return _value(self.rows.get(r, {}).get(k))

    def percent(self, r: int, k: int) -> bool:
        """Whether a figure is a percentage, by its own % sign or its column's heading."""
        cell = self.rows.get(r, {}).get(k)
        head = " ".join(
            _plain(c.text) for c in self.grid.cells if c.col == k and c.row < self.grid.header
        )
        return bool(cell and "%" in cell.text) or "%" in head

    def heading(self, r: int) -> bool:
        """Whether a row prints nothing in the amounts, a dash counting as printed."""
        cells = self.rows.get(r, {})
        return not any(_plain(cells[k].text).strip() for k in self.amounts if k in cells)


def _sheet(grid: Grid) -> _Sheet:
    rows = _rows(grid)
    label = _label_column(grid)
    ncols = _size(grid)[1]
    refs = [k for k in range(label + 1, ncols) if _references(grid, k)]
    names: dict[int, str] = {}
    marks: dict[int, frozenset[str]] = {}
    for r, cells in rows.items():
        name = _label(cells)
        lead = _LEAD_MARK.match(name)
        tail = _TAIL_MARK.search(name)
        found = {_mark(cells[k].text) for k in refs if k in cells and cells[k].text.strip()}
        found |= {_mark(next(g for g in m.groups() if g)) for m in (lead, tail) if m}
        names[r] = name[lead.end() :] if lead else name
        marks[r] = frozenset(found)
    amounts = tuple(k for k in range(label + 1, ncols) if k not in refs)
    return _Sheet(grid, rows, label, amounts, names, marks)


def _named_rows(sheet: _Sheet, r: int) -> list[tuple[int, int]] | None:
    """The rows a total names, (9+10) or [(i)+(ii)], each with its sign: the nearest row above
    bearing each mark; None when it names none or a mark is not found."""
    found = _NAMED.search(sheet.names[r])
    if not found:
        return None
    out: list[tuple[int, int]] = []
    for sign, mark in re.findall(r"([+\-–]?)\s*\(?([A-Za-z0-9]{1,4})\)?", found.group(1)):
        row = next((q for q in range(r - 1, -1, -1) if _mark(mark) in sheet.marks.get(q, ())), None)
        if row is None:
            return None
        out.append((-1 if sign in "-–" and sign else 1, row))
    return out


def _form_sums(sheet: _Sheet) -> dict[int, list[tuple[int, int]]]:
    """The total of each `FORMS` format the table prints, named as its parts with their signs."""
    named: dict[int, list[tuple[int, int]]] = {}
    for form in FORMS:
        if not re.match(form.title, sheet.grid.title, re.IGNORECASE):
            continue
        rows = _fields(sheet.names, form, 0, sheet.grid.header)
        if rows is not None:
            named[rows[form.total]] = [(sign, rows[i]) for sign, i in form.parts]
    return named


def _fields(names: Mapping[int, str], form: Form, i: int, start: int) -> list[int] | None:
    """The rows of a format's fields from the i-th on, each below the one before; None if any
    is missing."""
    if i == len(form.fields):
        return []
    field = re.compile(rf"(?i)^(?:{form.fields[i]})\s*(?:\([^()]*\))?$")
    rows = [r for r in sorted(names) if r >= start and field.match(names[r].strip())]
    if form.adjacent and i:
        rows = rows[:1] if rows and rows[0] == start else []
    for r in reversed(rows) if i in form.last else rows:
        if (rest := _fields(names, form, i + 1, r + 1)) is not None:
            return [r, *rest]
    return None


def _breakdowns(sheet: _Sheet, sums: frozenset[int]) -> frozenset[int]:
    """Rows printed under a row as its breakdown: two or more line items straight below it that add
    to it exactly in every column it prints a figure in."""
    out: set[int] = set()
    body = range(sheet.grid.header, _size(sheet.grid)[0])
    for p in body:
        if p in out or p in sums or sheet.heading(p):
            continue
        figures = {k: v for k in sheet.amounts if (v := sheet.figure(p, k)) is not None}
        if not any(v[0] for v in figures.values()):
            continue
        below: list[int] = []
        for q in range(p + 1, body.stop):
            if q in sums or sheet.heading(q):
                break
            below.append(q)
            parts = {k: [x[0] for q2 in below if (x := sheet.figure(q2, k))] for k in figures}
            if all(round(sum(parts[k]), v[1]) == v[0] for k, v in figures.items()) and any(
                sum(1 for x in parts[k] if x) >= 2 for k in figures
            ):
                out.update(below)
                break
    return frozenset(out)


def check_totals(gold: Gold) -> list[str]:
    """Every section adds up: a Total, bare Net or Balance row closing line items since the last
    total or heading adds them in each column of amounts, and perhaps the totals and items above
    those; a "Less" or "Deduction" row taken away, an earlier total standing for the rows it added.
    A total with no line items of its own is a measure, not a sum, unless it adds the totals above.
    A total naming its rows, (9+10), adds those, as does a statutory format in `FORMS` across
    sections. A row adding the rows since a total exactly in every column, two or more of them in
    one, is an unnamed subtotal; rows adding exactly to the row above them are its breakdown, left
    out; a profit or loss line is counted but closes the rows above it; a Total row the section's
    closing total adds as a line item is one. Under a "Less" heading a total is either the
    section's own, taken away from then on, or the net after it."""
    sheet = _sheet(gold.grid)
    body = range(gold.grid.header, _size(gold.grid)[0])
    named = {r: rows for r in body if (rows := _named_rows(sheet, r)) is not None}
    named |= _form_sums(sheet)
    sums = frozenset(r for r in body if _SUMS.match(sheet.names[r]) or r in named)
    parts = _breakdowns(sheet, sums | frozenset(r for r in body if _RESULT.match(sheet.names[r])))
    out, _ = _totals(sheet, named, sums, parts)
    for r in sorted({int(f.split()[1]) for f in out} - set(named)):
        trial, closed = _totals(sheet, named, sums - {r}, parts)
        after = min((q for q in sums if q > r), default=None)
        if after is not None and all(closed.get(after, [False])):
            sums, out = sums - {r}, trial  # a line item named Total, as the closing total adds
    return out


def _totals(
    sheet: _Sheet,
    named: dict[int, list[tuple[int, int]]],
    sums: frozenset[int],
    parts: frozenset[int],
) -> tuple[list[str], dict[int, list[bool]]]:
    """The totals findings of every column of amounts, unnamed subtotals found first, and per
    total whether it added line items of its own in each column."""
    exact: dict[int, list[bool]] = defaultdict(list)
    several: set[int] = set()
    for k in sheet.amounts:
        _walk(sheet, k, named, sums, parts, exact, several, defaultdict(list))
    sums |= frozenset(r for r in several if all(exact[r]))
    closed: dict[int, list[bool]] = defaultdict(list)
    out = [
        f
        for k in sheet.amounts
        for f in _walk(sheet, k, named, sums, parts, exact, several, closed)
    ]
    return out, closed


def _walk(
    sheet: _Sheet,
    k: int,
    named: dict[int, list[tuple[int, int]]],
    sums: frozenset[int],
    parts: frozenset[int],
    exact: dict[int, list[bool]],
    several: set[int],
    closed: dict[int, list[bool]],
) -> list[str]:
    """The totals findings in column k, noting per line item whether it adds the rows since a total
    exactly (`exact`) and whether two or more nonzero rows did (`several`), and per total whether
    it added line items of its own (`closed`)."""
    out: list[str] = []
    items: list[float] = []
    since = 0  # where the line items after the last total start
    less: int | None = None  # where the items under a "Less" heading start
    for r in range(sheet.grid.header, _size(sheet.grid)[0]):
        name = sheet.names[r]
        value = sheet.figure(r, k)
        if r in parts or _RATIO.search(name):
            continue
        if value is None:
            if sheet.heading(r):
                since = len(items)  # a heading opens a section
                less = len(items) if less is None and _LESS.match(name) else less
            continue
        where = f"row {r} col {k}: {value[0]:g}"
        if r in named:
            terms = [(sign, sheet.figure(q, k)) for sign, q in named[r]]
            if all(v for _, v in terms):
                added = [sign * v[0] for sign, v in terms if v]
                if not _adds_up(value, added):
                    out.append(f"{where} but the rows it names add to {sum(added):g}")
            items, since, less = [value[0]], 1, None
            continue
        if _RESULT.match(name):
            items.append(value[0])  # a difference: counted on, but the rows above are closed
            since, less = len(items), None
            continue
        if r not in sums:
            section = items[since:]
            adds = bool(section) and round(sum(section), value[1]) == value[0]
            exact[r].append(adds)
            if adds and sum(1 for x in section if x) >= 2:
                several.add(r)
            items.append(-abs(value[0]) if _TAKEN.match(name) else value[0])
            continue
        if less is not None and len(items) > less and _adds_up(value, items[less:]):
            items, since, less = [*items[:less], -value[0]], less, None
            continue
        if less is not None:
            items = [*items[:less], *(-x for x in items[less:])]
        fresh = len(items) - since
        runs = [n for n in range(1, len(items) + 1) if _adds_up(value, items[-n:])]
        run = next((n for n in runs if n >= fresh), None)
        closed[r].append(run is not None and fresh > 0)
        section = items[since:]
        if run is None and sheet.percent(r, k) and section:
            if min(section) <= value[0] <= max(section):
                run = 0  # rates: their total is an average, not a sum
        if run is None and not fresh:
            run = 0  # no line items of its own: a measure, not a sum
        if run is None and runs:
            out.append(f"{where} adds only the last {runs[0]} of the {fresh} rows since a total")
        elif run is None and items:
            out.append(f"{where} but the rows since a total add to {sum(items[since:]):g}")
        items = [*items[: -run if run else len(items)], value[0]]
        since, less = len(items), None
    return out


FILE_CHECKS: dict[str, Callable[[Gold], list[str]]] = {  # in the order they are numbered
    "grid": check_grid,
    "empty": check_empty,
    "notes": check_notes,
    "title": check_title,
    "unit": check_unit,
    "text": check_text,
    "serial": check_serial,
    "totals": check_totals,
}


def _squeezed(text: str) -> str:
    return re.sub(r"[\s()`]|</?sup>|₹", "", _DASHES.sub("-", text))


def _words(texts: Iterable[str]) -> Counter[str]:
    joined = " ".join(_plain(t) for t in texts)
    joined = re.sub(r"\x02\s*", "-", _DASHES.sub("-", joined))
    return Counter(w for w in joined.split() if w not in _BULLETS)


def _gold_texts(
    gold: Gold, inside: Sequence[Gold], printed: Sequence[str] = ()
) -> tuple[list[str], list[str]]:
    """The texts a gold table must print in its box (a title or unit a cell or row holds once), and
    those it may (notes, nested tables, a header the box prints none of, carried from above, and a
    header cell its title prints too, as the years of a column split by year)."""
    grid = gold.grid
    head = [c.text for c in grid.cells if c.row < grid.header]
    page = _words(printed)
    carried = bool(head) and not any(
        w in page for w in _words(head) if len(w) > 2 and any(ch.isalpha() for ch in w)
    )
    titled = {
        c.text
        for c in grid.cells
        if c.row < grid.header and c.text and _squeezed(c.text) in _squeezed(grid.title)
    }
    must = [
        c.text for c in grid.cells if not (c.row < grid.header and (carried or c.text in titled))
    ]
    held = [_squeezed(c.text) for c in grid.cells]
    held += [_squeezed("".join(c.text for _, c in sorted(r.items()))) for r in _rows(grid).values()]
    for text, page in ((grid.title, gold.outside.title), (grid.unit, gold.outside.unit)):
        if page is None and not any(_squeezed(text) in h for h in held):
            must.append(text)  # once, unless a cell already holds it
        held.append(_squeezed(text))
    may = [t for n in grid.notes for t in (n.mark, n.text)]
    may += head if carried else [t for t in head if t in titled]
    may += [c.text for g in inside for c in g.grid.cells]
    may += [t for g in inside for t in (g.grid.title, g.grid.unit)]
    may += [t for g in inside for n in g.grid.notes for t in (n.mark, n.text)]
    return must, may


def _less_repeated(gold: Gold, lost: Counter[str]) -> tuple[Counter[str], Counter[str]]:
    """The printed words not in the gold less a continued table's header, unit and title, once for
    each later box that prints them again; and, casefolded, the letters of those left unmatched,
    for a header broken over lines or cased differently in a later box."""
    texts = [c.text for c in gold.grid.cells if c.row < gold.grid.header]
    texts += [gold.grid.unit, gold.grid.title]
    left = Counter({w: n * len(gold.continued) for w, n in _words(texts).items()})
    return lost - left, Counter(ch.casefold() for ch in _letters(left - lost).elements())


def _spent(letters: Counter[str], spare: Counter[str]) -> Counter[str]:
    """Letters less those a spare set covers, whatever their case."""
    left = Counter(spare)
    out: Counter[str] = Counter()
    for ch, n in letters.items():
        taken = min(n, left[ch.casefold()])
        left[ch.casefold()] -= taken
        if n - taken:
            out[ch] = n - taken
    return out


def _letters(words: Counter[str]) -> Counter[str]:
    return Counter(ch for word, n in words.items() for ch in re.sub(r"\W", "", word) * n)


def _subscripts(texts: Iterable[str]) -> Counter[str]:
    """Digits printed after letters inside a word, CO2, CH4: subscripts a page may not carry."""
    return Counter(d for w in _words(texts).elements() for d in re.findall(r"(?<=[A-Za-z])\d", w))


def check_words(gold: Gold, printed: Printed, inside: Sequence[Gold] = ()) -> list[str]:
    """Every word printed in the box is in the gold, and every gold word is printed: soft hyphens
    joined, bullets and dash forms aside, a Total label the gold adds allowed, words broken over
    lines differently passing on their letters (a subscript digit the page drops allowed), raised
    marks read apart, glued or dropped."""
    texts = _gold_texts(gold, inside, printed.lines)
    best: tuple[Counter[str], Counter[str]] | None = None
    for on_page, in_gold in product(_MARK_READINGS, repeat=2):
        must, may = ([in_gold(t) for t in side] for side in texts)
        page = _words(on_page(t) for t in printed.lines)
        lost, spare = _less_repeated(gold, page - _words([*must, *may]))
        added = _words(must) - page
        labelled = added - Counter({"Total": len(gold.grid.cells)})  # Total labels the gold adds
        for gone in (added, labelled):
            unprinted = _letters(gone) - _letters(lost)
            extra = _spent(_letters(lost) - _letters(gone), spare)
            if not extra and not unprinted - _subscripts(must):
                return []  # the same letters and digits, only broken or spaced differently
        added = labelled
        if best is None or lost.total() + added.total() < best[0].total() + best[1].total():
            best = (lost, added)
    lost, added = best or (Counter[str](), Counter[str]())
    out = [f"printed, not in gold: ({lost.total()}) {' '.join(list(lost)[:8])}"] if lost else []
    return out + (
        [f"in gold, not printed: ({added.total()}) {' '.join(list(added)[:8])}"] if added else []
    )


def _figures(texts: Iterable[str]) -> Counter[float]:
    out: Counter[float] = Counter()
    for w in _words(texts).elements():
        read = number(w) if is_figure(w) else None
        if read is not None:
            out[read[0]] += 1
    return out


def _embedded(texts: Iterable[str]) -> Counter[float]:
    """The numbers printed inside words, CO2, Maharashtra-431731, 1st, (6.04)34.29, by size."""
    out: Counter[float] = Counter()
    for w in _words(texts).elements():
        if is_figure(w):
            continue
        for run in re.findall(r"\d[\d,]*(?:\.\d+)?", w):
            read = number(run)
            if read is not None:
                out[abs(read[0])] += 1
    return out


_MARK_READINGS: tuple[Callable[[str], str], ...] = (  # a raised mark apart, glued, dropped
    lambda t: _SUP.sub(r" \1 ", t),
    lambda t: _SUP.sub(r"\1", t),
    lambda t: _SUP.sub(" ", t),
)


def _unless_embedded(found: Counter[float], inside: Counter[float]) -> Counter[float]:
    """The figures in `found` not printed inside a word on the other side, sign aside."""
    left = Counter(inside)
    out: Counter[float] = Counter()
    for value, n in found.items():
        taken = min(n, left[abs(value)])
        left[abs(value)] -= taken
        if n - taken:
            out[value] = n - taken
    return out


def check_figures(gold: Gold, printed: Printed, inside: Sequence[Gold] = ()) -> list[str]:
    """Every figure printed in the box is in the gold, with its value and sign, as many times; one
    printed inside a word on one side (a subscript, a hyphen broken over lines) counts on the
    other, and each side's raised marks are read apart, glued or dropped, whichever fits best."""
    texts = _gold_texts(gold, inside, printed.lines)
    repeated = [c.text for c in gold.grid.cells if c.row < gold.grid.header for _ in gold.continued]
    best: tuple[Counter[float], Counter[float]] | None = None
    for on_page, in_gold in product(_MARK_READINGS, repeat=2):
        must, may = ([in_gold(t) for t in side] for side in texts)
        page_texts = [on_page(t) for t in printed.lines]
        page = _figures(page_texts)
        lost = page - _figures([*must, *may]) - _figures(in_gold(t) for t in repeated)
        lost = _unless_embedded(lost, _embedded([*must, *may]))
        added = _unless_embedded(_figures(must) - page, _embedded(page_texts))
        if best is None or lost.total() + added.total() < best[0].total() + best[1].total():
            best = (lost, added)
    lost, added = best or (Counter[float](), Counter[float]())
    show = lambda c: " ".join(f"{v:g}" + (f"×{n}" if n > 1 else "") for v, n in list(c.items())[:8])  # noqa: E731
    out = [f"printed, not in gold: {show(lost)}"] if lost else []
    return out + ([f"in gold, not printed: {show(added)}"] if added else [])


def check_marks(gold: Gold, printed: Printed, inside: Sequence[Gold] = ()) -> list[str]:
    """Every mark printed in the box sits on the same word in the gold, or in a table printed in
    the same box, or opens a note; and the gold holds no mark the box does not print on its word,
    raised or not."""
    joined: list[str] = []
    cells: list[str] = []
    for g in (gold, *inside):
        rows: dict[int, list[str]] = {}
        for c in sorted(g.grid.cells, key=lambda c: (c.row, c.col)):
            rows.setdefault(c.row, []).append(c.text)
        joined += [_squeezed("".join(texts)) for texts in rows.values()]
        cells += [_squeezed(c.text) for c in g.grid.cells] + [_squeezed(g.grid.title)]
        cells += [_squeezed(n.mark + n.text) for n in g.grid.notes]
    seen: list[str] = []
    out: list[str] = []
    for line in printed.lines:
        for m in _MARK.finditer(line):
            seen.append(_squeezed(m.group(0)))
            word = (
                (line[: m.start()].split() or [""])[-1]
                if not line[m.start() - 1 : m.start()].isspace()
                else ""
            )
            before = _squeezed(word + m.group(0))
            if not any(before in t for t in (*joined, *cells)):
                out.append(f"printed mark not in place: …{line[max(0, m.start() - 40) : m.end()]}")
    stream = _squeezed(" ".join(_SUP.sub(r"\1", t) for t in printed.lines))
    held: Counter[str] = Counter()
    for c in gold.grid.cells:
        for m in _MARK.finditer(c.text):
            word = (c.text[: m.start()].split() or [""])[-1]
            if _squeezed(_SUP.sub(r"\1", word + m.group(0))) not in stream or not word:
                held[_squeezed(m.group(0))] += 1  # unless printed on its word, raised or not
    loose = Counter(
        t.strip("()") for line in printed.lines for t in re.findall(r"\(\d{1,2}\)", line)
    )
    extra = held - Counter(seen) - loose  # a wrapped heading prints its mark off its last word
    return out + ([f"marks only in gold: {dict(extra)}"] if extra else [])


def check_outside(gold: Gold, printed: Printed, inside: Sequence[Gold] = ()) -> list[str]:
    """A title or unit printed outside the box prints, sentence by sentence (the stop the gold puts
    after a heading aside), on the pages from the one named to the table's."""
    out: list[str] = []
    for what, page, text in (
        ("title", gold.outside.title, gold.grid.title),
        ("unit", gold.outside.unit, gold.grid.unit),
    ):
        if page is None or not text:
            continue
        printed_text = "".join(printed.pages.get(p, "") for p in range(page, gold.page + 1))
        pages = _squeezed(printed_text.replace("\x02", ""))  # a line broken inside a word
        parts = [p for p in re.split(r"(?<!\bNo)(?<=[.:])\s+", _plain(text)) if p.strip()]
        missing = [p for p in parts if _squeezed(p.rstrip(".: ")) not in pages]
        out += [f"{what} part {p[:40]!r} not on p{page}-{gold.page}" for p in missing]
    return out


def check_order(gold: Gold, printed: Printed, inside: Sequence[Gold] = ()) -> list[str]:
    """The gold's body rows follow the printed order: each row's first two words found after the
    row before's; a row heading the rows below it (their label cells empty) found by its next
    cell, as its label may print centred beside them."""
    stream = _squeezed("".join(printed.lines))
    rows = _rows(gold.grid)
    body = [r for r in sorted(rows) if r >= gold.grid.header]
    first = min((k for r in body for k in rows[r]), default=0)
    at = 0
    out: list[str] = []
    for r in body:
        cells = rows[r]
        heads = (
            r + 1 in rows and not _plain(rows[r + 1].get(first, GridCell(0, 0, "")).text).strip()
        )
        text = _label({k: c for k, c in cells.items() if k > first} if heads else cells)
        key = _squeezed(" ".join(text.split()[:2]))  # a cell's first line ends anywhere past them
        if len(key) < 6:
            continue
        found = stream.find(key, at)
        if found >= 0:
            at = found
        elif stream.find(key) >= 0:
            out.append(f"row {r} {key!r} prints before the row above it")
    return out


PAGE_CHECKS: dict[str, Callable[[Gold, Printed, Sequence[Gold]], list[str]]] = {  # numbered order
    "words": check_words,
    "figures": check_figures,
    "marks": check_marks,
    "outside": check_outside,
    "order": check_order,
}
CHECKS = (*FILE_CHECKS, *PAGE_CHECKS, "box")  # every check a table can be held out of


def file_findings(golds: Iterable[Gold], every: bool = False) -> list[Finding]:
    """Every file check's findings over the gold tables, accepted ones and those of checks a table
    is held out of left out unless `every`."""
    found = [
        (g, Finding(g.key, name, d))
        for g in golds
        for name, check in FILE_CHECKS.items()
        for d in check(g)
    ]
    return [f for g, f in found if every or not (accepted(f) or on_hold(g, f))]


def accepted(finding: Finding) -> bool:
    """Whether a finding is accepted by its place, or by its row across every column."""
    row = finding.where.split(" col ")[0]
    return any((finding.key, finding.check, w) in ACCEPTED for w in (finding.where, row))


def page_findings(
    gold: Gold, printed: Printed, inside: Sequence[Gold] = (), every: bool = False
) -> list[Finding]:
    """Every page check's findings on one gold table, accepted ones and those of checks it is held
    out of left out unless `every`."""
    found = [
        Finding(gold.key, name, d)
        for name, check in PAGE_CHECKS.items()
        for d in check(gold, printed, inside)
    ]
    return found if every else [f for f in found if not accepted(f) and not on_hold(gold, f)]


def on_hold(gold: Gold, finding: Finding) -> bool:
    """Whether a finding is of a check its table is held out of."""
    return finding.check in dict(gold.hold)


def stale_holds(golds: Iterable[Gold], findings: Iterable[Finding]) -> list[Finding]:
    """The holds no finding (held ones kept) needs any more: a held check its table passes, or a
    check no such name."""
    failing = {(f.key, f.check) for f in findings}
    return [
        Finding(g.key, "stale", f"{check} on hold ({why}), but " + reason)
        for g in golds
        for check, why in g.hold
        for reason in (
            ["no check of that name"]
            if check not in CHECKS
            else ["it passes"]
            if (g.key, check) not in failing
            else []
        )
    ]


def stale_acceptances(findings: Iterable[Finding], checks: Iterable[str]) -> list[Finding]:
    """The acceptances of these checks that none of these findings (accepted ones kept) matches."""
    used = {(f.key, f.check, w) for f in findings for w in (f.where, f.where.split(" col ")[0])}
    wanted = set(checks)
    return [
        Finding(key, "stale", f"{check} {where}: accepted, but no longer found")
        for key, check, where in ACCEPTED
        if check in wanted and (key, check, where) not in used
    ]
