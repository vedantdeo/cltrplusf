"""Tables read in one go (`tables.read.read_chain`): the outside state carrying the header of the
table above down to a table printing none, or going back into that table over a page break."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from cltrplusf.pages import read_words
from cltrplusf.tables import render
from cltrplusf.tables.model import Box, Cell, Kind, Piece, Row, Table
from cltrplusf.tables.read import (
    TableArgs,
    _side_heads,
    next_context,
    read_box,
    read_chain,
    read_table,
)
from cltrplusf.tables.states import (
    Context,
    Holds,
    _holds,
    _said,
    inherits,
    joins,
    kinds_of,
    leaves,
    same_columns,
    unit_of,
    unnoted,
)
from cltrplusf.testing import one_each, piece, printed_pdf

UPPER = [
    (55.0, 700.0, "Particulars"),
    (200.0, 700.0, "2025"),
    (260.0, 700.0, "2024"),
    (55.0, 690.0, "Revenue"),
    (200.0, 690.0, "1,000"),
    (260.0, 690.0, "9,000"),
    (55.0, 680.0, "Other"),
    (200.0, 680.0, "5,000"),
    (260.0, 680.0, "4,000"),
]
BETWEEN = [(55.0, 640.0, "Note: the figures are audited."), (250.0, 630.0, "(Rs. in crore)")]
UPPER_BOX: Box = (45.0, 84.0, 300.0, 116.0)
LOWER_BOX: Box = (45.0, 165.0, 300.0, 186.0)


def _lower(x: float) -> list[tuple[float, float, str]]:
    return [
        (55.0, 620.0, "Cash"),
        (x, 620.0, "3,000"),
        (x + 60.0, 620.0, "2,000"),
        (55.0, 610.0, "Bank"),
        (x, 610.0, "1,000"),
        (x + 60.0, 610.0, "1,000"),
    ]


def _read(tmp_path: Path, lower_x: float | None, lower_page: int = 1) -> list[Table | None]:
    lower = _lower(lower_x) if lower_x is not None else _wider()
    path = printed_pdf(tmp_path / "c.pdf", [*UPPER, *BETWEEN, *lower])
    words = read_words(path, [1])[1]
    return one_each(
        [TableArgs(1, UPPER_BOX, [], words), TableArgs(lower_page, LOWER_BOX, [], words)]
    )


def _wider() -> list[tuple[float, float, str]]:
    return [*_lower(150.0), (260.0, 620.0, "700"), (260.0, 610.0, "600")]


def _header(table: Table | None) -> list[str]:
    assert table is not None
    grid = render.grid(table)
    return [c.text for c in grid.cells if c.row < grid.header]


def test_a_table_printing_no_header_reads_under_the_header_above(tmp_path: Path) -> None:
    upper, lower = _read(tmp_path, 200.0)
    assert upper is not None and lower is not None
    assert (upper.inherited, lower.inherited) == (0, 1), lower.lines
    assert _header(lower) == _header(upper) == ["Particulars", "2025", "2024"]
    assert [r.label for r in lower.rows] == ["Cash", "Bank"]
    assert lower.unit == "(Rs. in crore)" and render.grid(lower).unit == "(Rs. in crore)"


@pytest.mark.parametrize(
    ("lower_x", "lower_page", "unit"),
    [
        pytest.param(None, 1, "(Rs. in crore)", id="a value column more than above: its unit kept"),
        pytest.param(200.0, 3, "", id="the table above two pages up"),
    ],
)
def test_no_header_is_carried_down_when(
    tmp_path: Path, lower_x: float | None, lower_page: int, unit: str
) -> None:
    _, lower = _read(tmp_path, lower_x, lower_page)
    assert lower is not None
    assert lower.inherited == 0, lower.lines
    assert _header(lower) == [] and lower.unit == unit, lower.unit


CARRIED = Context(
    1,
    50.0,
    ((piece("Particulars", 10, 60), piece("2025", 200, 224), piece("2024", 260, 284)),),
    ((0.0, 160.0), (160.0, 230.0), (230.0, 300.0)),
    "(₹ in crore)",
    ("words", "figures", "figures"),
    (0.0, 300.0),
)
UNDER: Box = (0.0, 60.0, 300.0, 90.0)


def _values(*columns: tuple[str, float]) -> list[Piece]:
    return [piece("Cash", 10, 40), *[piece(text, right - 24, right) for text, right in columns]]


FITTING = _values(("3,000", 224), ("2,000", 284))


@pytest.mark.parametrize(
    ("own", "own_header", "context", "page", "box", "expected"),
    [
        pytest.param([FITTING], 0, CARRIED, 1, UNDER, True, id="no header of its own"),
        pytest.param(
            [[piece("(₹ in crore)", 200, 224)], FITTING],
            1,
            CARRIED,
            1,
            UNDER,
            True,
            id="only a unit line of its own",
        ),
        pytest.param(
            [[piece("As at", 200, 224)], FITTING],
            1,
            CARRIED,
            1,
            UNDER,
            False,
            id="a heading of its own",
        ),
        pytest.param([FITTING[1:]], 0, CARRIED, 1, UNDER, True, id="figures with no labels"),
        pytest.param(
            [FITTING, _values(("–", 224), ("–", 284)), _values(("–", 224), ("–", 284))],
            0,
            CARRIED,
            1,
            UNDER,
            True,
            id="figures mostly nil",
        ),
        pytest.param([FITTING], 0, None, 1, UNDER, False, id="no table above"),
        pytest.param(
            [FITTING],
            0,
            replace(CARRIED, header=()),
            1,
            UNDER,
            False,
            id="a table above with no header",
        ),
        pytest.param(
            [FITTING],
            0,
            replace(CARRIED, kinds=("", "", "")),
            1,
            UNDER,
            False,
            id="a table above with an empty body",
        ),
        pytest.param([FITTING], 0, CARRIED, 2, (0, 10, 300, 40), True, id="atop the next page"),
        pytest.param([FITTING], 0, CARRIED, 3, UNDER, False, id="two pages on"),
        pytest.param([FITTING], 0, CARRIED, 1, (0, 50, 300, 90), False, id="not strictly below"),
        pytest.param(
            [[piece("60", 2, 12), *FITTING]], 0, CARRIED, 1, UNDER, True, id="a serial number first"
        ),
        pytest.param(
            [[piece("60", 2, 12), *FITTING[1:]]],
            0,
            CARRIED,
            1,
            UNDER,
            True,
            id="a serial number for its only label",
        ),
        pytest.param(
            [FITTING],
            0,
            replace(CARRIED, kinds=("words", "words", "figures")),
            1,
            UNDER,
            False,
            id="figures where words were",
        ),
        pytest.param(
            [_values(("3,000", 224))], 0, CARRIED, 1, UNDER, False, id="a figure column left empty"
        ),
        pytest.param(
            [_values(("Mumbai", 224), ("2,000", 284))],
            0,
            CARRIED,
            1,
            UNDER,
            False,
            id="words where figures were",
        ),
        pytest.param(
            [_values(("3,000", 200), ("1,500", 224), ("2,000", 284)), FITTING],
            0,
            CARRIED,
            1,
            UNDER,
            True,
            id="two figures in one column on a line of two",
        ),
        pytest.param(
            [_values(("3,000", 195), ("1,500", 224), ("2,000", 284))] * 2 + [FITTING],
            0,
            CARRIED,
            1,
            UNDER,
            False,
            id="a column more, two figures in one on most lines",
        ),
        pytest.param(
            [_values(("3,000", 324), ("2,000", 384))],
            0,
            CARRIED,
            1,
            (100, 60, 480, 90),
            True,
            id="shifted with its box's left side",
        ),
        pytest.param(
            [_values(("3,000", 324), ("2,000", 384))],
            0,
            CARRIED,
            1,
            (80, 60, 400, 90),
            True,
            id="shifted with its box's right side",
        ),
        pytest.param(
            [_values(("3,000", 324), ("2,000", 384))],
            0,
            CARRIED,
            1,
            (0, 60, 300, 90),
            False,
            id="shifted in a box that is not",
        ),
        pytest.param(
            [[piece("Cash", 10, 40), piece("held", 200, 224)]],
            0,
            replace(CARRIED, kinds=("words", "words", "words")),
            1,
            UNDER,
            False,
            id="words, a column of words left empty",
        ),
        pytest.param(
            [[piece("Cash", 10, 40), piece("held", 200, 224), piece("Mumbai", 260, 284)]],
            0,
            replace(CARRIED, kinds=("words", "words", "words")),
            1,
            UNDER,
            True,
            id="words in every column",
        ),
        pytest.param(
            [[piece("Cash", 10, 40), piece("held", 200, 224)]],
            0,
            replace(CARRIED, kinds=("words", "words", "")),
            1,
            UNDER,
            True,
            id="words, the column empty above empty too",
        ),
        pytest.param(
            [[piece("105", 10, 24), piece("Cash", 200, 224), piece("Mumbai", 260, 284)]],
            0,
            replace(CARRIED, kinds=("words", "words", "words")),
            1,
            UNDER,
            True,
            id="a large serial number is a label",
        ),
        pytest.param(
            [[piece("1.", 10, 20), piece("105", 170, 190), piece("2,000", 260, 284)]],
            0,
            replace(CARRIED, kinds=("words", "words", "figures"), serials=True),
            1,
            UNDER,
            True,
            id="a figure in the labels after the serial numbers",
        ),
    ],
)
def test_inherits(
    own: list[list[Piece]],
    own_header: int,
    context: Context | None,
    page: int,
    box: Box,
    expected: bool,
) -> None:
    assert (inherits(own, own_header, context, page, box) is not None) is expected


@pytest.mark.parametrize(
    ("own", "box", "shift"),
    [
        pytest.param([FITTING], UNDER, 0.0, id="as they print"),
        pytest.param(
            [_values(("3,000", 324), ("2,000", 384))],
            (100, 60, 480, 90),
            100.0,
            id="by the boxes' left sides",
        ),
        pytest.param(
            [_values(("3,000", 324), ("2,000", 384))],
            (80, 60, 400, 90),
            100.0,
            id="by the boxes' right sides",
        ),
    ],
)
def test_the_carried_header_moves_as_far_as_its_columns_fit(
    own: list[list[Piece]], box: Box, shift: float
) -> None:
    assert inherits(own, 0, CARRIED, 1, box) == shift


def test_a_carried_header_is_printed_over_a_table_shifted_with_its_box(tmp_path: Path) -> None:
    words = read_words(printed_pdf(tmp_path / "a.pdf", UPPER), [1])[1]
    said = [(55.0, 785.0, "The balances are audited.")]
    top = read_words(printed_pdf(tmp_path / "b.pdf", [*said, *_shifted(_top(), 100.0)]), [1])[1]
    upper, lower = one_each(
        [TableArgs(1, UPPER_BOX, [], words), TableArgs(2, _moved(TOP_BOX, 100.0), [], top)]
    )
    assert upper is not None and lower is not None and lower.inherited == 1
    moved = [b.box[0] - a.box[0] for a, b in zip(upper.header[0], lower.header[0], strict=True)]
    assert moved == pytest.approx([100.0] * 3), lower.header


SERIALS = [(55.0, 690.0, "1"), (55.0, 680.0, "2"), (55.0, 670.0, "3")]
NAMED = [(90.0, 690.0, "Alpha Limited"), (90.0, 680.0, "Beta Limited"), (90.0, 670.0, "Gamma")]
SHARES = [(200.0, 690.0, "100.5%"), (200.0, 680.0, "74.5%"), (200.0, 670.0, "51.5%")]


@pytest.mark.parametrize(
    ("heads", "apart", "own", "columns"),
    [
        pytest.param(["", "Name", "Share"], True, [], 3, id="apart above under no heading: apart"),
        pytest.param(["Sr.", "Name", "Share"], False, [], 2, id="with the labels above: with them"),
        pytest.param(
            ["", "Name", "Share"], True, ["Dividend"], 2, id="not carried: as a table on its own"
        ),
    ],
)
def test_serial_numbers_under_a_carried_header_are_a_column_when_they_are_one_above(
    tmp_path: Path, heads: list[str], apart: bool, own: list[str], columns: int
) -> None:
    rows = [*[(200.0, 700.0, t) for t in own], *SERIALS, *NAMED, *SHARES]
    words = read_words(printed_pdf(tmp_path / "s.pdf", rows), [1])[1]
    lefts = zip((55.0, 90.0, 200.0), heads, strict=True)
    context = Context(
        1,
        50.0,
        (tuple(piece(t, x, x + 20) for x, t in lefts if t),),
        ((45.0, 85.0), (85.0, 190.0), (190.0, 300.0)),
        "",
        ("words", "words", "figures"),
        (45.0, 300.0),
        apart,
    )
    table = read_table(1, (45.0, 84.0, 300.0, 126.0), [], words, context=context)
    assert table is not None and (table.inherited == 0) is bool(own), table
    assert len(table.columns) == columns, table.columns


def test_the_context_says_whether_the_serials_are_a_column() -> None:
    for apart in (True, False):
        table = replace(_table(3, header=1), serials=apart)
        assert next_context(table, None, 1, UPPER_BOX).serials is apart


@pytest.mark.parametrize("heads", [["Sr.", "Name", "Share"], ["", "Name", "Share"]])
def test_a_table_says_whether_its_serials_are_a_column(tmp_path: Path, heads: list[str]) -> None:
    head = [(x, 700.0, t) for x, t in zip((55.0, 90.0, 200.0), heads, strict=True) if t]
    words = read_words(printed_pdf(tmp_path / "s.pdf", [*head, *SERIALS, *NAMED, *SHARES]), [1])[1]
    table = read_table(1, (45.0, 84.0, 300.0, 126.0), [], words)
    assert table is not None and table.serials is bool(heads[0]), table


def test_a_table_of_words_says_its_serials_are_a_column(tmp_path: Path) -> None:
    head = [(55.0, 700.0, "Sr."), (90.0, 700.0, "Name"), (200.0, 700.0, "City")]
    cities = [(200.0, y, t) for y, t in ((690.0, "Pune"), (680.0, "Mumbai"), (670.0, "Delhi"))]
    words = read_words(printed_pdf(tmp_path / "w.pdf", [*head, *SERIALS, *NAMED, *cities]), [1])[1]
    cells = [
        Cell("said", r, 0, r + 1, 1, (45.0, 86.0 + 10 * r, 300.0, 94.0 + 10 * r), header=r == 0)
        for r in range(4)
    ]
    table = read_table(1, (45.0, 84.0, 300.0, 126.0), cells, words)
    assert table is not None and table.kind == "text" and table.serials, table


def test_the_context_passes_through_a_table_inheriting_and_restarts_at_one_with_a_header(
    tmp_path: Path,
) -> None:
    upper, lower = _read(tmp_path, 202.0)  # its columns 2 points off, still under the ones above
    first = next_context(upper, None, 1, UPPER_BOX)
    assert [p.text for p in first.header[0]] == ["Particulars", "2025", "2024"], first
    second = next_context(lower, first, 1, LOWER_BOX)
    assert (second.header, second.bottom, second.unit) == (first.header, 186.0, "(Rs. in crore)")
    # the columns it read under, not its own
    assert (second.columns, second.kinds) == (first.columns, first.kinds)
    assert next_context(None, second, 2, LOWER_BOX).header == ()  # a new page: nothing carried


@pytest.mark.parametrize(
    ("inherited", "joined", "page", "carried"),
    [
        pytest.param(1, False, 1, True, id="it read under the header"),
        pytest.param(0, False, 1, False, id="it read under none"),
        pytest.param(0, True, 2, True, id="it was joined to the table printing the header"),
    ],
)
def test_a_header_is_carried_past_a_table_when(
    inherited: int, joined: bool, page: int, carried: bool
) -> None:
    table = _table(3, header=inherited, inherited=inherited)
    after = next_context(table, CARRIED, page, LOWER_BOX, joined)
    assert (after.header == CARRIED.header) is carried, after
    assert (after.page, after.bottom) == (page, LOWER_BOX[3])


def test_a_box_with_no_words_leaves_the_header_on_its_page() -> None:
    assert next_context(None, CARRIED, 1, LOWER_BOX).header == CARRIED.header


def test_a_table_after_one_refused_the_header_is_carried_none(tmp_path: Path) -> None:
    last = [(x, y - 80.0, t) for x, y, t in _lower(200.0)]
    words = read_words(printed_pdf(tmp_path / "r.pdf", [*UPPER, *_wider(), *last]), [1])[1]
    boxes = [UPPER_BOX, LOWER_BOX, (45.0, 245.0, 300.0, 266.0)]
    _, refused, after = one_each([TableArgs(1, box, [], words) for box in boxes])
    assert refused is not None and after is not None
    assert (refused.inherited, after.inherited) == (0, 0), after.lines


TWO = [
    (55.0, 710.0, "(a) By segment"),
    (55.0, 700.0, "Particulars"),
    (200.0, 700.0, "Vehicles"),
    (260.0, 700.0, "Finance"),
    (55.0, 690.0, "Revenue"),
    (200.0, 690.0, "1,000"),
    (260.0, 690.0, "9,000"),
    (55.0, 680.0, "Assets"),
    (200.0, 680.0, "5,000"),
    (260.0, 680.0, "4,000"),
    (55.0, 660.0, "(b) By place"),
    (250.0, 650.0, "(Rs. in crore)"),
    (55.0, 640.0, "Particulars"),
    (200.0, 640.0, "India"),
    (260.0, 640.0, "Abroad"),
    (55.0, 630.0, "Revenue"),
    (200.0, 630.0, "7,000"),
    (260.0, 630.0, "3,000"),
    (55.0, 620.0, "Assets"),
    (200.0, 620.0, "6,000"),
    (260.0, 620.0, "2,000"),
]
TWO_BOX: Box = (45.0, 84.0, 320.0, 178.0)


def _print(table: Table) -> list[str]:
    return [" ".join(p.text for p in line) for line in table.lines]


def _two(
    tmp_path: Path, drop: tuple[float, ...] = (), add: tuple[tuple[float, float, str], ...] = ()
) -> TableArgs:
    printed = [t for t in TWO if t[1] not in drop]
    path = printed_pdf(tmp_path / "two.pdf", [*printed, *add])
    return TableArgs(1, TWO_BOX, [], read_words(path, [1])[1])


def test_a_box_holds_a_second_table_where_its_title_and_unit_print(tmp_path: Path) -> None:
    upper, lower = read_box(_two(tmp_path))
    assert _print(upper)[-1] == "Assets 5,000 4,000", _print(upper)
    assert _print(lower) == [
        "Particulars India Abroad",
        "Revenue 7,000 3,000",
        "Assets 6,000 2,000",
    ], _print(lower)
    assert (lower.title, lower.unit, lower.header_lines) == ("(b) By place", "(Rs. in crore)", 1)
    assert (upper.box[1], lower.box[3]) == (TWO_BOX[1], TWO_BOX[3])
    assert upper.box[3] < lower.box[1], "its title and unit left outside both"


@pytest.mark.parametrize(
    ("drop", "add"),
    [
        pytest.param((650.0,), (), id="no unit line prints"),
        pytest.param((640.0,), (), id="no header follows the unit"),
        pytest.param((680.0, 690.0), (), id="no figures print above it"),
        pytest.param(
            (660.0,),
            ((200.0, 660.0, "Current"), (260.0, 660.0, "Previous")),
            id="column headings print right above the unit",
        ),
    ],
)
def test_a_box_holds_one_table_when(
    tmp_path: Path, drop: tuple[float, ...], add: tuple[tuple[float, float, str], ...]
) -> None:
    held = read_box(_two(tmp_path, drop, add))
    assert len(held) == 1, [_print(t) for t in held]


def test_a_box_with_no_words_holds_no_table() -> None:
    assert read_box(TableArgs(1, TWO_BOX, [], [])) == []


def test_the_next_box_reads_under_the_last_table_a_box_holds(tmp_path: Path) -> None:
    below = tuple((x, 580.0, text) for x, text in ((55.0, "Costs"), (200.0, "10"), (260.0, "20")))
    args = _two(tmp_path, add=below)
    [_, last], [after] = read_chain([args, args._replace(box=(45.0, 200.0, 320.0, 226.0))])
    assert after.inherited == last.header_lines
    assert _print(after)[0] == "Particulars India Abroad", _print(after)


def test_a_box_continues_the_last_table_of_the_box_above(tmp_path: Path) -> None:
    args = _two(tmp_path)
    more = ((55.0, 700.0, "Costs"), (200.0, 700.0, "10"), (260.0, 700.0, "20"))
    words = read_words(printed_pdf(tmp_path / "next.pdf", list(more)), [1])[1]
    [upper, lower], [again] = read_chain([args, args._replace(page=2, words=words)])
    assert again is lower and [p.page for p in lower.parts] == [2]
    assert not upper.parts


def test_a_box_continuing_the_table_above_may_hold_another_below(tmp_path: Path) -> None:
    rest = _two(tmp_path, drop=(710.0,))._replace(page=2)
    first = rest._replace(page=1, words=[w for w in rest.words if w[1][3] < 116.0])
    [upper], [again, lower] = read_chain([first, rest])
    assert again is upper and [p.page for p in upper.parts] == [2]
    assert upper.parts[0].box[3] < lower.box[1]
    assert lower.title == "(b) By place"


@pytest.mark.parametrize(
    ("lines", "found"),
    [
        pytest.param(
            ["Cash 1,000", "(b) By place", "(₹ in crore)", "x", "y"], [(1, 3)], id="title"
        ),
        pytest.param(["Cash 1,000", "(₹ in crore)", "x", "y"], [(1, 2)], id="a unit alone"),
        pytest.param(["Cash 1,000", "* Audited.", "(₹ in crore)", "x", "y"], [(2, 3)], id="a note"),
        pytest.param(["(₹ in crore)", "x", "y"], [], id="a unit opening the body"),
        pytest.param(["Cash 1,000", "Bank 2,000", "(₹ in crore)"], [], id="a unit closing it"),
    ],
)
def test_where_a_body_may_leave(lines: list[str], found: list[tuple[int, int]]) -> None:
    def placed(text: str, top: float) -> list[Piece]:
        if not text.startswith(("Cash", "Bank")):
            return [piece(text, 50, 90, top)]
        label, figure = text.split()
        return [piece(label, 50, 90, top), piece(figure, 200, 230, top)]

    printed = [placed(text, 12.0 * k) for k, text in enumerate(lines)]
    assert list(leaves(printed, 0, 150.0)) == found


def test_unit_of_reads_the_first_unit_stated() -> None:
    lines = [
        [piece("Note", 10, 30)],
        [piece("(₹ in Crores)", 10, 60)],
        [piece("₹ in Million", 0, 9)],
    ]
    assert unit_of(lines) == "(₹ in Crores)" and unit_of(lines[:1]) == ""


def test_a_table_reading_under_the_header_above_takes_its_unit_when_none_prints_between(
    tmp_path: Path,
) -> None:
    path = printed_pdf(tmp_path / "u.pdf", [*UPPER, *_lower(200.0)])
    words = read_words(path, [1])[1]
    upper = read_table(1, UPPER_BOX, [], words)
    carried = next_context(upper, None, 1, UPPER_BOX)
    context = replace(carried, unit="(Rs. in crore)")
    lower = read_table(1, LOWER_BOX, [], words, context=context)
    assert lower is not None and lower.inherited == 1 and lower.unit == "(Rs. in crore)", lower


HEAD_AGAIN = [(55.0, 630.0, "Particulars"), (200.0, 630.0, "2025"), (260.0, 630.0, "2024")]
JOIN_BOX: Box = (45.0, 150.0, 300.0, 186.0)  # the lower table, a header line above its rows
TOP_BOX: Box = (45.0, 15.0, 300.0, 50.0)  # the same rows at the top of the next page
FURNITURE: Box = (0.0, 0.0, 612.0, 20.0)


TOP_HEAD = [(x, 770.0, t) for x, _, t in HEAD_AGAIN]


def _shifted(lines: list[tuple[float, float, str]], d: float) -> list[tuple[float, float, str]]:
    return [(x + d, y, t) for x, y, t in lines]


def _moved(box: Box, d: float) -> Box:
    return (box[0] + d, box[1], box[2] + d, box[3])


def _top(x: float = 200.0) -> list[tuple[float, float, str]]:
    return [(t, y + 140.0, s) for t, y, s in _lower(x)]


@pytest.mark.parametrize(
    ("lower", "below", "above", "page", "furniture", "joined"),
    [
        pytest.param(_lower(200.0), [], [], 1, (), False, id="below it on its page"),
        pytest.param(
            [*HEAD_AGAIN, *_lower(200.0)],
            [],
            [],
            1,
            (),
            False,
            id="below it on its page, its header again",
        ),
        pytest.param([*TOP_HEAD, *_top()], [], [], 2, (), True, id="its header again"),
        pytest.param(
            _top(), [], [(55.0, 785.0, "Note 14: Bank balances")], 2, (), False, id="under a title"
        ),
        pytest.param(
            [(200.0, 770.0, "2023"), (260.0, 770.0, "2022"), *_top()],
            [],
            [],
            2,
            (),
            False,
            id="a header of its own",
        ),
        pytest.param(
            [*_top(150.0), (260.0, 760.0, "700"), (260.0, 750.0, "600")],
            [],
            [],
            2,
            (),
            False,
            id="its header not again, a column more",
        ),
        pytest.param(
            [*TOP_HEAD, *_top(180.0)],
            [],
            [],
            2,
            (),
            True,
            id="its header again, its columns elsewhere",
        ),
        pytest.param(
            [*TOP_HEAD, *[(x, y, "held" if x > 100 else t) for x, y, t in _top()]],
            [],
            [],
            2,
            (),
            False,
            id="its header again over words where figures were",
        ),
        pytest.param(_top(), [], [], 2, (), True, id="atop the next page"),
        pytest.param(
            _top(),
            [],
            [(400.0, 785.0, "Annual Report 2025")],
            2,
            (FURNITURE,),
            True,
            id="atop the next page, under its running head",
        ),
        pytest.param(
            _top(),
            [],
            [(400.0, 785.0, "Annual Report 2025")],
            2,
            (),
            False,
            id="atop the next page, under text that is not furniture",
        ),
        pytest.param(
            _top(),
            [(55.0, 600.0, "* audited")],
            [],
            2,
            (),
            False,
            id="atop the next page, the table above with a note under it",
        ),
        pytest.param(_top(), [], [], 3, (), False, id="two pages on"),
        pytest.param(
            _top(),
            [(55.0, 785.0, "108"), (400.0, 20.0, "Consolidated Schedules")],
            [(55.0, 785.0, "109"), (400.0, 785.0, "Consolidated Schedules")],
            2,
            (),
            True,
            id="atop the next page, under a line whose phrases the page before prints apart",
        ),
        pytest.param(
            [*TOP_HEAD, *_top()], [], [], 3, (), False, id="two pages on, its header again"
        ),
        pytest.param(
            _shifted([*TOP_HEAD, *_top()], 8.0),
            [],
            [],
            2,
            (),
            True,
            id="atop the next page, its header again, shifted with its box",
        ),
        pytest.param(
            _top(),
            [],
            [(250.0, 785.0, "(Rs. in crore)")],
            2,
            (),
            True,
            id="its unit printed again over it",
        ),
        pytest.param(
            _top(),
            [],
            [(55.0, 785.0, "Note 23: Borrowings (Contd.)")],
            2,
            (),
            True,
            id="its title marked continued over it",
        ),
        pytest.param(
            _top(),
            [(400.0, 785.0, "Annual Report 108")],
            [(400.0, 785.0, "Annual Report 109")],
            2,
            (),
            True,
            id="atop the next page, under a running head the page before prints too",
        ),
        pytest.param(
            _top(),
            [(400.0, 20.0, "Kotak Mahindra Bank 108")],
            [(400.0, 20.0, "Kotak Mahindra Bank 109")],
            2,
            (),
            True,
            id="atop the next page, the table above over a footer both pages print",
        ),
        pytest.param(
            _shifted(_top(), 8.0),
            [],
            [],
            2,
            (),
            True,
            id="atop the next page, its columns shifted with its box",
        ),
        pytest.param(
            [(t + 8.0 if t > 100 else t, y, w) for t, y, w in _top()],
            [],
            [],
            2,
            (),
            True,
            id="atop the next page, its columns shifted in a box that is not",
        ),
    ],
)
def test_a_box_continues_the_table_above(
    tmp_path: Path,
    lower: list[tuple[float, float, str]],
    below: list[tuple[float, float, str]],
    above: list[tuple[float, float, str]],
    page: int,
    furniture: tuple[Box, ...],
    joined: bool,
) -> None:
    same = page == 1
    first = printed_pdf(tmp_path / "a.pdf", [*UPPER, *below, *(lower if same else [])])
    words = read_words(first, [1])[1]
    if same:
        args = TableArgs(1, JOIN_BOX, [], words)
    else:
        second = printed_pdf(tmp_path / "b.pdf", [*above, *lower])
        box = TOP_BOX if min(x for x, _, _ in lower) < 60 else _moved(TOP_BOX, 8.0)
        args = TableArgs(page, box, [], read_words(second, [1])[1], furniture=furniture)
    upper, after = one_each([TableArgs(1, UPPER_BOX, [], words), args])
    assert upper is not None and after is not None
    assert (after is upper) is joined, (after.lines, upper.parts)
    assert len(upper.parts) == joined


def test_a_joined_table_renders_as_one_grid_its_header_once(tmp_path: Path) -> None:
    words = read_words(printed_pdf(tmp_path / "a.pdf", UPPER), [1])[1]
    top = read_words(printed_pdf(tmp_path / "b.pdf", [*TOP_HEAD, *_top()]), [1])[1]
    table, again = one_each([TableArgs(1, UPPER_BOX, [], words), TableArgs(2, TOP_BOX, [], top)])
    assert table is not None and again is table
    grid = render.grid(table)
    rows = [
        [c.text for c in grid.cells if c.row == r]
        for r in range(1 + max(c.row for c in grid.cells))
    ]
    assert rows == [
        ["Particulars", "2025", "2024"],
        ["Revenue", "1,000", "9,000"],
        ["Other", "5,000", "4,000"],
        ["Cash", "3,000", "2,000"],
        ["Bank", "1,000", "1,000"],
    ], rows


def test_a_table_continues_over_three_pages(tmp_path: Path) -> None:
    words = read_words(printed_pdf(tmp_path / "a.pdf", UPPER), [1])[1]
    top = read_words(printed_pdf(tmp_path / "b.pdf", _top()), [1])[1]
    chain = one_each(
        [
            TableArgs(1, UPPER_BOX, [], words),
            TableArgs(2, TOP_BOX, [], top),
            TableArgs(3, TOP_BOX, [], top),
        ]
    )
    upper = chain[0]
    assert upper is not None and all(t is upper for t in chain), chain
    assert len(upper.parts) == 2


WORDS_UPPER = [
    (55.0, 700.0, "Project"),
    (200.0, 700.0, "Location"),
    (55.0, 690.0, "Schools"),
    (200.0, 690.0, "Chennai"),
    (55.0, 680.0, "Clinics"),
    (200.0, 680.0, "Pune"),
]
WORDS_LOWER = [(55.0, 760.0, "Libraries"), (200.0, 760.0, "Delhi")]
WORDS_LOWER += [(55.0, 750.0, "Kitchens"), (200.0, 750.0, "Noida")]


@pytest.mark.parametrize(
    ("lower", "box", "joined"),
    [
        pytest.param(WORDS_LOWER, TOP_BOX, True, id="as many columns of words"),
        pytest.param(WORDS_LOWER, (45.0, 15.0, 290.0, 50.0), True, id="narrower, as many columns"),
        pytest.param(
            [*WORDS_LOWER, (260.0, 760.0, "2019"), (260.0, 750.0, "2021")],
            TOP_BOX,
            False,
            id="a column more",
        ),
    ],
)
def test_a_table_of_text_continues_the_one_above(
    tmp_path: Path, lower: list[tuple[float, float, str]], box: Box, joined: bool
) -> None:
    words = read_words(printed_pdf(tmp_path / "t.pdf", WORDS_UPPER), [1])[1]
    top = read_words(printed_pdf(tmp_path / "u.pdf", lower), [1])[1]
    upper, after = one_each([TableArgs(1, UPPER_BOX, [], words), TableArgs(2, box, [], top)])
    assert upper is not None and after is not None and after.kind == "text"
    assert (after is upper) is joined, (after.box, len(after.columns), len(upper.columns))


def test_a_header_a_part_prints_again_as_its_first_rows_is_dropped(tmp_path: Path) -> None:
    again = [(55.0, 630.0, "Particulars"), (200.0, 630.0, "2025"), (260.0, 630.0, "2024")]
    rows = [(55.0, 620.0, "Note"), (200.0, 620.0, "see"), (260.0, 620.0, "below")]
    rows += [(55.0, 610.0, "Basis"), (200.0, 610.0, "as"), (260.0, 610.0, "stated")]
    words = read_words(printed_pdf(tmp_path / "h.pdf", [*UPPER, *again, *rows]), [1])[1]
    table = read_table(1, UPPER_BOX, [], words)
    part = read_table(1, (45.0, 150.0, 300.0, 186.0), [], words)
    assert table is not None and part is not None and part.kind == "text"
    table.parts.append(part)
    labels = [r[0] for r in render.grid_rows(table)[1]]
    assert labels == ["Revenue", "Other", "Note", "Basis"], labels


def test_a_table_after_text_atop_the_next_page_reads_under_the_header_above_apart(
    tmp_path: Path,
) -> None:
    words = read_words(printed_pdf(tmp_path / "a.pdf", UPPER), [1])[1]
    said = [(55.0, 775.0, "The investments are held at cost.")]
    top = read_words(printed_pdf(tmp_path / "b.pdf", [*said, *_top()]), [1])[1]
    upper, lower = one_each([TableArgs(1, UPPER_BOX, [], words), TableArgs(2, TOP_BOX, [], top)])
    assert upper is not None and lower is not None and lower is not upper
    assert lower.inherited == 1 and _header(lower) == ["Particulars", "2025", "2024"]


@pytest.mark.parametrize(
    ("running", "joined"),
    [
        pytest.param(frozenset({"Statutory Reports"}), True, id="a head the document repeats"),
        pytest.param(frozenset(), False, id="a head only this page prints"),
    ],
)
def test_a_running_head_atop_the_next_page(
    tmp_path: Path, running: frozenset[str], joined: bool
) -> None:
    words = read_words(printed_pdf(tmp_path / "a.pdf", UPPER), [1])[1]
    head = [(400.0, 785.0, "Statutory Reports")]
    top = read_words(printed_pdf(tmp_path / "b.pdf", [*head, *_top()]), [1])[1]
    upper, lower = one_each(
        [TableArgs(1, UPPER_BOX, [], words), TableArgs(2, TOP_BOX, [], top, running=running)]
    )
    assert upper is not None and (lower is upper) is joined


TWO_LINE_HEAD = [(55.0, 710.0, "Statement"), (200.0, 710.0, "As at"), (260.0, 710.0, "As at")]
TALL_BOX: Box = (45.0, 72.0, 300.0, 116.0)  # the upper table, its header on two lines


@pytest.mark.parametrize(
    ("again", "joined"),
    [
        pytest.param(TOP_HEAD, True, id="its last header line"),
        pytest.param([(x, 770.0, t) for x, _, t in TWO_LINE_HEAD], False, id="its first alone"),
        pytest.param(
            [(x, 780.0, t) for x, _, t in TWO_LINE_HEAD] + TOP_HEAD, True, id="both its lines"
        ),
        pytest.param(
            [(55.0, 770.0, "Particulars"), (200.0, 770.0, "2024"), (260.0, 770.0, "2023")],
            False,
            id="a header of other years",
        ),
    ],
)
def test_a_box_printing_again_a_header_of_two_lines(
    tmp_path: Path, again: list[tuple[float, float, str]], joined: bool
) -> None:
    words = read_words(printed_pdf(tmp_path / "t.pdf", [*TWO_LINE_HEAD, *UPPER]), [1])[1]
    top = read_words(printed_pdf(tmp_path / "u.pdf", [*again, *_top()]), [1])[1]
    box = (45.0, 1.0, 300.0, 50.0)
    upper, after = one_each([TableArgs(1, TALL_BOX, [], words), TableArgs(2, box, [], top)])
    assert upper is not None and after is not None
    assert upper.header_lines == 2, upper.lines
    assert (after is upper) is joined, after.lines


@pytest.mark.parametrize(
    ("lines", "said"),
    [
        pytest.param([["Particulars", "2025"]], {"particulars": 1, "2025": 1}, id="its words"),
        pytest.param(
            [["Share capital<sup>(1)</sup>"]], {"share": 1, "capital": 1}, id="marks aside"
        ),
        pytest.param([["Revenue (Contd.)"]], {"revenue": 1}, id="a continued mark aside"),
        pytest.param([["(₹ in crore)"], ["As at"]], {"as": 1, "at": 1}, id="a unit line aside"),
        pytest.param([["2025", "Particulars"]], {"particulars": 1, "2025": 1}, id="in any order"),
    ],
)
def test_a_header_says_its_words(lines: list[list[str]], said: dict[str, int]) -> None:
    pieces = [[piece(t, 10.0 * k, 10.0 * k + 8) for k, t in enumerate(line)] for line in lines]
    assert dict(_said(pieces)) == said


@pytest.mark.parametrize(
    ("upper", "lower", "same"),
    [
        (["words", "figures"], ["words", "figures"], True),
        pytest.param(["words", "figures"], ["words", "words"], False, id="figures turned words"),
        pytest.param(["words", "figures"], ["words", ""], True, id="a column one leaves empty"),
        pytest.param(["words", "figures"], ["words"], False, id="a column fewer"),
    ],
)
def test_same_columns(upper: list[Holds], lower: list[Holds], same: bool) -> None:
    assert same_columns(upper, lower) is same


@pytest.mark.parametrize(
    ("values", "holds"),
    [
        pytest.param([True, True, False], "figures", id="most of its cells figures"),
        pytest.param([True, False], "words", id="half of them"),
        pytest.param([], "", id="none filled"),
    ],
)
def test_what_a_column_holds(values: list[bool], holds: Holds) -> None:
    assert _holds(values) == holds


def test_a_table_says_what_each_column_holds_the_last_one_empty() -> None:
    rows = [
        Row(name, {0: name, 1: "1,000", 2: " "}, {1: (1000.0, 0)}, 0.0, False, [])
        for name in ("Cash", "Bank")
    ]
    columns = [(0.0, 100.0), (100.0, 200.0), (200.0, 300.0)]
    root = Row("", {}, {}, 0.0, False, [])
    table = Table(1, UPPER_BOX, [], 0, 100.0, rows, root, columns=columns)
    assert kinds_of(table) == ("words", "figures", "")


def test_a_unit_line_is_no_header_to_carry(tmp_path: Path) -> None:
    rows = [(200.0, 700.0, "(Rs. in crore)"), *[r for r in UPPER if r[1] < 700]]
    words = read_words(printed_pdf(tmp_path / "n.pdf", rows), [1])[1]
    [upper] = one_each([TableArgs(1, UPPER_BOX, [], words)])
    assert upper is not None
    assert upper.header_lines == 1, upper.lines
    assert next_context(upper, None, 1, UPPER_BOX).header == ()


def _table(columns: int, kind: Kind = "figures", header: int = 0, inherited: int = 0) -> Table:
    """A table of one row, a label then figures, under `header` lines."""
    spans = [(100.0 * j, 100.0 * (j + 1)) for j in range(columns)]
    cells = {j: "1,000" if j else "Cash" for j in range(columns)}
    row = Row("Cash", cells, {j: (1000.0, 0) for j in cells if j}, 0.0, False, [])
    lines = [[piece("Particulars", 0, 50)]] * header
    root = Row("", {}, {}, 0.0, False, [])
    return Table(
        1, UPPER_BOX, lines, header, 100.0, [row], root, kind, columns=spans, inherited=inherited
    )


@pytest.mark.parametrize(
    ("above", "found", "clear", "joined"),
    [
        pytest.param(
            _table(3, header=1),
            _table(2, header=1, inherited=1),
            True,
            True,
            id="read under its header, its serial numbers in no column of their own",
        ),
        pytest.param(
            _table(3, header=1),
            _table(3, header=1, inherited=1),
            False,
            False,
            id="read under its header, something between",
        ),
        pytest.param(_table(3), _table(3), True, False, id="figures, neither with a header"),
        pytest.param(
            _table(3, "text"), _table(3, "text"), True, True, id="text, neither with a header"
        ),
    ],
)
def test_joins(above: Table, found: Table, clear: bool, joined: bool) -> None:
    assert joins(above, found, clear) is joined


def test_a_carried_header_counts_as_a_text_tables_header(tmp_path: Path) -> None:
    names = ["Schools", "Clinics", "Libraries", "Kitchens", "Wells", "Roads"]
    places = ["1,250", "Pune", "Delhi", "Noida", "Surat", "Kochi"]
    rows = [(55.0, 690.0 - 10 * k, n) for k, n in enumerate(names)]
    rows += [(200.0, 690.0 - 10 * k, p) for k, p in enumerate(places)]
    head = [(55.0, 700.0, "Project"), (200.0, 700.0, "Location")]
    words = read_words(printed_pdf(tmp_path / "a.pdf", [*head, *rows]), [1])[1]
    below = [(x, y + 70.0, t) for x, y, t in rows]
    top = read_words(printed_pdf(tmp_path / "b.pdf", below), [1])[1]
    context = replace(
        next_context(read_table(1, (45.0, 84.0, 300.0, 156.0), [], words), None, 1, UPPER_BOX),
        header=((piece("Project", 55, 90), piece("Location", 200, 240)),),
        kinds=("words", "words"),
        columns=((45.0, 195.0), (195.0, 300.0)),
        sides=(45.0, 300.0),
    )
    lower = read_table(2, (45.0, 12.0, 300.0, 86.0), [], top, context=context)
    assert lower is not None and lower.kind == "text"
    assert (lower.inherited, lower.header_lines) == (1, 1), lower.lines


HEAD: Box = (50.0, 70.0, 400.0, 90.0)
MIDDLE: Box = (50.0, 300.0, 400.0, 310.0)
FOOT: Box = (50.0, 800.0, 400.0, 810.0)


@pytest.mark.parametrize(
    ("body", "pages"),
    [
        pytest.param({1: "Notes", 2: "Other", 3: "Notes"}, {1, 3}, id="every other page"),
        pytest.param({1: "Notes", 2: "Other", 5: "Notes"}, set(), id="four pages apart"),
        pytest.param({1: "Notes", 2: "Other", 3: "Cash"}, set(), id="other words each side"),
    ],
)
def test_the_heads_a_side_of_a_spread_repeats(body: dict[int, str], pages: set[int]) -> None:
    lines = [(f"line {k}", (50.0, 100.0 + 10 * k, 400.0, 108.0 + 10 * k)) for k in range(6)]
    found = _side_heads(
        {
            page: [(text, HEAD), *[(f"{t} of {page}", b) for t, b in lines]]
            for page, text in body.items()
        }
    )
    assert found == {page: [HEAD] for page in pages}


@pytest.mark.parametrize(
    ("box", "found"),
    [
        pytest.param(FOOT, True, id="at the foot"),
        pytest.param(MIDDLE, False, id="amid the page"),
    ],
)
def test_only_text_at_a_pages_edges_is_a_head_it_repeats(box: Box, found: bool) -> None:
    others = [(50.0, y, 400.0, y + 8) for y in (100.0, 120.0, 140.0, 500.0, 520.0, 540.0)]
    body = {
        page: [("Repeated", box), *[(f"{page} at {b[1]}", b) for b in others]] for page in (1, 3)
    }
    assert bool(_side_heads(body)) is found


def test_the_same_words_at_another_height_are_no_head() -> None:
    assert _side_heads({1: [("Place: Mumbai", HEAD)], 3: [("Place: Mumbai", MIDDLE)]}) == {}


def _under(*said: tuple[str, float]) -> list[list[Piece]]:
    return [[Piece(text, (50.0, top, 300.0, top + 10))] for text, top in said]


@pytest.mark.parametrize(
    ("cell", "below", "left"),
    [
        pytest.param(
            "Loans<sup>$</sup>", _under(("<sup>$</sup>Net of dues.", 200)), 0, id="raised"
        ),
        pytest.param("Loans<sup>1</sup>", _under(("1 Net of dues.", 200)), 0, id="a number raised"),
        pytest.param("Loans *", _under(("* Net of dues.", 200)), 0, id="a symbol closing a label"),
        pytest.param("*", _under(("* Net of dues.", 200)), 0, id="a symbol printed apart"),
        pytest.param("Loans", _under(("* Net of dues.", 200)), 1, id="a mark the table lacks"),
        pytest.param("Loans<sup>$</sup>", _under(("Net of dues.", 200)), 1, id="no mark"),
        pytest.param(
            "Loans *", _under(("* Net of dues,", 200), ("as audited.", 212)), 0, id="on two lines"
        ),
        pytest.param(
            "Loans *",
            _under(("* Net of dues.", 200), ("The Company", 240)),
            1,
            id="then text apart",
        ),
        pytest.param("Loans *", _under(("The Company", 200), ("* Net.", 240)), 1, id="text first"),
    ],
)
def test_a_tables_notes_are_no_text_after_it(
    cell: str, below: list[list[Piece]], left: int
) -> None:
    table = replace(_table(3), lines=[[piece(cell, 0, 50)]])
    assert len(unnoted(below, table)) == left


def test_a_note_to_a_joined_piece_is_the_tables_too() -> None:
    table = _table(3)
    table.parts.append(replace(_table(3), lines=[[piece("Loans *", 0, 50)]]))
    assert unnoted(_under(("* Net of dues.", 200)), table) == []


def test_a_table_joins_the_next_page_over_its_own_note(tmp_path: Path) -> None:
    marked = [(x, y, "Other *" if t == "Other" else t) for x, y, t in UPPER]
    note = [(55.0, 600.0, "* audited")]
    words = read_words(printed_pdf(tmp_path / "a.pdf", [*marked, *note]), [1])[1]
    top = read_words(printed_pdf(tmp_path / "b.pdf", _top()), [1])[1]
    upper, lower = one_each([TableArgs(1, UPPER_BOX, [], words), TableArgs(2, TOP_BOX, [], top)])
    assert upper is not None and lower is upper
