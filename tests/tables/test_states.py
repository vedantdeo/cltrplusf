"""`tables.states`: the header found by the state machine (drawn lines confirmed by shading or font,
the top border, section rows, headerless tables, no cut through text), and the evidence it reads."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import replace

import pytest

from cltrplusf.config import (
    TABLE_EXIT_LEAST,
    TABLE_EXIT_PASSED_COST,
    TABLE_EXIT_POINTS,
    TABLE_SPLIT_VALUE_COST,
)
from cltrplusf.tables import states
from cltrplusf.tables.header import header_rows
from cltrplusf.tables.model import Box, Piece, Rule, Style
from cltrplusf.tables.states import (
    TEXT_RULE,
    Evidence,
    Exit,
    Header,
    Trace,
    body_columns,
    header_extent,
    into_body,
    line_style,
    refused,
    shaded_lines,
    signals,
    title_in,
    unit_line,
    value_row,
)

_BODY_BOX = (0.0, 0.0, 300.0, 40.0)
EDGE = 150.0  # where the label column ends in these tables
PLAIN: Style = (9.0, 0, False)
BOLD: Style = (9.0, 0, True)

Spec = tuple[float, list[tuple[str, float]], Style | None]  # top, (text, left) pieces, style


def _line(top: float, pieces: list[tuple[str, float]], style: Style | None = PLAIN) -> list[Piece]:
    return [
        Piece(t, (x, top, x + 6.0 * len(t), top + 8.0), bool(style and style[2]), style)
        for t, x in pieces
    ]


def _lines(spec: list[Spec]) -> list[list[Piece]]:
    return [_line(top, pieces, style) for top, pieces, style in spec]


def _extent(
    lines: list[list[Piece]],
    edge: float,
    rules: Sequence[Rule] = (),
    fills: Sequence[Box] = (),
    trace: Trace | None = None,
) -> int | None:
    return header_extent(Evidence.of(lines, edge, rules, fills), _BODY_BOX, trace)


def _rule(y: float) -> Rule:
    return Rule(True, y, 5.0, 300.0)


def _gap(i: int) -> Rule:
    """A rule drawn in the gap above line `i` of lines 12 points apart."""
    return _rule(12.0 * i - 2.0)


VALUES = [("Revenue", 10.0), ("1,000", 200.0)]
UNIT = [("(₹ in crore)", 200.0)]


def _rows(spec: list[tuple[list[tuple[str, float]], Style]]) -> list[Spec]:
    return [(12.0 * i, pieces, style) for i, (pieces, style) in enumerate(spec)]


_AS_AT = _rows([([("As at", 200.0)], PLAIN), ([("Particulars", 10.0)], PLAIN), (VALUES, PLAIN)])
_ASSETS = _rows([([("As at", 200.0)], PLAIN), ([("Assets", 10.0)], PLAIN), (VALUES, PLAIN)])
_BOLD_PARTICULARS = _rows(
    [([("As at 2025", 200.0)], PLAIN), ([("Particulars", 10.0)], BOLD), (VALUES, PLAIN)]
)
_YEAR = _rows([([("As at", 200.0)], PLAIN), ([("2025", 200.0)], PLAIN), (VALUES, PLAIN)])
_BORDERED = _rows(  # ITC FY26 p310: the period heading printed from the label column
    [(UNIT, PLAIN), ([("As at 31st March, 2025", 100.0)], PLAIN), (VALUES, PLAIN)]
)
_HEADERLESS = _rows([(UNIT, PLAIN), ([("Assets", 10.0)], PLAIN), (VALUES, PLAIN)])
_SCHEDULE = _rows(
    [
        ([("At", 200.0)], PLAIN),
        ([("31.03.2024", 200.0)], PLAIN),
        ([("SCHEDULE 3 - DEPOSITS", 10.0)], PLAIN),
        ([("A.", 10.0), ("I.", 22.0), ("Demand deposits", 40.0)], PLAIN),
        ([("i)", 10.0), ("From banks", 30.0), ("47,613,641", 200.0)], PLAIN),
    ]
)
_COLUMN_NUMBERS = _rows(
    [
        ([("Particulars", 10.0), ("As at", 200.0)], PLAIN),
        ([("1", 10.0), ("2", 200.0)], PLAIN),
        (VALUES, PLAIN),
    ]
)
_NUMBERS_IN_WORDS = _rows(
    [
        ([("Grounds", 10.0), ("Of", 200.0), ("6,", 214.0), ("number", 228.0)], PLAIN),
        ([("of complaints", 200.0)], PLAIN),
        ([("ATM", 10.0), ("2,955", 200.0)], PLAIN),
    ]
)
_NO_LINES = _rows([([("Particulars", 10.0), ("2025", 200.0)], PLAIN), (VALUES, PLAIN)])
_RAISED: list[Spec] = [
    (0.0, [("2025", 200.0)], PLAIN),
    (12.0, [("*", 226.0)], PLAIN),  # a footnote mark printed raised, into the row below
    (13.0, VALUES, PLAIN),
]
# numbering with a wide gap after "I.": set aside, a section row
_NUMBERED = [("A.", 10.0), ("I.", 20.0), ("Long heading running past the columns", 60.0)]
_TWO_STYLES = [
    (0.0, [("As at 2025", 200.0)], PLAIN),
    (12.0, _NUMBERED, BOLD),
    (24.0, VALUES, PLAIN),
]
_STAGGERED: list[Spec] = [
    (0.0, [("As at 2025", 200.0)], PLAIN),
    (6.0, [("A.", 10.0), ("I.", 20.0), ("Assets", 60.0)], PLAIN),  # set into the line above
    (24.0, VALUES, PLAIN),
]
_HEADER_BAND: Box = (0.0, -2.0, 300.0, 21.0)  # shading behind lines 0 and 1


@pytest.mark.parametrize(
    ("spec", "rules", "fills", "expected", "text_rule"),
    [
        pytest.param(_YEAR, [_gap(2)], [], 2, 2, id="a drawn line ends the header"),
        pytest.param(
            _ASSETS, [_gap(2)], [], 1, 1, id="a section row after the headings, over a plain line"
        ),
        pytest.param(
            _AS_AT,
            [_gap(1), _gap(2)],
            [_HEADER_BAND],
            2,
            1,
            id="the line where the shading changes, over a higher plain line",
        ),
        pytest.param(
            _ASSETS, [_gap(1), _gap(2)], [], 1, 1, id="with nothing to confirm either, the higher"
        ),
        pytest.param(_AS_AT, [_gap(1), _gap(2)], [], 2, 1, id="a heading's name is no section row"),
        pytest.param(
            _BOLD_PARTICULARS,
            [_gap(1), _gap(2)],
            [],
            2,
            1,
            id="in a table printing two styles, a line under header-styled text only",
        ),
        pytest.param(
            _BORDERED,
            [_gap(1), _gap(2)],
            [],
            2,
            1,
            id="the line under the unit line is the table's top border",
        ),
        pytest.param(
            _HEADERLESS,
            [_gap(1), _gap(2)],
            [],
            1,
            1,
            id="a header not reaching the body's columns: headerless, its unit line kept",
        ),
        pytest.param(
            _SCHEDULE,
            [_gap(4)],
            [],
            2,
            2,
            id="section rows after the column headings open the body, over a row rule",
        ),
        pytest.param(
            _COLUMN_NUMBERS,
            [_gap(1), _gap(2)],
            [],
            2,
            2,
            id="a row of column numbers is header",
        ),
        pytest.param(
            _NUMBERS_IN_WORDS,
            [_gap(2)],
            [],
            2,
            0,
            id="a number inside header words is not a value",
        ),
        pytest.param(_NO_LINES, [], [], 1, 1, id="no line and no section row: the text rule"),
        pytest.param(
            _RAISED,
            [_gap(1), _rule(13.5)],
            [],
            1,
            2,
            id="never between overlapping lines",
        ),
    ],
)
def test_header_extent(
    spec: list[Spec], rules: list[Rule], fills: list[Box], expected: int, text_rule: int
) -> None:
    lines = _lines(spec)
    trace = Trace()
    found = _extent(lines, EDGE, rules, fills, trace)
    assert found == expected, trace
    assert header_rows(lines, EDGE) == text_rule  # what the text rule alone reads


@pytest.mark.parametrize(
    ("spec", "rules", "expected", "text_rule"),
    [
        pytest.param(
            _TWO_STYLES,
            [_gap(1)],
            1,
            1,
            id="in a table of two styles, an unconfirmed line is no exit: the text rule decides",
        ),
        pytest.param(
            [(t, p, None if s == PLAIN else s) for t, p, s in _TWO_STYLES],
            [_gap(1)],
            1,
            1,
            id="a body printing no style read: no font evidence, the line taken",
        ),
        pytest.param(
            [(0.0, [("As at 2025", 200.0)], PLAIN), (6.0, _NUMBERED, PLAIN), (24.0, VALUES, PLAIN)],
            [_rule(7.0)],
            2,
            2,
            id="no line exit between overlapping lines",
        ),
        pytest.param(
            _STAGGERED,
            [],
            2,
            2,
            id="no section exit, nor the text rule's, between overlapping lines",
        ),
    ],
)
def test_header_extent_against_the_text_rule(
    spec: list[Spec], rules: list[Rule], expected: int, text_rule: int
) -> None:
    lines = _lines(spec)
    trace = Trace()
    assert _extent(lines, EDGE, rules, [], trace) == expected, trace
    assert header_rows(lines, EDGE) == text_rule  # the text rule sees past numbering too


_CENTRED = [  # BAJAJ FY24 p318: a section band centred over the columns, ruled and shaded
    (0.0, [("Particulars", 10.0), ("2025", 200.0)], PLAIN),
    (12.0, [("Permanent employees", 170.0)], PLAIN),
    (24.0, VALUES, PLAIN),
]
_TOP_BAND = [  # SUNPHARMA FY25 p192: a heading under the band's top edge, open below
    (0.0, [("Particulars", 10.0)], PLAIN),
    (12.0, [("Outstanding for periods", 170.0)], PLAIN),
    (24.0, VALUES, PLAIN),
]


@pytest.mark.parametrize(
    ("spec", "rules", "fills", "expected"),
    [
        pytest.param(
            _CENTRED,
            [_gap(1), _gap(2)],
            [(0.0, 10.0, 300.0, 21.0)],
            1,
            id="a centred row in a band of its own opens the body",
        ),
        pytest.param(
            _CENTRED, [_gap(2)], [], 2, id="a centred row nothing sets off above stays header"
        ),
        pytest.param(
            _TOP_BAND,
            [_gap(1)],
            [(0.0, 10.0, 300.0, 33.0)],
            2,
            id="a centred heading set off above only stays header",
        ),
    ],
)
def test_header_extent_takes_a_section_band_wherever_it_prints(
    spec: list[Spec], rules: list[Rule], fills: list[Box], expected: int
) -> None:
    trace = Trace()
    assert _extent(_lines(spec), EDGE, rules, fills, trace) == expected, trace


def test_a_table_printing_no_value_has_no_header() -> None:
    lines = _lines(
        _rows([([("Name", 10.0), ("Role", 200.0)], PLAIN), ([("A. Person", 10.0)], PLAIN)])
    )
    assert _extent(lines, EDGE, [_gap(1)]) is None


def test_the_trace_records_the_exit_into_section_rows_and_each_lines_state() -> None:
    trace = Trace()
    _extent(_lines(_SCHEDULE), EDGE, [_gap(4)], [], trace)
    [(kept, verdict)] = trace.tried
    assert (kept.at, kept.into, verdict) == (2, "section", "kept"), trace
    assert trace.states == ["header", "header", "section", "section", "rows"], trace


def test_the_trace_records_a_headerless_table() -> None:
    trace = Trace()
    _extent(_lines(_HEADERLESS), EDGE, [_gap(1), _gap(2)], [], trace)
    assert trace.tried[-1][1] == "headerless" and trace.top == 1, trace
    assert trace.states == ["above", "section", "rows"], trace


def test_past_the_step_cap_the_text_rule_decides(monkeypatch: pytest.MonkeyPatch) -> None:
    lines, rules = _lines(_AS_AT), [_gap(1), _gap(2)]
    assert _extent(lines, EDGE, rules, [_HEADER_BAND]) == 2
    monkeypatch.setattr(states, "TABLE_STATE_STEPS", 0)
    assert _extent(lines, EDGE, rules, [_HEADER_BAND]) == header_rows(lines, EDGE) == 1


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (["(₹ in Crores)"], True),
        (["(₹ in Crores)", "(₹ in Crores)"], True),
        (["₹ in Million"], True),
        (["(₹ in crore)", "2025"], False),
        (["Particulars"], False),
    ],
)
def test_unit_line(texts: list[str], expected: bool) -> None:
    assert unit_line(_line(0, [(t, 200.0 + 80 * i) for i, t in enumerate(texts)])) is expected


@pytest.mark.parametrize(
    ("pieces", "expected"),
    [
        pytest.param(VALUES, True, id="a value in its own phrase"),
        pytest.param(
            [("Grounds", 10.0), ("Of", 200.0), ("6,", 214.0), ("number", 228.0)],
            False,
            id="a number inside words",
        ),
        pytest.param([("Revenue", 10.0), ("-", 200.0), ("-", 260.0)], True, id="dashes only"),
        pytest.param([("2025", 200.0), ("2024", 260.0)], False, id="years"),
    ],
)
def test_value_row(pieces: list[tuple[str, float]], expected: bool) -> None:
    assert value_row(_line(0, pieces), EDGE) is expected


def test_shaded_lines_skip_a_fill_behind_the_whole_table() -> None:
    lines = _lines(_AS_AT)
    behind: Box = (-5.0, -5.0, 400.0, 40.0)
    assert shaded_lines(lines, [behind]) == [False, False, False]
    assert shaded_lines(lines, [behind, _HEADER_BAND]) == [True, True, False]


def test_a_lines_style_is_its_commonest_by_characters() -> None:
    line = _line(0, [("Revenue from operations", 10.0)], BOLD) + _line(0, [("1,000", 200.0)])
    assert line_style(line) == BOLD


def _wall(x: float) -> Rule:
    """A column line drawn at x through the first two lines."""
    return Rule(False, x, -5.0, 30.0)


@pytest.mark.parametrize(
    "rules", [[], [_wall(154)]], ids=["nothing drawn", "a line drawn through it"]
)
def test_a_line_crossing_a_drawn_line_is_no_section_row(rules: list[Rule]) -> None:
    lines = _lines(_rows([([("As on", 120.0), ("As on", 158.0)], PLAIN), (VALUES, PLAIN)]))
    assert Header(Evidence.of(lines, EDGE, rules, [])).section(0) is (not rules)


@pytest.mark.parametrize("rules", [[], [_wall(164)]], ids=["nothing drawn", "a line drawn between"])
def test_the_body_columns_begin_at_a_drawn_line(rules: list[Rule]) -> None:
    lines = _lines(_rows([([("Revenue", 120.0), ("1,000", 166.0)], PLAIN)]))
    assert body_columns(lines, 0, rules) == (166.0 if rules else None)


@pytest.mark.parametrize(
    "rules", [[], [_wall(153)]], ids=["nothing drawn", "a line drawn through it"]
)
def test_a_title_never_crosses_a_drawn_line(rules: list[Rule]) -> None:
    lines = _lines(_rows([([("Notes", 120.0), ("to", 156.0)], PLAIN), (VALUES, PLAIN)]))
    assert (title_in(lines, EDGE, 1, rules) is None) is bool(rules)


_HEADING = [([("Particulars", 10.0), ("2025", 200.0)], BOLD)]
_BODY = [(VALUES, PLAIN)] * 3  # a body printed plain
# a body of figures inside phrases: no value row among them
_WORDY = [([("Grounds", 10.0), ("Of", 200.0), ("6,", 214.0), ("number", 228.0)], PLAIN)] * 3


@pytest.mark.parametrize(
    ("spec", "at", "why", "expected"),
    [
        pytest.param(
            _HEADING + [(VALUES, PLAIN)], 1, "line", None, id="a header reaching the columns"
        ),
        pytest.param(
            [([("Note 5", 10.0)], BOLD), (VALUES, PLAIN)],
            1,
            "line",
            "the header does not reach the body's columns",
            id="a header not reaching the columns",
        ),
        pytest.param(
            [([("Note 5", 10.0)], BOLD), (VALUES, PLAIN)],
            1,
            TEXT_RULE,
            "the header does not reach the body's columns",
            id="the text rule answers to the columns too",
        ),
        pytest.param(
            _HEADING + [(UNIT, BOLD), (VALUES, PLAIN)],
            1,
            "line",
            "the body opens on a unit line",
            id="an exit onto a unit line",
        ),
        pytest.param(
            _HEADING + [(UNIT, BOLD), (VALUES, PLAIN)],
            1,
            TEXT_RULE,
            None,
            id="the text rule, the last resort, may open on a unit line",
        ),
    ],
)
def test_refused(
    spec: list[tuple[list[tuple[str, float]], Style]], at: int, why: str, expected: str | None
) -> None:
    lines = _lines(_rows(spec))
    e = Evidence.of(lines, EDGE, [], [])
    assert (
        refused(Header(e), Exit(at, "rows", 0.0, why), states.first_value(e), _BODY_BOX) == expected
    )


def test_a_refused_split_backs_up_to_the_next() -> None:
    note = [
        ([("Note 5", 10.0)], BOLD),
        ([("Amount", 200.0), ("Total", 290.0)], PLAIN),
        (VALUES, PLAIN),
    ]
    trace = Trace()
    assert _extent(_lines(_rows(note)), EDGE, [_gap(1), _gap(2)], [], trace) == 2, trace
    assert [w for _, w in trace.tried] == [
        "refused: the header does not reach the body's columns",
        "kept",
    ]


@pytest.mark.parametrize(
    ("spec", "rules", "expected", "kept"),
    [
        pytest.param(
            [*_HEADING, ([("10%", 200.0)], BOLD), *_BODY],
            [_gap(2)],
            2,
            1,
            id="a value row printed as a heading stays in the header, at a cost",
        ),
        pytest.param(
            [*_HEADING, ([("10%", 200.0)], BOLD), *_WORDY],
            [_gap(1)],
            1,
            0,
            id="the only value row opens the body, however it prints",
        ),
        pytest.param(
            [*_HEADING, ([("Revenue", 10.0), ("1,000", 200.0)], BOLD), *_BODY],
            [_gap(1)],
            1,
            0,
            id="a labelled value row in bold opens the body",
        ),
        pytest.param(
            [*_HEADING, ([("10%", 200.0)], PLAIN), *_BODY],
            [_gap(1)],
            1,
            0,
            id="an unlabelled value row in the body's style opens the body",
        ),
    ],
)
def test_value_rows_printed_as_headings(
    spec: list[tuple[list[tuple[str, float]], Style]],
    rules: list[Rule],
    expected: int,
    kept: int,
) -> None:
    trace = Trace()
    assert _extent(_lines(_rows(spec)), EDGE, rules, [], trace) == expected, trace
    chosen = next(x for x, w in trace.tried if w == "kept")
    points = sum(n for name, n in TABLE_EXIT_POINTS.items() if name in chosen.why)
    assert chosen.score == points - TABLE_SPLIT_VALUE_COST * kept, trace
    assert (chosen.score < points) is (kept > 0), trace


_WORDS: list[tuple[str, float]] = [("Education", 10.0), ("Kotak Foundation", 200.0)]
_LINE, _SHADE = "a line is drawn above", "the shading stops"
_STYLE, _SECTION = "the header's style stops", "a section row"
_LEADS, _LABEL = "leads to the values", "words from the label column"
_STILL, _CARRY = "still in the header's style", "headings carry on"


@pytest.mark.parametrize(
    ("spec", "rules", "fills", "expected"),
    [
        pytest.param(
            [(_WORDS, PLAIN)], [_gap(1)], [], {_LINE, _STYLE, _LABEL}, id="a row of words"
        ),
        pytest.param([(_WORDS, PLAIN)], [], [], {_STYLE, _LABEL}, id="with no line drawn"),
        pytest.param(
            [(_WORDS, PLAIN)],
            [_gap(1)],
            [(0.0, -2.0, 300.0, 9.0)],
            {_LINE, _SHADE, _STYLE, _LABEL},
            id="with the header shaded",
        ),
        pytest.param(
            [(_WORDS, BOLD), (VALUES, PLAIN)],
            [_gap(1)],
            [],
            {_LINE, _LABEL, _STILL},
            id="a second line of bold headings",
        ),
        pytest.param(
            [([("Kotak Foundation", 200.0)], PLAIN)],
            [_gap(1)],
            [],
            {_LINE, _STYLE},
            id="words starting right of the label column",
        ),
        pytest.param(
            [(VALUES, PLAIN)], [_gap(1)], [], {_LINE, _STYLE, _LEADS, _LABEL}, id="a value row"
        ),
        pytest.param(
            [([("Assets", 10.0)], BOLD), (VALUES, PLAIN)],
            [_gap(1)],
            [],
            {_LINE, _SECTION, _LEADS, _LABEL},
            id="a bold section row leading to the values",
        ),
        pytest.param(
            [([("wrapped heading", 10.0)], PLAIN), (_WORDS, PLAIN)],
            [],
            [],
            {_STYLE, _LABEL},
            id="no section row without a line above it or the headings right over it",
        ),
        pytest.param(
            [([("Education", 10.0)], BOLD), (_WORDS, PLAIN)],
            [_gap(1)],
            [],
            {_LINE, _SECTION, _LABEL},
            id="a bold section row in a table printing no value",
        ),
        pytest.param(
            [([("Overdue", 10.0)], PLAIN), (_WORDS, PLAIN), (VALUES, PLAIN)],
            [_gap(1)],
            [],
            {_LINE, _STYLE, _LABEL},
            id="no section row where more headings lie before the values",
        ),
        pytest.param(
            [([("31.03.2025", 10.0), ("(Unaudited)", 200.0)], PLAIN), (_WORDS, PLAIN)],
            [_gap(1)],
            [],
            {_LINE, _STYLE, _CARRY},
            id="dates and (Unaudited)",
        ),
        pytest.param(
            [([("(i)", 10.0), ("(iii)", 200.0)], PLAIN), (_WORDS, PLAIN)],
            [_gap(1)],
            [],
            {_LINE, _STYLE, _CARRY},
            id="column numbers",
        ),
        pytest.param(
            [([("Particulars", 10.0), ("Amount", 200.0)], PLAIN), (_WORDS, PLAIN)],
            [_gap(1)],
            [],
            {_LINE, _STYLE, _CARRY},
            id="a heading's name",
        ),
        pytest.param(
            [([("(₹ in crore)", 10.0)], PLAIN), (VALUES, PLAIN)],
            [_gap(1)],
            [],
            {_LINE, _STYLE, _LEADS, _CARRY},
            id="a unit line",
        ),
    ],
)
def test_signals(
    spec: list[tuple[list[tuple[str, float]], Style]],
    rules: list[Rule],
    fills: list[Box],
    expected: set[str],
) -> None:
    lines = _lines(_rows([*_HEADING, *spec, (_WORDS, PLAIN), (_WORDS, PLAIN)]))
    e = Evidence.of(lines, EDGE, rules, fills)
    # the body's style, given: a table printing no value has no row to read it from
    e = replace(e, body_style=PLAIN)
    assert set(signals(Header(e), 1, states.first_value(e))) == expected


@pytest.mark.parametrize(
    ("spec", "rules", "fills", "expected"),
    [
        pytest.param(
            [*_HEADING, ([("Education", 10.0)], BOLD), *_WORDY],
            [_gap(1), _gap(2)],
            [(0.0, -2.0, 300.0, 9.0)],
            1,
            id="a section row under the shaded header, above rows of words (Kotak FY26 p242)",
        ),
        pytest.param(
            [*_HEADING, (_WORDS, PLAIN), (_WORDS, PLAIN), *_BODY],
            [_gap(1), _gap(2), _gap(3)],
            [],
            1,
            id="rows of words above the first value (Reliance FY26 p70)",
        ),
        pytest.param(
            [*_HEADING, ([("Employees", 10.0)], BOLD), *_BODY],
            [_gap(1), _gap(2)],
            [(0.0, 10.0, 300.0, 21.0)],
            1,
            id="a shaded section row, though more points to the row below (SBI FY26 p558)",
        ),
        pytest.param(
            [
                ([("31 March 2026", 200.0)], BOLD),
                ([("Notional", 100.0), ("In MTM", 200.0)], BOLD),
                *_BODY,
            ],
            [_gap(1), _gap(2)],
            [(0.0, -2.0, 300.0, 9.0)],
            2,
            id="a second line of bold headings, the shading stopping above it (Bajaj FY26 p236)",
        ),
        pytest.param(
            [*_HEADING, ([("promoter group member(s)", 10.0)], BOLD), *_BODY],
            [_gap(2)],
            [],
            2,
            id="a wrapped heading with no line above it (Infosys FY26 p375)",
        ),
        pytest.param(
            [
                ([("Overdue", 200.0)], PLAIN),
                ([("Intangibles", 10.0), ("Less than", 200.0)], PLAIN),
                *_BODY,
            ],
            [_gap(1), _gap(2)],
            [],
            2,
            id="a line of headings short of the points costs nothing (BEL FY26 p131)",
        ),
        pytest.param(
            [*_HEADING, (_WORDS, PLAIN), (_WORDS, PLAIN), *_WORDY],
            [_gap(1), _gap(2), _gap(3)],
            [],
            1,
            id="a table printing no value row (ICICI FY24 p44)",
        ),
        pytest.param(
            [([("Asset", 10.0), ("Useful life", 200.0)], PLAIN), (_WORDS, PLAIN), *_WORDY],
            [_gap(1), _gap(2)],
            [(0.0, -2.0, 300.0, 9.0)],
            1,
            id="the shading alone confirming the line, in one style (HDFC FY26 p522)",
        ),
        pytest.param(
            [
                ([("Bank", 10.0), ("Amount", 200.0)], PLAIN),
                ([("1-5 years", 200.0)], BOLD),
                ([("10%", 200.0)], BOLD),
                *_BODY,
            ],
            [_gap(3)],
            [],
            3,
            id="the row's label making up for a heading value kept (Reliance FY26 p112)",
        ),
    ],
)
def test_the_points_open_the_body(
    spec: list[tuple[list[tuple[str, float]], Style]],
    rules: list[Rule],
    fills: list[Box],
    expected: int,
) -> None:
    trace = Trace()
    assert _extent(_lines(_rows(spec)), EDGE, rules, fills, trace) == expected, trace


def test_an_earlier_row_with_the_points_costs() -> None:
    lines = _lines(_rows([*_HEADING, ([("Assets", 10.0)], PLAIN), *_BODY]))
    e = Evidence.of(lines, EDGE, [_gap(1), _gap(2)], [(0.0, 10.0, 300.0, 21.0)])
    own = sum(TABLE_EXIT_POINTS[name] for name in signals(Header(e), 2, 2))
    found = {x.at: x.score for x in states.exits(Header(e), 2)}
    assert found.get(2, own - TABLE_EXIT_PASSED_COST) == own - TABLE_EXIT_PASSED_COST, found
    assert found[1] >= TABLE_EXIT_LEAST, found


def test_the_edge_into_the_body_leaves_the_header_state_as_it_was() -> None:
    seen = Evidence.of(_lines(_AS_AT), EDGE, [_gap(2)], [])
    before = deepcopy(seen)
    body = into_body(seen, 2, _BODY_BOX)
    assert seen == before
    assert body.seen.edge == body.columns[0][1] != EDGE, body
    assert (body.start, len(body.columns), body.serials) == (2, 2, False), body
    assert replace(body.seen, edge=EDGE) == seen, "only the label edge moves"


def test_a_carried_header_goes_on_top_of_the_evidence() -> None:
    carried = _lines([(0.0, [("As at 2025", 200.0)], BOLD)])
    seen = Evidence.of(_lines(_rows([(VALUES, PLAIN)] * 3)), EDGE, [], [(0.0, 0.0, 300.0, 9.0)])
    before = deepcopy(seen)
    under = seen.under(carried)
    assert seen == before
    assert under.lines == [*carried, *seen.lines]
    assert (under.styles, under.shaded) == (
        [BOLD, PLAIN, PLAIN, PLAIN],
        [False, True, False, False],
    )
    assert (under.edge, under.rules, under.body_style) == (EDGE, [], PLAIN)


def test_the_search_goes_on_from_the_first_line_in_a_header_of_its_own() -> None:
    lines = _lines(_rows([*_HEADING, ([("Assets", 10.0)], PLAIN), *_BODY]))
    e = Evidence.of(lines, EDGE, [_gap(1), _gap(2)], [(0.0, 10.0, 300.0, 21.0)])
    inside = Header(e, top=1)
    tried = states.splits(inside, 2, 2)
    assert 1 not in {x.at for x in states.exits(inside, 2)}
    assert 1 in {x.at for x in tried[:-1]}, tried
    assert inside.top == 1


_ENDED = ([("ended", 200.0), ("ended", 260.0)], PLAIN)
_TWO = ([("Revenue", 10.0), ("1,000", 200.0), ("2,000", 260.0)], PLAIN)


_FOUR = ([("Revenue", 10.0), *((n, 200.0 + 60 * k) for k, n in enumerate("1234"))], PLAIN)
_WORDED = ([("Tax", 10.0), ("Cost", 200.0), ("Net", 260.0), ("Cost", 320.0), ("9", 380.0)], PLAIN)


@pytest.mark.parametrize(
    ("spec", "values", "refusal"),
    [
        pytest.param([_ENDED], _TWO, True, id="headings side by side over the values"),
        pytest.param(
            [([("Transferred", 200.0)], PLAIN), _ENDED],
            _TWO,
            True,
            id="a heading over one column first",
        ),
        pytest.param(
            [_ENDED, ([("31.12.2025", 195.0), ("31.12.2024", 258.0)], PLAIN)],
            _TWO,
            True,
            id="dates under the headings",
        ),
        pytest.param(
            [_ENDED, ([("10", 200.0), ("20", 260.0)], PLAIN)],
            _TWO,
            True,
            id="numbers under the headings",
        ),
        pytest.param(
            [([("9", 200.0), ("Months", 209.0), ("9", 260.0), ("Months", 269.0)], PLAIN)],
            _TWO,
            True,
            id="headings starting with a number",
        ),
        pytest.param(
            [([("Permanent", 200.0), ("employees", 257.0)], PLAIN)],
            _TWO,
            False,
            id="a section title over both columns",
        ),
        pytest.param(
            [([("Assets", 200.0)], PLAIN)], _TWO, False, id="a section title in one column"
        ),
        pytest.param([_ENDED], _FOUR, False, id="words over half of the columns"),
        pytest.param(
            [([("Low", 200.0), ("Mid", 260.0), ("High", 320.0)], PLAIN)],
            _WORDED,
            False,
            id="words over columns of words",
        ),
        pytest.param(
            [([("Method", 10.0), ("Cost", 200.0), ("Cost", 260.0)], PLAIN)],
            _TWO,
            False,
            id="a labelled row of words",
        ),
        pytest.param([], _TWO, False, id="the values at once"),
    ],
)
def test_a_body_opening_on_column_headings_is_refused(
    spec: list[tuple[list[tuple[str, float]], Style]],
    values: tuple[list[tuple[str, float]], Style],
    refusal: bool,
) -> None:
    head = ([("Year", x) for _, x in values[0][1:]], PLAIN)
    lines = _lines(_rows([head, *spec, values, values, values]))
    e = Evidence.of(lines, EDGE, [], [])
    n0 = len(spec) + 1
    why = refused(Header(e), Exit(1, "rows", 4.0, "points"), n0, _BODY_BOX)
    assert (why == "the body opens on column headings") is refusal, why
    assert refused(Header(e), Exit(1, "rows", 0.0, TEXT_RULE), n0, _BODY_BOX) is None


def test_the_search_backs_up_from_a_body_opening_on_column_headings() -> None:
    unit = ([("ff in Crs", 246.0)], BOLD)
    over = ([("Preceding", 176.0), ("Twelve", 260.0)], PLAIN)
    trace = Trace()
    lines = _lines(_rows([unit, over, _ENDED, _TWO, _TWO, _TWO]))
    assert _extent(lines, EDGE, [_gap(1)], [], trace) == 3, trace
    assert trace.tried[0][1] == "refused: the body opens on column headings", trace


def test_a_section_title_over_the_only_figure_column_is_no_heading() -> None:
    title = ([("Assets", 200.0)], PLAIN)
    values = (VALUES, PLAIN)
    lines = _lines(_rows([([("Year", 200.0)], PLAIN), title, values, values, values]))
    header = Header(Evidence.of(lines, EDGE, [], []))
    assert refused(header, Exit(1, "section", 4.0, "points"), 2, _BODY_BOX) is None
