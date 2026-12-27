"""`tables.columns`: a table's columns found from where its words print, and its pieces placed."""

from __future__ import annotations

import pytest

from cltrplusf.tables.columns import (
    _candidates,
    _voters,
    detect,
    detect_departing,
    docling_disagrees,
    drawn_cuts,
    label_edge,
    label_end,
    place,
    segments,
)
from cltrplusf.tables.model import Cell, Extent, Piece, Rule

_BOX = (40.0, 0.0, 300.0, 400.0)


def _p(text: str, left: float, right: float, top: float = 0.0) -> Piece:
    return Piece(text, (left, top, right, top + 10.0))


def _rows(n: int, *extra: list[Piece]) -> list[list[Piece]]:
    """A header line, then `n` body lines: a label, a figure ending at 150, one ending at 220."""
    head = [_p("Particulars", 50, 100), _p("2025", 130, 150), _p("2024", 200, 220)]
    body = [[_p(f"Item {k}", 50, 90), _p("1,234", 125, 150), _p("987", 205, 220)] for k in range(n)]
    return [head, *body, *extra]


def _count(columns: list[Extent]) -> int:
    return len(columns)


@pytest.mark.parametrize(
    ("lines", "label_right", "flat", "expected"),
    [
        pytest.param(_rows(10), 124.0, False, 3, id="a label and two figure columns"),
        pytest.param(
            _rows(10, [_p("Assets carried at fair value through", 50, 230)]),
            124.0,
            False,
            3,
            id="one line across the gutters does not merge columns",
        ),
        pytest.param(
            [
                [
                    _p("Name", 50, 90),
                    _p("Note", 120, 140),
                    _p("Amount", 180, 220),
                    _p("Other", 280, 300),
                ],
                *[
                    [
                        _p(f"Item {k}", 50, 90),
                        _p("17619.87", 120, 150),
                        _p("see note", 140, 195) if k < 1 else _p("x", 290, 291),
                        _p("4,000", 196, 220),
                    ]
                    for k in range(10)
                ],
            ],
            119.0,
            False,
            4,
            id="two printed figure columns with words bridging them on one line in ten are split",
        ),
        pytest.param(
            [
                [_p("Particulars", 70, 120), _p("2025", 230, 250)],
                *[
                    [_p(f"{k}.", 50, 58), _p("Item", 70, 110), _p("1,234", 225, 250)]
                    for k in range(10)
                ],
            ],
            224.0,
            False,
            2,
            id="the label column ends at the gutter before the first value",
        ),
        pytest.param(
            [
                [_p("Name", 50, 90), _p("City", 150, 190)],
                *[[_p("Anita Rao", 50, 101), _p("Pune", 150, 180)] for _ in range(10)],
                [_p("Employees hired in the year and since", 50, 200)],
            ],
            40.0,
            True,
            2,
            id="one line across a gutter of words does not merge it",
        ),
        pytest.param(
            [
                [_p("Name", 50, 100), _p("City", 120, 160)],
                *[[_p("Anita Rao", 50, 101), _p("Pune", 104, 140)] for _ in range(10)],
            ],
            40.0,
            True,
            1,
            id="a narrow gutter does not split where the header also leaves a gap",
        ),
        pytest.param(
            [
                [_p("Name and city", 50, 160)],
                *[[_p("Anita Rao", 50, 101), _p("Pune", 104, 140)] for _ in range(10)],
            ],
            40.0,
            True,
            1,
            id="a narrow gutter without a header gap does not split",
        ),
        pytest.param(
            [[_p("Particulars", 50, 100)], [_p("Item", 50, 90), _p("1,234", 125, 150)]],
            124.0,
            False,
            2,
            id="one body line: no printed figure column to split",
        ),
        pytest.param(
            [[_p("Particulars", 50, 100), _p("2025", 130, 150)]],
            124.0,
            False,
            2,
            id="no body line: the label column and one more",
        ),
    ],
)
def test_detect(lines: list[list[Piece]], label_right: float, flat: bool, expected: int) -> None:
    found = detect(lines, 1, _BOX, label_right, flat=flat)
    assert _count(found) == expected, found
    assert all(a < b for a, b in found), found
    assert all(x[1] == y[0] for x, y in zip(found, found[1:], strict=False)), "columns touch"


def _serials(
    head: list[Piece], numbers: int = 10, mark: str = "{k}.", right: str = "Item"
) -> list[list[Piece]]:
    """A header line, then body lines: a serial number at 50-58 on the first `numbers` of ten, a
    label at 70-110 (`right`), a figure ending at 250."""
    body = [
        [
            *([_p(mark.format(k=k + 1), 50, 58)] if k < numbers else []),
            _p(right, 70, 110),
            _p("1,234", 225, 250),
        ]
        for k in range(10)
    ]
    return [head, *body]


_FIGURE = _p("2025", 230, 250)
_DOWN = [Rule(False, 64, 0, 200)]  # a line drawn between the serials and the labels


@pytest.mark.parametrize(
    ("lines", "rules", "flat", "rights"),
    [
        pytest.param(
            _serials([_p("S.No.", 50, 60), _p("Particulars", 70, 120), _FIGURE]),
            [],
            False,
            [65.0, 172.5],
            id="a serial column under its own heading is its own column",
        ),
        pytest.param(
            _serials([_p("Particulars", 70, 120), _FIGURE]),
            [],
            False,
            [172.5],
            id="a serial column with no heading joins the labels",
        ),
        pytest.param(
            _serials([_p("Particulars of the items", 50, 120), _FIGURE]),
            [],
            False,
            [172.5],
            id="a heading shared by the serials and the labels joins them",
        ),
        pytest.param(
            _serials([_p("(₹ in crore)", 50, 62)]),
            [],
            False,
            [224.0],
            id="a unit printed over the serials is no heading of theirs",
        ),
        pytest.param(
            [[_p("1.", 50, 58), _p("Particulars", 70, 120), _FIGURE], *_serials([])[1:]],
            [],
            False,
            [172.5],
            id="a serial number read into the header is no heading",
        ),
        pytest.param(
            _serials([_p("Sr", 50, 55), _p("No.", 56, 66), _p("Name", 69, 90), _FIGURE]),
            [],
            False,
            [67.5, 167.5],
            id="a heading printed close to the labels' still parts them",
        ),
        pytest.param(
            _serials([_p("Particulars", 70, 120), _FIGURE]),
            _DOWN,
            False,
            [172.5],
            id="a drawn line does not keep a serial column with no heading",
        ),
        pytest.param(
            _serials([_p("S.No.", 50, 60), _p("Particulars", 70, 120), _FIGURE]),
            _DOWN,
            False,
            [64.0, 172.5],
            id="a drawn line under a serial heading is the column's edge",
        ),
        pytest.param(
            _serials([_p("Particulars", 70, 120), _FIGURE]),
            [],
            True,
            [172.5],
            id="a text table joins a serial column with no heading too",
        ),
        pytest.param(
            _serials([_p("S.No.", 50, 60), _p("Particulars", 70, 120), _FIGURE]),
            [],
            True,
            [65.0, 172.5],
            id="a text table keeps a serial column under its own heading",
        ),
        pytest.param(
            _serials([_p("Particulars", 70, 120), _FIGURE], mark="A{k}"),
            _DOWN,
            False,
            [64.0, 172.5],
            id="a first column of codes is no serial column",
        ),
        pytest.param(
            _serials([_p("Particulars", 70, 120), _FIGURE], numbers=1),
            _DOWN,
            False,
            [64.0, 172.5],
            id="one numbered line makes no serial column",
        ),
        pytest.param(
            _serials([_p("Particulars", 70, 120), _FIGURE], right="2,345"),
            _DOWN,
            False,
            [64.0, 172.5],
            id="numbers beside figures, not labels, are no serial column",
        ),
    ],
)
def test_serial_columns(
    lines: list[list[Piece]], rules: list[Rule], flat: bool, rights: list[float]
) -> None:
    found = detect(lines, 1, _BOX, 224.0, rules=rules, flat=flat)
    assert [round(b, 1) for _, b in found[:-1]] == rights, found


def test_a_label_edge_found_at_the_serials_moves_past_them() -> None:
    lines = _serials([_p("Particulars", 70, 120), _FIGURE])
    found = detect(lines, 1, _BOX, 60.0)
    assert [round(b, 1) for _, b in found[:-1]] == [172.5], found


@pytest.mark.parametrize(
    ("head", "rules", "end"),
    [
        pytest.param(
            [_p("Particulars", 70, 120), _FIGURE], [], 172.5, id="serials with the labels"
        ),
        pytest.param(
            [_p("S.No.", 50, 60), _p("Particulars", 70, 120), _FIGURE],
            [],
            172.5,
            id="serials in a column before them",
        ),
        pytest.param(
            [_p("Particulars", 70, 120), _FIGURE],
            _DOWN + [Rule(False, 200, 0, 200)],
            200.0,
            id="column lines drawn",
        ),
    ],
)
def test_the_labels_end_with_their_column(head: list[Piece], rules: list[Rule], end: float) -> None:
    columns, _, serials = detect_departing(_serials(head), 1, _BOX, 224.0, rules=rules)
    assert label_end(columns, serials) == end


def test_header_lines_mid_table_are_left_out_of_the_gutters() -> None:
    lines = [[_p("Name", 50, 90), _p("City", 150, 190)]]
    lines += [[_p("Anita Rao", 50, 101), _p("Pune", 150, 180)] for _ in range(10)]
    lines[6:6] = [[_p("Employees hired in the year", 50, 170), _p("and since", 185, 200)]] * 2
    assert _count(detect(lines, 1, _BOX, 40.0, flat=True)) == 1, "two crossing lines merge"
    assert _count(detect(lines, 1, _BOX, 40.0, skip=[6, 7], flat=True)) == 2, "skipped, they do not"


_COLUMNS: list[Extent] = [(40.0, 110.0), (110.0, 170.0), (170.0, 300.0)]


@pytest.mark.parametrize(
    ("piece", "column"),
    [
        pytest.param(_p("Revenue", 50, 90), 0, id="a word in the label column"),
        pytest.param(_p("1,234", 150, 172), 2, id="a value by its right edge"),
        pytest.param(_p("2025", 150, 172), 1, id="a year by its overlap"),
        pytest.param(_p("Total", 100, 160), 1, id="a word by its largest overlap"),
        pytest.param(_p("x", 310, 320), 2, id="a piece outside every column: the nearest"),
    ],
)
def test_place(piece: Piece, column: int) -> None:
    assert place([[piece]], _COLUMNS) == [[column]], piece


def test_place_without_columns_puts_everything_in_the_first() -> None:
    assert place([[_p("a", 0, 1), _p("b", 5, 6)]], []) == [[0, 0]]


def _cell(col: int, left: float, right: float) -> Cell:
    return Cell("x", 0, col, 1, col + 1, (left, 0.0, right, 10.0))


@pytest.mark.parametrize(
    ("cells", "disagrees"),
    [
        pytest.param([], False, id="Docling found no columns: no claim"),
        pytest.param(
            [_cell(0, 40, 110), _cell(1, 110, 170), _cell(2, 170, 300)],
            False,
            id="as many columns",
        ),
        pytest.param([_cell(0, 40, 110), _cell(1, 110, 300)], True, id="fewer columns"),
    ],
)
def test_docling_disagrees(cells: list[Cell], disagrees: bool) -> None:
    assert docling_disagrees(_COLUMNS, cells) is disagrees


@pytest.mark.parametrize(
    ("lines", "edge"),
    [
        pytest.param(
            [[_p("Policy", 50, 80), _p("Applies", 200, 240)]] * 3,
            140.0,
            id="the first wide gutter",
        ),
        pytest.param([[_p("One long line of prose", 50, 240)]], 300.0, id="no gutter: the box"),
    ],
)
def test_label_edge(lines: list[list[Piece]], edge: float) -> None:
    assert label_edge(lines, _BOX) == edge, lines


def _v(x: float, top: float, bottom: float) -> Rule:
    return Rule(False, x, top, bottom)


_PITCHED = [[_p("Item", 20, 60, top=12.0 * k)] for k in range(4)]  # a row pitch of 12


@pytest.mark.parametrize(
    ("rules", "lines", "expected"),
    [
        pytest.param(
            [_v(100, 0, 40), _v(100, 50, 200)],
            _PITCHED,
            [_v(100, 0, 200)],
            id="a break shorter than the row pitch that no text crosses joins",
        ),
        pytest.param(
            [_v(100, 0, 40), _v(100, 52, 200)],
            _PITCHED,
            [_v(100, 0, 40), _v(100, 52, 200)],
            id="a break a row pitch long stays apart",
        ),
        pytest.param(
            [_v(100, 0, 40), _v(100, 50, 200)],
            [*_PITCHED, [_p("A long label", 20, 140, top=42)]],
            [_v(100, 0, 40), _v(100, 50, 200)],
            id="a break text runs through stays apart",
        ),
        pytest.param(
            [_v(100, 40, 200), _v(100.0001, 0, 40)],
            [],
            [_v(100, 0, 200)],
            id="pieces a float apart, the higher one at the larger x, keep the earliest start",
        ),
        pytest.param(
            [_v(100, 0, 40), _v(140, 40, 200)],
            [],
            [_v(100, 0, 40), _v(140, 40, 200)],
            id="pieces at different x never join",
        ),
    ],
)
def test_segments(rules: list[Rule], lines: list[list[Piece]], expected: list[Rule]) -> None:
    assert segments(rules, lines) == expected


def _grid(*xs: float) -> list[Rule]:
    return [_v(x, 0, 100) for x in xs]


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        pytest.param(_grid(110, 180), [110, 180], id="lines with figures between them part"),
        pytest.param(
            _grid(108, 111, 180), [109.5, 180], id="two lines with nothing between: one gap"
        ),
        pytest.param(
            [_v(108, 0, 40), _v(111, 60, 100), *_grid(180)],
            [108, 111, 180],
            id="lines never drawn side by side are not one gap",
        ),
        pytest.param(
            _grid(110, 152, 180),
            [110, 152, 180],
            id="lines with only header text between them part",
        ),
        pytest.param(
            [_v(105, 32, 38), _v(160, 0, 100)],
            [105, 160],
            id="a short line and a long one with figures between them where the long one runs part",
        ),
        pytest.param(
            [_v(155, 20, 100), _v(178, 20, 100)],
            [155, 178],
            id="lines with text between them only above where they are drawn part",
        ),
        pytest.param(
            _grid(95, 98, 180), [96.5, 180], id="text printed across both lines leaves them one gap"
        ),
        pytest.param(
            _grid(158, 165), [158, 165], id="text starting inside the gap and running past parts"
        ),
        pytest.param(
            [_v(158, 15, 100), _v(165, 15, 100)],
            [161.5],
            id="a heading crossing one line above where the lines are drawn leaves them one gap",
        ),
        pytest.param(
            [*_grid(110, 152), _v(180, 0, 12), _v(180, 45, 55)],
            [110, 152, 180],
            id="a line drawn in the header, then in the body, parts what the header prints between",
        ),
        pytest.param(
            [_v(185, 0, 12)],
            [185],
            id="a line drawn in the header alone parts the body where nothing crosses below it",
        ),
        pytest.param(
            [_v(140, 0, 12)],
            [],
            id="a line drawn in the header alone that body text crosses below it is no cut",
        ),
        pytest.param(
            [*_grid(110, 180), _v(218, 26, 44)],
            [110, 180],
            id="the right border, drawn between lines whose figures poke past it, is no cut",
        ),
    ],
)
def test_drawn_cuts(rules: list[Rule], expected: list[float]) -> None:
    lines = [
        [_p("Particulars", 50, 100, top=0), _p("Note", 160, 175, top=0)],
        *[
            [
                _p("Item", 50, 90, top=20 * k),
                _p("1,234", 125, 150, top=20 * k),
                _p("987", 195, 220, top=20 * k),
            ]
            for k in range(1, 5)
        ],
    ]
    assert drawn_cuts(rules, lines, lines[1:]) == expected


@pytest.mark.parametrize(
    ("crossing", "rules", "expected"),
    [
        pytest.param(
            [_p("Other than", 150, 190, top=100), _p("Permanent", 193, 230, top=100)],
            [_v(185, 0, 12)],
            [185],
            id="a line drawn in the header alone passes a section row below it",
        ),
        pytest.param(
            [_p("Other than", 150, 190, top=100), _p("Permanent", 193, 230, top=100)],
            [_v(185, 0, 110)],
            [185],
            id="a line drawn through the body passes a section row",
        ),
        pytest.param(
            [_p("Total", 50, 90, top=100), _p("carried over", 150, 230, top=100)],
            [_v(185, 0, 12)],
            [],
            id="a line drawn in the header alone that a row of two phrases crosses is no cut",
        ),
    ],
)
def test_drawn_cuts_pass_section_rows(
    crossing: list[Piece], rules: list[Rule], expected: list[float]
) -> None:
    lines = [
        [_p("Particulars", 50, 100, top=0), _p("Note", 160, 175, top=0)],
        *[[_p("Item", 50, 90, top=20 * k), _p("1,234", 125, 150, top=20 * k)] for k in range(1, 5)],
        crossing,
    ]
    assert drawn_cuts(rules, lines, lines[1:]) == expected


def test_lines_drawn_in_the_header_alone_judge_the_body_they_reach() -> None:
    lines = [
        [_p("Particulars", 50, 95, top=0), _p("2025", 165, 185, top=0)],
        *[
            [_p("Item", 50, 90, top=t), _p("note", 110, 140, top=t), _p("1,234", 160, 185, top=t)]
            for t in (20, 40, 60)
        ],
    ]
    assert drawn_cuts([_v(100, 0, 12), _v(150, 0, 12)], lines, lines[1:]) == [100, 150]


_FIGURES = [
    [
        _p("Item", 50, 90, top=20 * k),
        _p("1,234", 125, 150, top=20 * k),
        _p("987", 195, 220, top=20 * k),
    ]
    for k in range(1, 13)
]


def _words(right_start: float) -> list[list[Piece]]:
    """Twelve body lines: a label, then two words whose gap ends at `right_start`."""
    return [
        [
            _p("Item", 50, 90, top=20 * k),
            _p("Payables", 125, 150, top=20 * k),
            _p("party", right_start, right_start + 15, top=20 * k),
        ]
        for k in range(1, 13)
    ]


def _signed(signed: set[int], other: str | None) -> list[list[Piece]]:
    """Twelve body lines: a label, then on the `signed` lines a currency sign far left of its
    figure; on the rest `other` there instead, or nothing."""
    out: list[list[Piece]] = []
    for k in range(1, 13):
        left = "₹" if k in signed else other
        line = [_p("Item", 50, 90, top=20 * k)]
        if left is not None:
            line.append(_p(left, 125, 131, top=20 * k))
        out.append([*line, _p("1,044", 160, 185, top=20 * k)])
    return out


def _tight() -> list[list[Piece]]:
    """Twelve body lines: a label, then two figure columns a point apart."""
    return [
        [
            _p("Item", 50, 90, top=20 * k),
            _p("1,234", 125, 150, top=20 * k),
            _p("987", 151, 166, top=20 * k),
        ]
        for k in range(1, 13)
    ]


@pytest.mark.parametrize(
    ("head", "body", "expected"),
    [
        pytest.param(
            [[_p("2025", 130, 150), _p("2024", 200, 220)]],
            _FIGURES,
            [110, 172.5],
            id="a gutter with a heading on each side is made a line",
        ),
        pytest.param(
            [],
            _FIGURES,
            [110, 172.5],
            id="with no header every gutter is made a line at its middle",
        ),
        pytest.param(
            [[_p("Particulars", 50, 100), _p("2024", 200, 220)]],
            _FIGURES,
            [110],
            id="a heading outside the part is no heading on that side",
        ),
        pytest.param(
            [
                [_p("As at March", 130, 220)],
                [_p("Funded", 125, 150, top=10), _p("Unfunded", 185, 220, top=10)],
            ],
            _FIGURES,
            [110, 167.5],
            id="a gutter between subheadings under one heading is made a line",
        ),
        pytest.param(
            [[_p("As at March", 130, 220)]],
            _FIGURES,
            [110],
            id="a gutter under one heading alone is not",
        ),
        pytest.param(
            [
                [_p("As at March", 130, 220, top=-30)],
                [_p("Funded", 125, 150, top=-20)],  # the top band: a rule under it at -9.5
                [_p("Unfunded", 185, 220, top=-8)],
            ],
            _FIGURES,
            [110],
            id="headings parted by a rule, one each side, are not a band on each side",
        ),
        pytest.param(
            [
                [_p("2025", 130, 150, top=-30), _p("2024", 200, 220, top=-30)],
                [_p("Restated", 195, 220, top=-8)],  # the band above the body: one side only
            ],
            _FIGURES,
            [110, 172.5],
            id="a line climbs past a band it does not part to the first it does",
        ),
        pytest.param(
            [
                [_p("Consolidated", 195, 220, top=-30)],  # a title band, on one side only
                [_p("2025", 130, 150, top=-8), _p("2024", 200, 220, top=-8)],
            ],
            _FIGURES,
            [110, 172.5],
            id="a line stops under a band it does not part",
        ),
        pytest.param(
            [
                [_p("2025", 130, 150), _p("2024", 200, 220)],
                [_p("Total for the year", 125, 220, top=10)],
            ],
            _FIGURES,
            [110],
            id="a line crossing header text right above the body reaches no band",
        ),
        pytest.param(
            [[_p("(₹ in crore)", 195, 220)], [_p("2025", 130, 150, top=10)]],
            _FIGURES,
            [110],
            id="a unit stated on one side is no heading",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _p("2024", 200, 220)]],
            [
                *_FIGURES,
                *[
                    [_p("Total", 50, 90, top=t), _p("carried over the years", 120, 210, top=t)]
                    for t in (300, 320)
                ],
            ],  # two lines in 14
            [110],
            id="a gutter body text crosses is not made a line",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _p("2024", 200, 220)]],
            [
                *_FIGURES,
                *[
                    [_p("Other than", 120, 170, top=t), _p("Permanent", 173, 210, top=t)]
                    for t in (300, 320)
                ],
            ],
            [110, 172.5],
            id="section headers across a gutter let it through",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _p("2024", 200, 220)]],
            [
                *_FIGURES,
                *[
                    [_p("2", 50, 55, top=t), _p("Expansion carried over", 120, 210, top=t)]
                    for t in (300, 320)
                ],
            ],
            [110],
            id="a serial number printed apart from its label is a phrase: the line votes",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _p("2024", 200, 220)]],
            [
                *_FIGURES,
                *[
                    [_p("carried", 120, 160, top=t), _p("over", 174, 210, top=t)]
                    for t in (300, 320)
                ],
                *[
                    [_p("brought", 120, 180, top=t), _p("in", 194, 210, top=t)] for t in (340, 360)
                ],  # each pair's gap under the other's words
            ],
            [110],
            id="words wider apart than the gutter floor are two phrases: the line votes",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _p("2024", 200, 220)]],
            [*_FIGURES, *[[_p("FY 2023-24", 140, 200, top=t)] for t in (300, 320)]],
            [110, 172.5],
            id="a lone year across a gutter lets it through",
        ),
        pytest.param(
            [
                [_p("CAPITAL ACCOUNTS", 125, 180)],
                [_p("Gross Block", 125, 150, top=10), _p("Depreciation", 177, 220, top=10)],
            ],
            _FIGURES,
            [110, 163.5],
            id="a line crossing a parent heading, not a leaf, is cut where it parts the leaves",
        ),
        pytest.param(
            [[_p("For the", 140, 171), _p("year", 173, 230)]],
            _FIGURES,
            [110],
            id="a crack between words of one heading, under a character wide, lets no line through",
        ),
        pytest.param(
            [
                [_p("As at March", 125, 180, top=-5)],
                [_p("2025", 130, 150), _p("2024", 200, 220)],
                [_p("(i)", 160, 165, top=10)],
            ],
            _FIGURES,
            [110, 180.0],
            id="the line goes in the widest range the header lets it through",
        ),
        pytest.param(
            [[_p("Note", 112, 122), _p("2025", 130, 150), _p("2024", 200, 220)]],
            _FIGURES,
            [110, 172.5],
            id="the margin against a drawn line is no gutter",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _p("2024", 153, 168)]],
            _words(153),
            [110],
            id="a gap narrower than one and a half characters is a word space, not a gutter",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _p("2024", 158, 173)]],
            _words(158),
            [110, 154.0],
            id="a gap of one and a half characters or more is a gutter",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _p("Share", 152, 167)]],
            _tight(),
            [110, 150.5],
            id="two figure columns closer than a word space are parted",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _p("Share", 152, 167)]],
            [
                *_tight(),
                *[
                    [_p("Total", 50, 90, top=t), _p("carried over", 140, 160, top=t)]
                    for t in (300, 320)
                ],
            ],
            [110],
            id="a gap between figure columns body text crosses is not",
        ),
        pytest.param(
            [[_p("Note", 125, 140), _p("2025", 160, 185)]],
            _signed(set(range(1, 13)), "A1"),
            [110],
            id="a currency sign on every line keeps its figure",
        ),
        pytest.param(
            [[_p("Note", 125, 140), _p("2025", 160, 185)]],
            _signed({1}, "A1"),
            [110, 150.0],
            id="a sign on one line of twelve does not stop a gutter",
        ),
        pytest.param(
            [[_p("Note", 125, 140), _p("2025", 160, 185)]],
            _signed({1, 12}, None),
            [110],
            id="lines printing on one side of a gap only do not vote",
        ),
        pytest.param(
            [[_p("Note", 125, 140), _p("2025", 160, 185)]],
            [
                [_p("Item", 50, 90, top=20 * k), _p("A1", 125, 131, top=20 * k)]
                if k % 2
                else [_p("Item", 50, 90, top=20 * k), _p("1,044", 160, 185, top=20 * k)]
                for k in range(1, 13)
            ],
            [110, 150.0],
            id="a gap no line prints on both sides of is not vetoed",
        ),
        pytest.param(
            [[_p("From", 125, 150), _p("To", 153, 180)]],
            [
                [
                    _p("Item", 50, 90, top=20 * k),
                    _p("1,780.90", 125, 150, top=20 * k),
                    _p("-3,415.25", 153, 180, top=20 * k),
                ]
                for k in range(1, 13)
            ],
            [110],
            id="a range on every line keeps its two figures in one column",
        ),
    ],
)
def test_detect_makes_gutters_in_drawn_parts_lines(
    head: list[list[Piece]], body: list[list[Piece]], expected: list[float]
) -> None:
    found = detect(
        [*head, *body], len(head), _BOX, 100.0, rules=[_v(110, 0, 320), Rule(True, -9.5, 110, 300)]
    )
    assert [b for _, b in found[:-1]] == expected, found


def _entries(label: str, entry: str) -> list[list[Piece]]:
    """Twelve body lines: a label ending at 90, an entry from 125 to 150, a figure at 205."""
    return [
        [
            _p(label, 50, 90, top=20 * k),
            _p(entry, 125, 150, top=20 * k),
            _p("987", 205, 220, top=20 * k),
        ]
        for k in range(1, 13)
    ]


_NEXT = _p("2024", 200, 220)


@pytest.mark.parametrize(
    ("head", "body", "drawn", "expected"),
    [
        pytest.param(
            [[_p("2025", 130, 150), _NEXT]],
            _entries("Item", "1,234"),
            [],
            [107.5, 175],
            id="labels under no heading end at their gutter",
        ),
        pytest.param(
            [[_p("Basis", 125, 150), _NEXT]],
            _entries("Item", "Monthly"),
            [],
            [107.5, 175],
            id="with words in the next column too",
        ),
        pytest.param(
            [[_p("March 31, 2025", 100, 150), _NEXT]],
            _entries("Item", "1,234"),
            [],
            [95, 175],
            id="clear of a heading reaching into the gutter",
        ),
        pytest.param(
            [[_p("As at March 31, 2025", 60, 150), _NEXT]],
            _entries("Item", "1,234"),
            [],
            [175],
            id="not through a heading across the gutter",
        ),
        pytest.param(
            [[_NEXT]], _entries("Item", "1,234"), [], [175], id="nor with none over the next column"
        ),
        pytest.param(
            [[_p("Note", 95, 115), _NEXT]],
            _entries("Item", "1,234"),
            [],
            [175],
            id="nor with one in the gutter alone",
        ),
        pytest.param(
            [[_p("(₹ in crore)", 125, 150)], [_NEXT]],
            _entries("Item", "1,234"),
            [],
            [175],
            id="nor with only a unit line over it",
        ),
        pytest.param(
            [[_p("Assets", 50, 85)], [_p("2025", 130, 150, top=14), _p("2024", 200, 220, top=14)]],
            _entries("Item", "1,234"),
            [Rule(True, 12, 40, 300)],
            [175],
            id="nor where the labels have a heading",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _NEXT]],
            _entries("1.", "1,234"),
            [],
            [175],
            id="nor after numbering alone",
        ),
        pytest.param(
            [[_p("2025", 130, 150), _NEXT]],
            [[_p("Cash", 20, 38, top=line[0].box[1]), *line] for line in _entries("Item", "1,234")],
            [_v(45, 0, 400)],
            [45, 175],
            id="nor in a part right of the labels'",
        ),
    ],
)
def test_labels_under_no_heading_end_at_their_gutter(
    head: list[list[Piece]], body: list[list[Piece]], drawn: list[Rule], expected: list[float]
) -> None:
    found = detect([*head, *body], len(head), _BOX, 100.0, rules=[_v(175, 0, 400), *drawn])
    assert [b for _, b in found[:-1]] == expected, found


@pytest.mark.parametrize("rules", [[], [_v(160, 0, 100)]], ids=["nothing drawn", "a line drawn"])
def test_a_line_parted_by_a_drawn_line_votes(rules: list[Rule]) -> None:
    body = [[_p("Other than", 120, 158, top=20), _p("Permanent", 162, 200, top=20)]]
    assert len(_voters(body, 6.0, rules)) == len(rules)


@pytest.mark.parametrize("rules", [[], [_v(170, 0, 400)]], ids=["nothing drawn", "a line drawn"])
def test_a_sign_parted_from_its_figure_by_a_drawn_line_vetoes_no_gutter(rules: list[Rule]) -> None:
    body = [
        [_p("Item", 50, 90, top=t), _p("₹", 130, 136, top=t), _p("549.31", 197, 220, top=t)]
        for t in range(20, 260, 20)
    ]
    found = _candidates((40, 300), body, rules, 6.0)
    assert any(a < 170 < b for a, b in found) is bool(rules), found
