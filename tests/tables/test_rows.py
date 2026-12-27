"""`tables.rows`: which printed line starts a row (a line drawn above it, a second figure in a
column, Docling's rows last), and the row its lines make."""

from __future__ import annotations

from pathlib import Path

import pytest

from cltrplusf.pages import read_words
from cltrplusf.tables import Cell, read_table
from cltrplusf.tables.model import Piece, Rule
from cltrplusf.tables.rows import read_line, row_starts, rows_of, ruled_gaps
from cltrplusf.testing import piece, printed_pdf

EDGE = 60.0  # where the label column ends in these tables

Printed = tuple[str, str]  # a line's label and what its value column prints, pieces parted by "|"


def _body(printed: list[Printed], step: float = 12.0) -> tuple[list[list[Piece]], list[list[int]]]:
    """Lines `step` points apart, each 10 high: labels in column 0, values in column 1."""
    body: list[list[Piece]] = []
    columns: list[list[int]] = []
    for i, texts in enumerate(printed):
        line: list[Piece] = []
        cols: list[int] = []
        for col, (left, text) in enumerate(zip((0.0, 150.0), texts, strict=True)):
            for j, word in enumerate(text.split("|") if text else []):
                x = left + 14 * j
                line.append(Piece(word, (x, step * i, x + 12, step * i + 10)))
                cols.append(col)
        body.append(line)
        columns.append(cols)
    return body, columns


_WRAPPED = [("Tata", "10"), ("Limited", "")]


@pytest.mark.parametrize(
    ("printed", "drawn", "docling", "starts"),
    [
        pytest.param(_WRAPPED, {0}, [1, 1], [0, 1], id="a drawn line parts one Docling row"),
        pytest.param(
            [("Cash", "10"), ("Bank", "20")],
            set[int](),
            [1, 1],
            [0, 1],
            id="a second figure in a column parts one Docling row",
        ),
        pytest.param(
            [("Cash", "10"), ("in", ""), ("Bank", "20")],
            set[int](),
            [1, 1, 1],
            [0, 2],
            id="a second figure, a line printing none between",
        ),
        pytest.param(
            [("Net profit", "₹|52,413|crore"), ("Two per cent", "₹|1,048|crore")],
            set[int](),
            [1, 1],
            [0, 1],
            id="a figure printed with its scale is a figure",
        ),
        pytest.param(
            [("Spent", "1,309"), ("Overheads", "NIL"), ("Surplus", "Nil"), ("Set off", "nil")],
            set[int](),
            [1, 1, 1, 1],
            [0, 1, 2, 3],
            id="nil in any case is a figure",
        ),
        pytest.param(
            [("Spent", "1,309"), ("Rate", "NA"), ("Life", "N.A."), ("Yield", "n/a")],
            set[int](),
            [1, 1, 1, 1],
            [0, 1, 2, 3],
            id="so is not applicable, however it is spelt",
        ),
        pytest.param(
            [("Policy", "applies|to|10"), ("", "staff|and|20")],
            set[int](),
            [1, 1],
            [0],
            id="a figure among words is not an entry",
        ),
        pytest.param(
            [("Tata", ""), ("Limited", "10"), ("Pune", "")],
            set[int](),
            [1, 1, 1],
            [0],
            id="a label around its figure is one row",
        ),
        pytest.param(
            [("Cash", "10"), ("Tata", "20"), ("Limited", ""), ("Bonds", "30")],
            {0, 2},
            [0, 1, 2, 3],
            [0, 1, 3],
            id="no line between two lines, in a table drawing one under each row",
        ),
        pytest.param(
            [("Tata", "August|9,"), ("America", "2004"), ("TCS", "October|10,"), ("LLC", "2025")],
            {1},
            [0, 1, 2, 3],
            [0, 2],
            id="a date wrapped over two lines in a table drawing one under each row",
        ),
        pytest.param(
            [("Assets", ""), ("Cash", "10"), ("Bank", "20"), ("Total", "30"), ("Notes", "")],
            {2},
            [0, 1, 2, 3, 4],
            [0, 1, 2, 3, 4],
            id="lines drawn around sections only, so Docling's rows",
        ),
        pytest.param(
            [("A", "1"), ("B", "2"), ("C", "3"), ("D", "4"), ("E", "5"), ("F", "6"), ("G", "")],
            {0, 1, 2, 3},
            [0, 1, 2, 3, 4, 5, 6],
            [0, 1, 2, 3, 4, 5],
            id="four parts of five holding one row: a line under each row",
        ),
        pytest.param(
            [("A", "1"), ("B", "2"), ("C", "3"), ("E", "5"), ("F", "6"), ("G", "")],
            {0, 1, 2},
            [0, 1, 2, 3, 4, 5],
            [0, 1, 2, 3, 4, 5],
            id="three of four: not",
        ),
        pytest.param(_WRAPPED, set[int](), [1, 1], [0], id="nothing else says: one Docling row"),
        pytest.param(_WRAPPED, set[int](), [1, 2], [0, 1], id="nothing else says: two"),
        pytest.param(
            _WRAPPED, set[int](), [-1, -1], [0, 1], id="lines in no Docling row, a row each"
        ),
    ],
)
def test_row_starts(
    printed: list[Printed], drawn: set[int], docling: list[int], starts: list[int]
) -> None:
    body, columns = _body(printed)
    ruled = [i in drawn for i in range(len(body) - 1)]
    found = row_starts(body, columns, EDGE, ruled, docling)
    assert [i for i, new in enumerate(found) if new] == starts, found


@pytest.mark.parametrize(
    ("step", "starts"),
    [
        pytest.param(9.0, [True, False], id="no space between them"),
        pytest.param(10.0, [True, True], id="one ending where the next starts"),
    ],
)
def test_two_lines_leaving_no_space_are_one_row(step: float, starts: list[bool]) -> None:
    body, columns = _body([("Cash", "10"), ("Bank", "20")], step)
    assert row_starts(body, columns, EDGE, docling=[1, 2]) == starts


Placed = tuple[int, str, float]  # a piece's column, its text and its top


@pytest.mark.parametrize(
    ("printed", "docling", "starts"),
    [
        pytest.param(
            [[(0, "₹2", 0), (1, "10", 0)], [(0, "Granted", 6)], [(0, "US$", 12), (1, "20", 12)]],
            [1, 1, 1],
            [0, 2],
            id="a label centred between two rows of figures",
        ),
        pytest.param(
            [[(0, "Share", 0)], [(1, "3.49", 6)], [(0, "ventures", 12)]],
            [1, 1, 1],
            [0],
            id="a label around its centred figure, one Docling row",
        ),
        pytest.param(
            [[(0, "Share", 0)], [(1, "3.49", 6)], [(0, "Tax", 12)]],
            [1, 1, 2],
            [0, 2],
            id="a gutter no figure confirms: Docling's rows",
        ),
        pytest.param(
            [[(0, "Share", 0)], [(1, "3.49", 6)]],
            [1, 2],
            [0],
            id="overlapping lines sharing no column",
        ),
        pytest.param(
            [[(0, "Share", 0)], [(1, "3.49", 8)]],
            [1, 2],
            [0, 1],
            id="lines sharing no column, one ending where the next starts",
        ),
        pytest.param(
            [[(0, "Cash", 0), (1, "10", 0)], [(0, "Bank", 12)], [(1, "20", 18)]],
            [1, 2, 3],
            [0, 1],
            id="a column the row above printed in, not this one",
        ),
    ],
)
def test_a_gutter_in_one_column_lets_a_row_start(
    printed: list[list[Placed]], docling: list[int], starts: list[int]
) -> None:
    body = [[piece(t, 150 * c, 150 * c + 30, top=y) for c, t, y in line] for line in printed]
    columns = [[c for c, _, _ in line] for line in printed]
    found = row_starts(body, columns, EDGE, docling=docling)
    assert [i for i, new in enumerate(found) if new] == starts, found


def test_a_line_drawn_parts_lines_leaving_no_space() -> None:
    body, columns = _body([("Cash", "10"), ("Bank", "20")], 9.0)
    assert row_starts(body, columns, EDGE, [True], [1, 1]) == [True, True]


@pytest.mark.parametrize(
    ("rule", "drawn"),
    [
        pytest.param(Rule(True, 9, 0, 200), True, id="between the lines"),
        pytest.param(Rule(True, 9, 40, 200), True, id="under some of the cells"),
        pytest.param(Rule(True, 4, 0, 200), False, id="through a line's text"),
        pytest.param(Rule(True, 19, 0, 200), False, id="below the last line"),
        pytest.param(Rule(False, 9, 0, 200), False, id="a vertical rule"),
        pytest.param(Rule(True, 9, -50, -5), False, id="ending before the text"),
    ],
)
def test_ruled_gaps(rule: Rule, drawn: bool) -> None:
    lines = [[piece("Revenue", 0, 30, top=0)], [piece("Others", 0, 30, top=10)]]
    assert ruled_gaps(lines, [rule]) == [drawn]


def test_rows_of_joins_a_rows_lines_and_keeps_every_cell() -> None:
    body = [
        [
            piece("Other", 0, 20),
            piece("Financial", 22, 50),
            piece("Assets", 52, 59),
            piece("741", 150, 165),
            piece("1,149", 200, 220),
        ],
        [piece("cost", 0, 20, top=12)],
        [
            piece("Others", 0, 30, top=24),
            piece("420", 150, 165, top=24),
            piece("399", 205, 220, top=24),
        ],
    ]
    rows = rows_of(body, [[0, 0, 0, 1, 2], [0], [0, 1, 2]], EDGE, first=3, docling=[1, 1, 2])
    assert [(r.label, r.lines) for r in rows] == [
        ("Other Financial Assets cost", [3, 4]),
        ("Others", [5]),
    ]
    assert rows[0].cells == {0: "Other Financial Assets cost", 1: "741", 2: "1,149"}
    assert rows[0].values == {1: (741.0, 0), 2: (1149.0, 0)}


def test_a_row_printing_its_label_below_its_figure_is_placed_by_the_label() -> None:
    body = [[piece("690", 150, 165)], [piece("Undertaking", 8, 50, top=12, bold=True)]]
    [row] = rows_of(body, [[1], [0]], EDGE, docling=[1, 1])
    assert (row.label, row.x, row.bold, row.values) == ("Undertaking", 8, True, {1: (690.0, 0)})


def test_read_line_splits_label_from_values() -> None:
    line = read_line(
        [
            piece("(a)", 0, 10),
            piece("Loans", 20, 40),
            piece("1,234", 150, 170),
            piece("–", 200, 204),
        ],
        EDGE,
    )
    assert (line.label, line.text_x, line.values) == ("(a) Loans", 20, True)


def test_a_table_read_from_a_page_splits_its_rows_at_drawn_rules(tmp_path: Path) -> None:
    from cltrplusf.pages import read_rules

    printed = [
        (55.0, 700.0, "Particulars"),
        (200.0, 700.0, "2025"),
        (55.0, 685.0, "Expected return"),
        (200.0, 685.0, "10"),
        (55.0, 675.0, "Assumed Gains"),
        (55.0, 665.0, "Interest Cost"),
        (200.0, 665.0, "20"),
        (55.0, 655.0, "Benefits Paid"),
        (200.0, 655.0, "30"),
        (55.0, 645.0, "Net"),
        (200.0, 645.0, "40"),
    ]
    drawn = [f"0.5 w 50 {y} m 250 {y} l S" for y in (671.5, 661.5, 651.5)]
    path = printed_pdf(tmp_path / "t.pdf", printed, drawn=drawn)
    words = read_words(path, [1])[1]
    box = (45.0, 84.0, 260.0, 152.0)
    ruled = read_table(1, box, [], words, rules=read_rules(path, [1])[1])
    assert ruled is not None
    assert [r.label for r in ruled.rows] == [
        "Expected return Assumed Gains",
        "Interest Cost",
        "Benefits Paid",
        "Net",
    ]


_PAGE = [
    (55.0, 700.0, "Particulars"),
    (200.0, 700.0, "2025"),
    (55.0, 685.0, "Expected return"),
    (200.0, 685.0, "1,010"),
    (55.0, 675.0, "on plan assets"),
    (55.0, 660.0, "Interest cost"),
    (200.0, 660.0, "2,020"),
]
_WORDS = [
    (x, y, {"2025": "Basis", "1,010": "Bonds", "2,020": "Loans"}.get(t, t)) for x, y, t in _PAGE
]


@pytest.mark.parametrize(
    ("printed", "kind", "docling", "drawn", "lines"),
    [
        pytest.param(_PAGE, "figures", [1, 1, 2], [], [[1, 2], [3]], id="figures, Docling's rows"),
        pytest.param(_WORDS, "text", [1, 1, 2], [], [[1, 2], [3]], id="text, Docling's rows"),
        pytest.param(
            _PAGE, "figures", [1, 1, 1], [667.5], [[1, 2], [3]], id="figures, a line drawn"
        ),
        pytest.param(_WORDS, "text", [1, 1, 1], [667.5], [[1, 2], [3]], id="text, a line drawn"),
    ],
)
def test_a_table_of_either_kind_reads_its_rows_by_the_same_evidence(
    printed: list[tuple[float, float, str]],
    kind: str,
    docling: list[int],
    drawn: list[float],
    lines: list[list[int]],
    tmp_path: Path,
) -> None:
    tops = {1: 104.0, 2: 114.0, 3: 129.0}  # of each body line, from the page's top
    head = Cell("Particulars", 0, 0, 1, 1, (55.0, 86.0, 90.0, 94.0), header=True)
    body: list[Cell] = []
    for r in sorted(set(docling)):
        own = [tops[n] for n, at in enumerate(docling, start=1) if at == r]
        body.append(Cell("x", r, 0, r + 1, 1, (55.0, min(own), 90.0, max(own) + 6.0)))
    path = printed_pdf(tmp_path / "t.pdf", printed)
    rules = [Rule(True, 792.0 - y, 50.0, 250.0) for y in drawn]
    words = read_words(path, [1])[1]
    table = read_table(1, (45.0, 84.0, 260.0, 140.0), [head, *body], words, rules=rules)
    assert table is not None and table.kind == kind, table
    assert [r.lines for r in table.rows] == lines, [r.cells for r in table.rows]


@pytest.mark.parametrize(
    ("printed", "rules", "section"),
    [
        pytest.param([[("Secured", 0, 30), ("loans", 32, 50)]], [], True, id="one phrase"),
        pytest.param(
            [[("Loans", 0, 40), ("repayable", 43, 80), ("on demand", 83, 120)]],
            [],
            True,
            id="one phrase running past the label column",
        ),
        pytest.param([[("1.", 0, 6), ("Assets", 40, 58)]], [], True, id="numbering printed apart"),
        pytest.param(
            [[("Balance sheet date", 0, 50), ("31 December, 2025", 150, 200)]],
            [],
            False,
            id="a date in a column of its own",
        ),
        pytest.param(
            [[("Currency", 0, 40), ("Euro", 150, 170), ("INR", 200, 215)]],
            [],
            False,
            id="words in columns of their own",
        ),
        pytest.param(
            [[("Currency", 0, 55), ("Euro", 62, 80)]],
            [Rule(False, 58.0, 0.0, 10.0)],
            False,
            id="a drawn line between close words",
        ),
        pytest.param(
            [[("Goodwill", 0, 55), ("–", 62, 66)]], [], False, id="a dash close to its label"
        ),
        pytest.param(
            [[("Currency", 0, 40)], [("of the unit", 0, 40), ("Euro", 150, 170)]],
            [],
            False,
            id="a second line printing in another column",
        ),
        pytest.param([[("Cash", 0, 20), ("741", 150, 165)]], [], False, id="a figure"),
    ],
)
def test_a_row_titles_a_section_when_each_line_is_one_phrase_holding_no_value(
    printed: list[list[tuple[str, float, float]]], rules: list[Rule], section: bool
) -> None:
    body = [[piece(t, a, b, top=12 * i) for t, a, b in line] for i, line in enumerate(printed)]
    columns = [[int(p.box[0] >= EDGE) + int(p.box[0] >= 190) for p in line] for line in body]
    [row] = rows_of(body, columns, EDGE, docling=[1] * len(body), rules=rules)
    assert row.section is section, row
