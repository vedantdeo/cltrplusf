"""`tables.nest`, `tables.read` and `tables.render`: rows nested into sections, totals checked by
their sums, a table read whole from a printed page and printed back as a grid, and its innermost
sections as keys."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from cltrplusf import preparse
from cltrplusf.pages import read_words
from cltrplusf.tables import Cell, Row, keys, read_table, read_tables, sections
from cltrplusf.tables import read as reading
from cltrplusf.tables.model import Kind, Piece, Rule, Table
from cltrplusf.tables.nest import addends, adds_up, closer, nest, rank
from cltrplusf.tables.read import _lead
from cltrplusf.tables.render import Rows, grid_rows
from cltrplusf.tables.states import Body, Evidence
from cltrplusf.testing import Grid, docling, printed_pdf


def _row(label: str, *values: float, x: float = 0.0, bold: bool = False, places: int = 0) -> Row:
    return Row(label, {}, {k + 1: (v, places) for k, v in enumerate(values)}, x, bold, [])


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        pytest.param(_row("Total", 10), True, id="Total"),
        pytest.param(_row("SUB-TOTAL", 10), True, id="a sub-total"),
        pytest.param(_row("(c) Total equity", 10), True, id="numbered"),
        pytest.param(_row("", 10), True, id="values under no label"),
        pytest.param(_row("Revenue", 10), False, id="an ordinary row"),
        pytest.param(_row("Total"), False, id="a label printing no value"),
    ],
)
def test_closer(row: Row, expected: bool) -> None:
    assert closer(row) is expected


def test_rank_puts_a_note_title_above_all_then_indent_bold_and_capitals() -> None:
    assert rank(_row("15. Borrowings", x=40)) < rank(_row("Secured", x=0, bold=True))
    assert rank(_row("Secured", bold=True)) < rank(_row("Secured"))
    assert rank(_row("Term loans")) < rank(_row("Term loans", x=20))
    assert rank(_row("DEBT MUTUAL FUNDS", bold=True)) < rank(_row("Quoted", bold=True))


@pytest.mark.parametrize(
    ("parts", "total", "expected"),
    [
        pytest.param(
            [_row("a", 10, 5), _row("b", 20, 6)], _row("Total", 30, 11), True, id="adding up"
        ),
        pytest.param(
            [_row("a", 10), _row("b", 20)], _row("Total", 33), False, id="off by more than rounding"
        ),
        pytest.param([_row("a", 10), _row("b", 20)], _row("Total", 31), True, id="off by rounding"),
        pytest.param(
            [_row("a", 10), _row("Less: allowance", 3)], _row("Total", 7), True, id="Less subtracts"
        ),
        pytest.param(
            [_row("a", 1.04, places=2), _row("b", 2.04, places=2)],
            _row("Total", 3.09, places=2),
            True,
            id="within rounding",
        ),
        pytest.param(
            [_row("Male", 600, 100), _row("Female", 400, 100)],
            _row("Total", 1000, 100),
            True,
            id="a share column skipped",
        ),
        pytest.param([_row("a", 10)], _row("Total", 10), None, id="one part tests nothing"),
        pytest.param([_row("a"), _row("b")], _row("Total", 10), None, id="no column in common"),
    ],
)
def test_adds_up(parts: list[Row], total: Row, expected: bool | None) -> None:
    assert adds_up(parts, total) is expected


def test_strict_refuses_a_zero_total() -> None:
    assert adds_up([_row("a", 0), _row("b", 0)], _row("", 0), strict=True) is None


def test_addends_fold_an_unlabelled_subtotal_into_the_rows_it_sums() -> None:
    section = _row("Investment income")
    a, b, sub, c = (
        _row("Interest", 3),
        _row("Dividend", 4),
        _row("From financial assets", 7),
        _row("Gain", 5),
    )
    section.children = [a, b, sub, c]
    assert addends(section) == [sub, c]


def _labels(node: Row, depth: int = 0) -> list[str]:
    out: list[str] = []
    for c in node.children:
        out.append("  " * depth + c.label)
        out.extend(_labels(c, depth + 1))
        if c.total is not None:
            out.append("  " * (depth + 1) + f"= {c.total.label}")
    return out


def test_nest_holds_rows_under_sections_and_closes_them_with_their_totals() -> None:
    rows = [
        _row("15. Borrowings"),
        _row("Secured", bold=True),
        _row("Term loans", 100),
        _row("Debentures", 50),
        _row("Total secured", 150),
        _row("Unsecured", bold=True),
        _row("Deposits", 30),
        _row("Total", 180),
    ]
    root = nest(rows)
    assert _labels(root) == [
        "15. Borrowings",
        "  Secured",
        "    Term loans",
        "    Debentures",
        "    = Total secured",
        "  Unsecured",
        "    Deposits",
        "  = Total",
    ], _labels(root)
    assert rows[1].checked == "sum" and rows[0].checked == "sum"


def test_a_label_right_under_a_label_is_its_child_whatever_its_rank() -> None:
    rows = [
        _row("Investments at FVTPL", bold=True),
        _row("Quoted", bold=True),
        _row("Mutual funds", 10),
    ]
    assert _labels(nest(rows)) == ["Investments at FVTPL", "  Quoted", "    Mutual funds"]


def test_a_value_row_with_rows_indented_under_it_opens_a_section() -> None:
    rows = [
        _row("Net working capital", 60),
        _row("i) Cash", 20, x=30),
        _row("ii) Investments", 40, x=30),
    ]
    assert _labels(nest(rows)) == ["Net working capital", "  i) Cash", "  ii) Investments"]


def test_a_total_closes_the_section_its_rows_add_up_to() -> None:
    rows = [
        _row("Trade payables", bold=True),
        _row("MSME", 10, x=20),
        _row("Others", 20, x=20),
        _row("SUB-TOTAL", 30, x=20),
        _row("Accrued", bold=True, x=20),
        _row("MSME", 1, x=40),
        _row("Others", 2, x=40),
        _row("TOTAL", 33, x=20),
    ]
    root = nest(rows)
    assert rows[0].total is rows[7] and rows[0].checked == "sum", _labels(root)


def test_a_total_that_adds_up_to_nothing_closes_the_innermost_by_layout() -> None:
    rows = [_row("Loans", bold=True), _row("a", 1), _row("b", 2), _row("Total", 99)]
    nest(rows)
    assert rows[0].total is rows[3] and rows[0].checked == "layout"


def _cell(text: str, row: int, col: int, box: tuple[float, float, float, float]) -> Cell:
    return Cell(text, row, col, row + 1, col + 1, box)


_PRINTED = [  # (left, baseline, text) on a 792-point page
    (55, 700, "Particulars"),
    (200, 700, "2025"),
    (260, 700, "2024"),
    (55, 680, "Secured:"),
    (55, 660, "Term loans"),
    (200, 660, "1,000"),
    (260, 660, "900"),
    (55, 640, "Debentures"),
    (200, 640, "500"),
    (260, 640, "400"),
    (55, 620, "Total"),
    (200, 620, "1,500"),
    (260, 620, "1,300"),
]
_CELLS = [
    _cell("Particulars", 0, 0, (55, 85, 90, 95)),
    _cell("Term loans", 2, 0, (55, 125, 90, 135)),
    _cell("1,000", 2, 1, (200, 125, 215, 135)),
    _cell("900", 2, 2, (260, 125, 272, 135)),
    _cell("500", 3, 1, (200, 145, 212, 155)),
    _cell("400", 3, 2, (260, 145, 272, 155)),
]


def _read(tmp_path: Path) -> Table:

    words = read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED), [1])[1]
    bold = [
        ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, True, 6.0, 0) for t, b, _ in words if t == "Secured:"
    ]
    table = read_table(1, (50, 80, 300, 180), _CELLS, words, bold)  # "Secured:" set in bold
    assert table is not None
    return table


def test_read_table_reads_header_rows_and_tree_from_the_printed_page(tmp_path: Path) -> None:
    table = _read(tmp_path)
    assert [[p.text for p in line] for line in table.header] == [["Particulars", "2025", "2024"]]
    assert [r.label for r in table.rows] == ["Secured:", "Term loans", "Debentures", "Total"]
    assert table.rows[1].cells == {0: "Term loans", 1: "1,000", 2: "900"}
    secured = table.rows[0]
    assert secured.total is table.rows[3] and secured.checked == "sum"


def test_read_table_keeps_every_printed_number(tmp_path: Path) -> None:
    table = _read(tmp_path)
    printed = sorted(t for _, _, t in _PRINTED if t[0].isdigit())
    held = [t for line in table.header for p in line for t in [p.text] if t[0].isdigit()]
    held += [t for r in table.rows for t in r.cells.values() if t[0].isdigit()]
    assert sorted(held) == printed


def test_read_table_finds_nothing_in_an_empty_box(tmp_path: Path) -> None:

    words = read_words(printed_pdf(tmp_path / "p.pdf", _PRINTED), [1])[1]
    assert read_table(1, (400, 400, 500, 500), _CELLS, words) is None


def test_keys_are_the_innermost_sections_and_a_parents_own_rows(tmp_path: Path) -> None:
    table = _read(tmp_path)
    assert [(path, [r.label for r in rows]) for path, rows in keys(table, "Borrowings")] == [
        (("Borrowings", "Secured:"), ["Term loans", "Debentures", "Total"]),
    ]
    parent = _row("Equity", bold=True)
    inner = _row("Reserves", bold=True)
    inner.children = [_row("General", 1)]
    parent.children = [inner, _row("Share capital", 2)]
    root = _row("")
    root.children = [parent]
    nested = Table(1, (0, 0, 1, 1), [], 0, 0.0, [], root)
    assert [(p, [r.label for r in rs]) for p, rs in keys(nested, "T")] == [
        (("T", "Equity", "Reserves"), ["General"]),
        (("T", "Equity"), ["Share capital"]),
    ]


def _sec(label: str, *kids: Row, value: float | None = None, total: Row | None = None) -> Row:
    row = _row(label) if value is None else _row(label, value)
    row.children, row.total = list(kids), total
    return row


def _indexed(kind: Kind, *top: Row) -> list[tuple[str, tuple[str, ...], list[str]]]:
    table = Table(1, (0, 0, 1, 1), [], 0, 0.0, [], _sec("", *top), kind)
    return [(f.index, f.path, [r.label for r in f.rows]) for f in sections(table, "T")]


@pytest.mark.parametrize(
    ("kind", "top", "expected"),
    [
        pytest.param(
            "figures",
            [_row("Revenue", 1), _row("Cost", 2)],
            [("", ("T",), ["Revenue", "Cost"])],
            id="a flat table has only the top level, unnumbered",
        ),
        pytest.param(
            "figures",
            [
                _sec("Equity", _sec("Reserves", _row("General", 1)), _row("Share capital", 2)),
                _sec("Liabilities", _row("Loans", 3)),
            ],
            [
                ("1.1", ("T", "Equity", "Reserves"), ["General"]),
                ("1", ("T", "Equity"), ["Share capital"]),
                ("2", ("T", "Liabilities"), ["Loans"]),
            ],
            id="sections number by their place in the tree",
        ),
        pytest.param(
            "figures",
            [
                _row("Revenue", 1),
                _sec("Secured:", _row("Term loans", 2)),
                _row("Other", 3),
                _sec("Unsecured:", _row("Deposits", 4)),
            ],
            [
                ("1", ("T", "Secured:"), ["Term loans"]),
                ("2", ("T", "Unsecured:"), ["Deposits"]),
                ("", ("T",), ["Revenue", "Other"]),
            ],
            id="rows between sections take no number",
        ),
        pytest.param(
            "figures",
            [_sec("Secured:", _row("Term loans", 2)), _sec("Unsecured:", total=_row("Total", 0))],
            [
                ("1", ("T", "Secured:"), ["Term loans"]),
                ("2", ("T", "Unsecured:"), ["Total"]),
            ],
            id="a heading closed by its total at once is a section holding the total",
        ),
        pytest.param(
            "figures",
            [_sec("Secured:", _row("Term loans", 2)), _sec("Unsecured:")],
            [("1", ("T", "Secured:"), ["Term loans"]), ("2", ("T", "Unsecured:"), [])],
            id="a heading with nothing under it is still numbered",
        ),
        pytest.param(
            "figures",
            [_sec("Revenue", _row("Domestic", 6), value=10)],
            [("1", ("T", "Revenue"), ["Domestic"])],
            id="a value row with rows under it is a section",
        ),
        pytest.param(
            "text",
            [_row("Name of the director"), _row("Meetings", 4)],
            [("", ("T",), ["Name of the director", "Meetings"])],
            id="a text table's wordy rows are not headings",
        ),
        pytest.param("figures", [], [], id="an empty table has no sections"),
    ],
)
def test_sections_carry_a_dotted_index(
    kind: Kind, top: list[Row], expected: list[tuple[str, tuple[str, ...], list[str]]]
) -> None:
    assert _indexed(kind, *top) == expected


def test_read_tables_reads_each_of_doclings_tables_from_the_pdf(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _PRINTED)
    grid = Grid(
        rows=(("Particulars", "2025", "2024"), ("Term loans", "1,000", "900")),
        header_rows=1,
        box=(50, 600, 300, 712),
    )
    [table] = read_tables(path, docling([[grid]]))
    assert table.page == 1
    assert "Total" in [r.label for r in table.rows]


def test_a_total_summing_the_top_level_closes_no_section() -> None:
    rows = [
        _row("Cash", 5),
        _row("Investments", bold=True),
        _row("Bonds", 1, x=20),
        _row("Funds", 2, x=20),
        _row("Total", 8),
    ]
    root = nest(rows)
    assert rows[1].total is None and rows[4] in root.children, _labels(root)


def test_a_plain_section_label_holds_at_least_the_row_after_it() -> None:
    rows = [_row("Revenue", 9), _row("Segment"), _row("Retail", 4)]
    assert _labels(nest(rows)) == ["Revenue", "Segment", "  Retail"]


_BLOCKS = [  # a table whose second block prints its own header mid-table
    (55, 700, "Particulars"),
    (200, 700, "2025"),
    (260, 700, "2024"),
    (55, 680, "Revenue"),
    (200, 680, "1,000"),
    (260, 680, "900"),
    (55, 665, "Cost"),
    (200, 665, "600"),
    (260, 665, "500"),
    (55, 645, "B. Shareholders of the Company holding over 5,00,000 shares"),
    (195, 630, "As at"),
    (255, 630, "As at"),
    (190, 618, "31.03.2025"),
    (250, 618, "31.03.2024"),
    (55, 600, "Promoter"),
    (200, 600, "700"),
    (260, 600, "650"),
    (55, 585, "Public"),
    (200, 585, "300"),
    (260, 585, "350"),
]


def _block_cells() -> list[Cell]:
    out: list[Cell] = []
    for row, baseline in enumerate((700, 680, 665, 600, 585)):
        top = 792 - baseline - 8
        for col, (left, right) in enumerate([(55, 150), (190, 240), (250, 300)]):
            out.append(_cell("x", row, col, (left, top, right, top + 10)))
    return out


def _blocked(tmp_path: Path, blocks: list[tuple[int, int, str]] = _BLOCKS) -> Table:

    words = read_words(printed_pdf(tmp_path / "p.pdf", blocks), [1])[1]
    table = read_table(1, (50, 85, 310, 215), _block_cells(), words)
    assert table is not None
    return table


def test_a_header_printed_mid_table_opens_a_block_of_its_own(tmp_path: Path) -> None:
    table = _blocked(tmp_path)
    assert table.kind == "figures" and len(table.blocks) == 2
    assert [(r.label, r.block) for r in table.rows] == [
        ("Revenue", 0),
        ("Cost", 0),
        ("B. Shareholders of the Company holding over 5,00,000 shares", 1),
        ("Promoter", 1),
        ("Public", 1),
    ]
    texts = [[p.text for p in line] for line in table.block_header(1)]
    assert texts == [["As", "at", "As", "at"], ["31.03.2025", "31.03.2024"]]
    assert table.block_header(0) == table.header


def test_a_blocks_title_holds_its_rows_its_figure_kept_as_words(tmp_path: Path) -> None:
    table = _blocked(tmp_path)
    title = table.rows[2]
    assert (title.values, title.label) == (
        {},
        "B. Shareholders of the Company holding over 5,00,000 shares",
    )
    assert [(path, [r.label for r in rows]) for path, rows in keys(table, "T")] == [
        (
            ("T", "B. Shareholders of the Company holding over 5,00,000 shares"),
            ["Promoter", "Public"],
        ),
        (("T",), ["Revenue", "Cost"]),
    ]


@pytest.mark.parametrize(
    "left",
    [
        pytest.param(55, id="set in the label column"),
        pytest.param(120, id="centred over the columns"),
    ],
)
def test_a_blocks_title_leads_its_block_wherever_it_prints(tmp_path: Path, left: int) -> None:
    title = (left, 645, "Major shareholders")
    table = _blocked(tmp_path, [title if t.startswith("B. ") else (x, y, t) for x, y, t in _BLOCKS])
    assert [(r.label, r.block) for r in table.rows][2:] == [
        ("Major shareholders", 1),
        ("Promoter", 1),
        ("Public", 1),
    ]


def test_read_table_keeps_every_number_across_blocks(tmp_path: Path) -> None:
    table = _blocked(tmp_path)
    printed = sorted(w for _, _, t in _BLOCKS for w in t.split() if w[0].isdigit())
    held = [w for line in table.lines for p in line for w in p.text.split() if w[0].isdigit()]
    assert sorted(held) == printed


def _grid(
    tmp_path: Path, printed: Sequence[tuple[float, float, str]], cells: list[Cell]
) -> tuple[Rows, Rows]:

    words = read_words(printed_pdf(tmp_path / "p.pdf", printed), [1])[1]
    table = read_table(1, (50, 70, 310, 215), cells, words)
    assert table is not None
    return grid_rows(table)


def test_a_table_prints_its_header_then_a_row_per_body_row(tmp_path: Path) -> None:
    head, body = _grid(tmp_path, _PRINTED, _CELLS)
    assert head == (("Particulars", "2025", "2024"),), head
    assert body == (
        ("Secured:", "", ""),
        ("Term loans", "1,000", "900"),
        ("Debentures", "500", "400"),
        ("Total", "1,500", "1,300"),
    ), body


def _narrow(header: Sequence[tuple[float, float, str]], tmp_path: Path) -> Rows:
    """The header of a two-row table whose three value columns print close together."""
    cols = [(150.0, 170.0), (173.0, 193.0), (196.0, 216.0)]
    printed = [(55.0, 700.0, "Particulars"), *header]
    cells = [_cell("Particulars", 0, 0, (55, 85, 90, 95))]
    for r, (baseline, label) in enumerate([(680.0, "Revenue"), (660.0, "Cost")], start=1):
        top = 792 - baseline - 8
        printed.append((55.0, baseline, label))
        cells.append(_cell(label, r, 0, (55, top, 90, top + 10)))
        for c, (left, right) in enumerate(cols, start=1):
            printed.append((left + 2, baseline, str(10 * r + c)))
            cells.append(_cell(str(10 * r + c), r, c, (left, top, right, top + 10)))
    head, _ = _grid(tmp_path, printed, cells)
    return head


_NO_LEAF = pytest.mark.xfail(
    strict=True, reason="value columns without a heading of their own merge: docs/todo.md 48"
)


@pytest.mark.parametrize(
    ("header", "first"),
    [
        pytest.param(
            [(150.0, 700.0, "30.9.26"), (173.0, 700.0, "30.6.26"), (196.0, 700.0, "30.9.25")],
            ("Particulars", "30.9.26", "30.6.26", "30.9.25"),
            id="dates printed close together keep a column each",
        ),
        pytest.param(
            [(150.0, 712.0, "Quarter ended"), (150.0, 700.0, "30.9.26")],
            ("", "Quarter ended", "Quarter ended", ""),
            id="a phrase over two columns prints whole in each",
            marks=_NO_LEAF,
        ),
        pytest.param(
            [(160.0, 712.0, "9"), (166.0, 712.0, "Months"), (150.0, 700.0, "30.9.26")],
            ("", "9 Months", "9 Months", ""),
            id="a number and the word after it are one phrase",
            marks=_NO_LEAF,
        ),
    ],
)
def test_a_header_line_prints_each_phrase_in_its_columns(
    tmp_path: Path, header: list[tuple[float, float, str]], first: tuple[str, ...]
) -> None:
    head = _narrow(header, tmp_path)
    assert head[0] == first, head


def test_a_row_of_words_under_no_label_keeps_its_columns(tmp_path: Path) -> None:
    table = _read(tmp_path)  # a body row of dates and no label, as an OCR'd header can leave
    dates = Row("31.12.2024 31.12.2023", {1: "31.12.2024", 2: "31.12.2023"}, {}, 200.0, False, [1])
    table.rows.insert(0, dates)
    _, body = grid_rows(table)
    assert body[0] == ("", "31.12.2024", "31.12.2023"), body


def test_a_row_of_words_keeps_its_columns_and_opens_no_section(tmp_path: Path) -> None:
    dated = {"500": "Euro", "400": "INR"}
    printed = [(x, y, dated.get(t, t)) for x, y, t in _PRINTED]
    cells = [replace(c, text=dated.get(c.text, c.text)) for c in _CELLS]
    cells.append(_cell("Total", 4, 0, (55, 165, 90, 175)))
    words = read_words(printed_pdf(tmp_path / "p.pdf", printed), [1])[1]
    table = read_table(1, (50, 70, 310, 215), cells, words)
    assert table is not None
    _, body = grid_rows(table)
    assert body[0] == ("Secured:", "", "") and body[2] == ("Debentures", "Euro", "INR"), body
    assert [r.label for r in table.rows if r.children] == ["Secured:"]


@pytest.mark.parametrize(
    ("kind", "printed"),
    [("figures", ("Note no. 2.13.", "", "")), ("text", ("Note no.", "2.13.", ""))],
)
def test_only_a_table_of_figures_prints_a_section_row_whole_with_every_word(
    tmp_path: Path, kind: Kind, printed: tuple[str, ...]
) -> None:
    table = replace(_read(tmp_path), kind=kind)
    table.lines.append([Piece("Note no.", (55, 200, 90, 210)), Piece("2.13.", (92, 200, 110, 210))])
    at = len(table.lines) - 1
    table.rows.append(Row("Note no.", {0: "Note no.", 1: "2.13."}, {}, 55.0, False, [at]))
    _, body = grid_rows(table)
    assert body[-1] == printed, body


def test_a_drawn_line_between_close_words_keeps_them_in_their_columns(tmp_path: Path) -> None:
    printed = [(55, 640, "Debentures held"), (102, 640, "Euro")]
    printed += [p for p in _PRINTED if p[1] != 640]
    cells = [c for c in _CELLS if c.row != 3]
    cells += [
        _cell("Debentures held", 3, 0, (55, 145, 99, 155)),
        _cell("Total", 4, 0, (55, 165, 90, 175)),
    ]
    words = read_words(printed_pdf(tmp_path / "p.pdf", printed), [1])[1]
    rules = [Rule(False, 100.5, 80.0, 190.0)]
    table = read_table(1, (50, 70, 310, 215), cells, words, rules=rules)
    assert table is not None
    [row] = [r for r in table.rows if r.label.startswith("Debentures")]
    assert not row.section, row


def test_a_blocks_header_lines_print_where_they_sit_in_the_body(tmp_path: Path) -> None:
    head, body = _grid(tmp_path, _BLOCKS, _block_cells())
    assert head == (("Particulars", "2025", "2024"),), head
    assert [row[0] for row in body] == [
        "Revenue",
        "Cost",
        "B. Shareholders of the Company holding over 5,00,000 shares",
        "",
        "",
        "Promoter",
        "Public",
    ], body
    assert body[3:5] == (("", "As at", "As at"), ("", "31.03.2025", "31.03.2024")), body
    assert body[2][1:] == ("", ""), "a block's title prints as words, its figure not a value"


def test_a_table_of_values_with_no_label_column_is_one_of_figures(tmp_path: Path) -> None:

    printed = [
        (427.0, 700.0, "As at"),
        (533.0, 700.0, "As at"),
        (379.0, 688.0, "31st March, 2025"),
        (487.0, 688.0, "31st March, 2024"),
        (423.0, 670.0, "178.24"),
        (526.0, 670.0, "206.85"),
        (418.0, 658.0, "4311.58"),
        (522.0, 658.0, "4282.70"),
    ]
    words = read_words(printed_pdf(tmp_path / "v.pdf", printed), [1])[1]
    table = read_table(1, (370.0, 80.0, 570.0, 140.0), [], words)
    assert table is not None
    assert (table.kind, table.header_lines) == ("figures", 2), table.lines


def test_a_row_of_words_in_its_columns_prints_them_all(tmp_path: Path) -> None:
    printed = [
        *_PRINTED[:10],
        (55.0, 630.0, "Notice period"),
        (200.0, 630.0, "NA"),
        (260.0, 630.0, "NA"),
        *_PRINTED[10:],
    ]
    rows = [
        _cell("Notice period", 4, 0, (55, 155, 90, 165)),
        _cell("Total", 5, 0, (55, 165, 90, 175)),
    ]
    _, body = _grid(tmp_path, printed, [*_CELLS, *rows])
    assert ("Notice period", "NA", "NA") in body, body
    assert ("Secured:", "", "") in body, "a title still prints whole in its label"


@pytest.mark.parametrize(
    "rules", [[], [Rule(False, 152.0, 0.0, 30.0)]], ids=["nothing drawn", "drawn"]
)
def test_a_blocks_title_never_crosses_a_drawn_line(rules: list[Rule]) -> None:
    lines = [
        [Piece("Major", (120, 0, 150, 10)), Piece("holders", (154, 0, 190, 10))],
        [Piece("As at", (200, 14, 230, 24)), Piece("As at", (250, 14, 280, 24))],
    ]
    body = Body(Evidence.of(lines, 100.0, rules, []), 0, [], (), False, [], 6.0)
    assert body.section(0) is (not rules)
    assert not replace(body, gutter=3.0).section(0), "words 4 points apart, past the gutter"
    assert _lead(body, 0, 1) == len(rules)


def test_read_tables_reports_a_twins_table_on_the_page_it_prints_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _PRINTED)
    grid = Grid(rows=(("Particulars", "2025", "2024"),), header_rows=1, box=(50, 600, 300, 712))
    monkeypatch.setattr(preparse, "printed_pages", lambda p: {1: 7})
    [table] = read_tables(path, docling([[grid]]))
    assert table.page == 7


def test_read_items_reads_a_twins_table_after_its_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _PRINTED)
    grid = Grid(rows=(("Particulars", "2025", "2024"),), header_rows=1, box=(50, 600, 300, 712))
    monkeypatch.setattr(preparse, "printed_pages", lambda p: {3: 1})
    for name in ("read_words", "read_glyphs", "read_rules", "read_fills"):
        monkeypatch.setattr(reading, name, lambda p, pages: {})
    called: list[int] = []

    def table(page: int, *rest: object, **named: object) -> None:
        called.append(page)

    monkeypatch.setattr(reading, "read_table", table)
    reading.read_items(path, docling([[grid], [grid], [grid]]))
    assert called == [1, 3, 2]


def test_a_drawn_column_printing_one_figure_is_no_part_of_the_labels(tmp_path: Path) -> None:
    rows = [("Particulars", "Units", "Amount"), ("Shares", "24,95,433", "250")]
    rows += [("Bonds", "", "519"), ("Funds", "", "785"), ("Total", "", "1,554")]
    placed = [
        (x, 700.0 - 12 * k, text)
        for k, row in enumerate(rows)
        for x, text in zip((55.0, 200.0, 280.0), row, strict=True)
        if text
    ]
    words = read_words(printed_pdf(tmp_path / "u.pdf", placed), [1])[1]
    rules = [Rule(False, x, 80, 150) for x in (170.0, 260.0)]
    table = read_table(1, (45, 80, 320, 150), [], words, rules=rules)
    assert table is not None and len(table.columns) == 3, table
    assert [(r.label, sorted(r.values)) for r in table.rows] == [
        ("Shares", [1, 2]),
        ("Bonds", [2]),
        ("Funds", [2]),
        ("Total", [2]),
    ]


def test_a_table_of_serials_and_one_column_keeps_its_figures(tmp_path: Path) -> None:
    said = ["Shares held", "2,345", "3,456", "4,567", "5,678"]
    placed = [(55.0, 700.0 - 12 * k, f"{k + 1}.") for k in range(5)]
    placed += [(85.0, 700.0 - 12 * k, text) for k, text in enumerate(said)]
    words = read_words(printed_pdf(tmp_path / "o.pdf", placed), [1])[1]
    table = read_table(1, (45, 80, 320, 150), [], words)
    assert table is not None and len(table.columns) == 1, table
    assert [bool(r.values) for r in table.rows][-4:] == [True] * 4, table.rows
