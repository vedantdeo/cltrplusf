"""`scripts/gold_grids.py`: which tables are picked to label, how picks join the gold file, the
PDF's words in printed lines for a draft, a gold grid as HTML for review, and scores read from
inputs kept per set."""

from __future__ import annotations

import io
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pytest
from gold import Chain, Gold, Key, Outside, Score
from gold_grids import (
    Candidate,
    above_lines,
    box_lines,
    choose,
    gold_html,
    left_alone,
    merged,
    pick,
    printed_lines,
    report,
)
from samples import Inputs

from cltrplusf.geometry import Box
from cltrplusf.tables.model import Grid, GridCell, Note
from cltrplusf.tables.states import Given
from cltrplusf.testing import printed_pdf


def _pool() -> list[Candidate]:
    out: list[Candidate] = []
    for company, n in (("AAA", 6), ("BBB", 6), ("CCC", 2)):
        for i in range(n):
            kind = ("spanning header", "totals", "text", "figures")[i % 4]
            out.append(Candidate((f"{company}-FY25.pdf", i + 1, 0), company, kind))
    return out


@pytest.mark.parametrize(
    ("quota", "per_company"),
    [
        pytest.param(6, {"AAA": 2, "BBB": 2, "CCC": 2}, id="an even share"),
        pytest.param(
            7, {"AAA": 3, "BBB": 2, "CCC": 2}, id="the first companies take the remainder"
        ),
        pytest.param(
            12, {"AAA": 4, "BBB": 4, "CCC": 2}, id="a company with fewer gives what it has"
        ),
    ],
)
def test_choose_spreads_the_quota_over_companies(quota: int, per_company: dict[str, int]) -> None:
    picked = choose(_pool(), quota)
    assert Counter(name.split("-")[0] for name, _, _ in picked) == per_company, picked
    assert picked == sorted(picked)


def test_choose_takes_each_kind_before_a_second_of_any() -> None:
    picked = set(choose(_pool(), 9))
    kinds = Counter(c.kind for c in _pool() if c.key in picked and c.company == "AAA")
    assert kinds == {"totals": 1, "spanning header": 1, "figures": 1}, kinds


def test_choose_is_the_same_every_time() -> None:
    assert choose(_pool(), 7) == choose(_pool(), 7)


def test_merged_adds_new_tables_unlabelled_and_leaves_labelled_ones() -> None:
    labelled = Gold("a.pdf", 1, 0, "tune", Grid((GridCell(0, 0, "x"),), 1))
    got = merged([labelled], [("a.pdf", 1, 0), ("b.pdf", 2, 0)], "holdout")
    assert got == [labelled, Gold("b.pdf", 2, 0, "holdout", Grid((), 0))]


def test_printed_lines_group_words_by_line_left_to_right() -> None:
    words = [
        ("2025", (200.0, 10.0, 220.0, 18.0)),
        ("Particulars", (50.0, 10.5, 100.0, 18.5)),
        ("Revenue", (50.0, 30.0, 90.0, 38.0)),
        ("1,000", (195.0, 30.2, 220.0, 38.2)),
    ]
    assert printed_lines(words) == ["Particulars@50  2025@200", "Revenue@50  1,000@195"]


def test_gold_html_merges_spans_and_marks_header_rows() -> None:
    gold = Gold(
        "a.pdf",
        1,
        0,
        "tune",
        Grid(
            (
                GridCell(0, 0, ""),
                GridCell(0, 1, "2025", cols=2),
                GridCell(1, 0, "Cash"),
                GridCell(1, 1, "1"),
                GridCell(1, 2, "2"),
            ),
            1,
        ),
    )
    assert gold_html(gold) == (
        '<table><tr><th></th><th colspan="2">2025</th></tr>'
        "<tr><td>Cash</td><td>1</td><td>2</td></tr></table>"
    )


def test_pick_takes_the_results_share_from_results_first() -> None:
    pool = [
        *_pool(),
        *(Candidate((f"results/AAA-2025-0{i}-30.pdf", 2, 0), "AAA", "totals") for i in range(1, 4)),
    ]
    picked = pick(pool, 6, 2)
    assert sum(name.startswith("results/") for name, _, _ in picked) == 2, picked
    assert len(picked) == 6 and picked == sorted(picked)


def test_above_lines_take_every_line_up_to_the_table_above_at_any_width() -> None:
    box = (65.0, 92.0, 550.0, 196.0)
    words = [
        ("Earlier", (46.0, 10.0, 80.0, 18.0)),  # above the table above: out
        ("(All", (46.0, 56.0, 60.0, 64.0)),  # left of the table's box: in
        ("amounts", (62.0, 56.0, 100.0, 64.0)),
        ("The", (65.0, 81.0, 80.0, 89.0)),
        ("Year", (456.0, 100.0, 476.0, 108.0)),  # inside the box: out
    ]
    assert above_lines(words, box, top=40.0) == ["(All@46  amounts@62", "The@65"]


def test_a_word_straddling_the_box_top_is_above_and_one_beside_the_box_is_marked() -> None:
    box = (65.0, 92.0, 520.0, 196.0)
    words = [
        ("(₹", (519.0, 84.0, 530.0, 93.0)),  # middle above the top, right of the box
        ("crore)", (532.0, 84.0, 545.0, 93.0)),
        ("Total", (70.0, 150.0, 90.0, 158.0)),
        ("5", (540.0, 150.0, 545.0, 158.0)),  # beside the box
    ]
    assert above_lines(words, box, top=40.0) == ["(₹@519  crore)@532"]
    assert box_lines(words, box) == ["Total@70  5†@540"]


def test_gold_html_states_the_unit_above_the_grid() -> None:
    gold = Gold("a.pdf", 1, 0, "tune", Grid((GridCell(0, 0, "Cash"),), 0, "(₹ in crore)"))
    assert gold_html(gold).startswith("<p>Unit: (₹ in crore)</p><table>")


def test_kept_inputs_read_pdfs_once_and_again_only_when_the_tables_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import table_eval as te
    from samples import Inputs

    read: list[tuple[str, set[int] | None]] = []

    def inputs_on(name: str, pages: set[int] | None = None) -> Iterator[Inputs]:
        read.append((name, pages))
        for page in sorted(pages or ()):
            yield Inputs((name, page, 0), (0.0, 0.0, 1.0, 1.0), (), (), (), False)

    monkeypatch.setattr(te, "RUNS", tmp_path)
    monkeypatch.setattr(te, "inputs_on", inputs_on)
    keys = [("a.pdf", 1, 0), ("a.pdf", 2, 0), ("b.pdf", 5, 0)]
    first = te.kept_inputs("gold-verify", b"one", keys)
    again = te.kept_inputs("gold-verify", b"one", keys)
    assert [i.key for i in first] == keys and again == first
    assert read == [("a.pdf", {1, 2}), ("b.pdf", {5})], read  # once per PDF, then kept
    te.kept_inputs("gold-verify", b"two", keys[:1])
    assert read[-1] == ("a.pdf", {1}), read
    assert len(list(tmp_path.glob("inputs-gold-verify-*"))) == 1  # the old one swept


def test_scores_read_each_set_from_its_kept_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    import gold_grids
    import table_eval as te

    from cltrplusf.tables.model import Table

    golds = [
        Gold("a.pdf", 1, 0, "tune", Grid((GridCell(0, 0, "Revenue"),), 0)),
        Gold("b.pdf", 3, 0, "holdout", Grid((GridCell(0, 0, "Revenue"),), 0)),
        Gold("c.pdf", 4, 0, "tune", Grid((), 0)),  # not yet labelled
    ]
    asked: list[tuple[str, list[tuple[str, int, int]]]] = []

    def kept_inputs(sample: str, body: bytes, keys: list[tuple[str, int, int]]) -> list[object]:
        asked.append((sample, keys))
        return [type("I", (), {"key": k})() for k in keys if k[0] == "a.pdf"]

    monkeypatch.setattr(gold_grids, "read_gold", lambda: golds)
    monkeypatch.setattr(gold_grids, "read_chains", lambda: [])
    monkeypatch.setattr(te, "kept_inputs", kept_inputs)
    monkeypatch.setattr(te, "read", lambda i, given=None: [cast(Table, "read")])
    monkeypatch.setattr(gold_grids.render, "grid", lambda t: Grid((GridCell(0, 0, "Revenue"),), 0))
    found = gold_grids.scores()
    assert asked == [("gold-holdout", [("b.pdf", 3, 0)]), ("gold-verify", [("a.pdf", 1, 0)])]
    assert [s.adjusted for s in found["tune"]] == [1.0]
    assert [s.adjusted for s in found["holdout"]] == [0.0]  # no inputs kept: scored as unread


def test_a_holdout_table_from_a_training_report_is_read_from_its_own_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import gold_grids

    monkeypatch.setattr(gold_grids, "_listed", lambda: {"annual/P-FY24.pdf": "verify"})
    kept = Gold("annual/P-FY24.pdf", 265, 3, "holdout", Grid((), 0))
    unlisted = Gold("annual/Q-FY26.pdf", 1, 0, "holdout", Grid((), 0))
    assert (gold_grids._set_of(kept), gold_grids._set_of(unlisted)) == ("verify", "holdout")


def test_a_continued_table_keeps_inputs_for_every_box_and_is_read_over_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import gold_grids
    import table_eval as te

    from cltrplusf.tables.model import Table

    gold = Gold("a.pdf", 1, 2, "tune", Grid((GridCell(0, 0, "x"),), 0), continued=((2, 0),))
    asked: list[list[tuple[str, int, int]]] = []

    def kept_inputs(sample: str, body: bytes, keys: list[tuple[str, int, int]]) -> list[object]:
        asked.append(keys)
        return [type("I", (), {"key": k})() for k in keys]

    monkeypatch.setattr(gold_grids, "read_gold", lambda: [gold])
    monkeypatch.setattr(gold_grids, "read_chains", lambda: [])
    monkeypatch.setattr(te, "kept_inputs", kept_inputs)
    chained: list[list[object]] = []

    def read_chain(inputs: list[Inputs], given: object = None) -> list[list[Table]]:
        chained.append([i.key for i in inputs])
        return [[cast(Table, tuple(i.key for i in inputs))] for _ in inputs]

    monkeypatch.setattr(te, "read", lambda i, given=None: [cast(Table, cast(Inputs, i).key)])
    monkeypatch.setattr(te, "read_chain", read_chain)
    monkeypatch.setattr(
        gold_grids.render,
        "grid",
        lambda t: Grid((GridCell(0, 0, "x" if t == gold.keys else "other"),), 0),
    )
    found = gold_grids.scored()
    assert asked == [[("a.pdf", 1, 2), ("a.pdf", 2, 0)]]
    assert chained == [list(gold.keys)], chained
    assert list(found) == [gold.key]
    assert found[gold.key][1].adjusted == 1.0, found


def test_a_gold_table_below_another_in_its_box_is_scored_on_its_own_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import gold_grids
    import table_eval as te

    from cltrplusf.tables.model import Table

    golds = [Gold("a.pdf", 1, k, "tune", Grid((GridCell(0, 0, f"t{k}"),), 0)) for k in (0, 1)]
    box = Inputs(golds[0].key, (0, 0, 1, 1), (), (), (), False)
    monkeypatch.setattr(gold_grids, "read_gold", lambda: golds)
    monkeypatch.setattr(gold_grids, "read_chains", lambda: [])
    monkeypatch.setattr(te, "kept_inputs", lambda sample, body, keys: [box])
    monkeypatch.setattr(te, "read", lambda i, given=None: [cast(Table, "t0"), cast(Table, "t1")])
    monkeypatch.setattr(gold_grids.render, "grid", lambda t: Grid((GridCell(0, 0, t),), 0))
    assert [s.adjusted for _, s in gold_grids.scored().values()] == [1.0, 1.0]


def test_a_later_box_of_a_continued_table_is_not_picked_again() -> None:
    import gold_grids

    gold = Gold("a.pdf", 1, 2, "tune", Grid((), 0), continued=((2, 0),))
    assert gold_grids.merged([gold], [("a.pdf", 2, 0)], "tune") == [gold]


def test_a_chains_tables_are_read_in_one_go_in_order_and_averaged(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import gold_grids
    import table_eval as te

    from cltrplusf.tables.model import Table

    keys = [("a.pdf", 2, 0), ("a.pdf", 2, 1), ("a.pdf", 5, 0)]
    golds = [Gold(*k, "tune", Grid((GridCell(0, 0, "Revenue"),), 0)) for k in keys]
    chains = [Chain("tune", (keys[0], keys[1]))]
    inputs = {k: type("I", (), {"key": k})() for k in keys}
    calls: list[list[tuple[str, int, int]]] = []

    def read_chain(found: list[object]) -> list[list[Table]]:
        calls.append([cast(Inputs, i).key for i in found])
        return [[cast(Table, ("chain", cast(Inputs, i).key))] for i in found]

    def read(i: object, given: object = None) -> list[Table]:
        calls.append([cast(Inputs, i).key])
        return [cast(Table, ("alone", cast(Inputs, i).key))]

    def grid(t: object) -> Grid:  # the first chained table read right, the second wrong
        text = "Revenue" if t in (("chain", keys[0]), ("alone", keys[2])) else "Other"
        return Grid((GridCell(0, 0, text),), 0)

    monkeypatch.setattr(gold_grids, "read_gold", lambda: golds)
    monkeypatch.setattr(gold_grids, "read_chains", lambda: chains)
    monkeypatch.setattr(te, "kept_inputs", lambda sample, body, ks: [inputs[k] for k in ks])
    monkeypatch.setattr(te, "read_chain", read_chain)
    monkeypatch.setattr(te, "read", read)
    monkeypatch.setattr(gold_grids.render, "grid", grid)
    found = gold_grids.scored()
    assert calls == [[keys[0], keys[1]], [keys[2]]], calls  # the chain in one call, in order
    top, below, alone = (found[k][1].adjusted for k in keys)
    assert top == alone == 1.0 and below < 1.0, found
    chained = gold_grids.chain_scores(found)
    assert chained == {"tune": [((top + below) / 2, 2)]}, chained  # the plain average
    gold_grids.report(gold_grids.scores(found), chained)
    out = capsys.readouterr().out
    assert f"adjusted {(top + below) / 2:.3f}  (1 chains, 2 tables)" in out, out


def test_read_chain_hands_the_reader_each_tables_inputs_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import table_eval as te

    from cltrplusf.tables.read import TableArgs

    given: list[list[TableArgs]] = []
    monkeypatch.setattr(te, "chain_read", lambda tables: given.append(list(tables)) or ["t", "b"])
    top = Inputs(("a.pdf", 2, 0), (1.0, 2.0, 3.0, 4.0), (), (), (), False)
    below = Inputs(("a.pdf", 2, 1), (1.0, 9.0, 3.0, 12.0), (), (), (), True)
    assert te.read_chain([top, below]) == ["t", "b"]
    [[a, b]] = given
    assert (a.page, a.box, b.box, b.prior_in_brackets) == (2, top.box, below.box, True), given


def test_gold_html_shows_the_title_raised_marks_and_notes() -> None:
    cells = (GridCell(0, 0, "R&D<sup>(1)</sup>"),)
    grid = Grid(cells, 0, title="16 P&L", notes=(Note("(1)", "Net < gross"),))
    shown = gold_html(Gold("a.pdf", 1, 0, "tune", grid))
    assert shown == (
        "<p>Title: 16 P&amp;L</p><table><tr><td>R&amp;D<sup>(1)</sup></td></tr></table>"
        "<p>(1) Net &lt; gross</p>"
    ), shown


def test_report_averages_titles_and_notes_over_the_tables_stating_them(
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = [Score(1, 1, 1, title=0.5, notes=0.25), Score(1, 1, 1, title=1.0), Score(1, 1, 1)]
    report({"tune": found})
    printed = capsys.readouterr().out
    assert printed.endswith("(3); title 0.750 (2); notes 0.250 (1)\n"), printed


@pytest.mark.parametrize(
    ("read", "alone"),
    [
        pytest.param(None, True, id="no table read"),
        pytest.param(Grid((), 0), True, id="a table with no cells"),
        pytest.param(Grid((GridCell(0, 0, "Partner"),), 0), False, id="names read as a table"),
    ],
)
def test_left_alone_is_a_box_read_as_no_table(
    monkeypatch: pytest.MonkeyPatch, read: Grid | None, alone: bool
) -> None:
    import gold_grids as gg

    signed = Gold("a.pdf", 9, 1, "tune", Grid((), 0))
    inputs = Inputs(signed.key, (0, 0, 1, 1), (), (), (), False)
    monkeypatch.setattr(gg, "read_no_tables", lambda: [signed])
    monkeypatch.setattr(gg, "_set_of", lambda gold: "verify")
    monkeypatch.setattr(gg.te, "use", lambda name: None)
    monkeypatch.setattr(gg.te, "kept_inputs", lambda sample, body, keys: [inputs])
    monkeypatch.setattr(gg.te, "read", lambda i: [] if read is None else [read])
    monkeypatch.setattr(gg.render, "grid", lambda table: table)
    assert left_alone() == {"tune": [alone]}


def test_report_counts_the_boxes_left_alone_apart(capsys: pytest.CaptureFixture[str]) -> None:
    report({"tune": [Score(1, 1, 1)]}, empty={"tune": [True, False]})
    printed = capsys.readouterr().out.splitlines()
    assert "adjusted 1.000  (1)" in printed[0], printed
    assert printed[1].split() == ["no", "table", "tune", "left", "alone", "1/2"], printed


def test_what_prints_outside_the_box_is_scored_apart_from_the_reading(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import gold_grids
    import table_eval as te

    from cltrplusf.tables.model import Table

    cells = (GridCell(0, 0, "x"),)
    said = Grid(cells, 0, "(₹ in crore)", "Investments")
    golds = [
        Gold("a.pdf", 1, 0, "tune", said, outside=Outside(1, 1)),
        Gold("a.pdf", 2, 0, "tune", said),  # printed in its box, so never handed over
        Gold("a.pdf", 3, 0, "tune", said, outside=Outside(3, 3)),  # chained
    ]
    monkeypatch.setattr(gold_grids, "read_gold", lambda: golds)
    monkeypatch.setattr(gold_grids, "read_chains", lambda: [Chain("tune", (golds[2].key,))])
    monkeypatch.setattr(
        te, "kept_inputs", lambda s, b, keys: [type("I", (), {"key": k})() for k in keys]
    )

    def read(i: Inputs, given: Given | None = None) -> list[Table]:
        return [cast(Table, given or Given())]

    def read_chain(
        inputs: list[Inputs], given: dict[Key, Given] | None = None
    ) -> list[list[Table]]:
        return [read(i, (given or {}).get(i.key)) for i in inputs]

    monkeypatch.setattr(te, "read", read)
    monkeypatch.setattr(te, "read_chain", read_chain)
    monkeypatch.setattr(
        gold_grids.render,
        "grid",
        lambda t: Grid(cells, 0, cast(Given, t).unit, cast(Given, t).title),
    )
    found = [s for _, s in gold_grids.scored().values()]
    assert [(s.unit, s.unit_given) for s in found] == [(0.0, 1.0), (0.0, 0.0), (0.0, 1.0)]
    assert [(s.title, s.title_given) for s in found] == [(0.0, 1.0), (0.0, 0.0), (0.0, 1.0)]
    gold_grids.report({"tune": found})
    printed = capsys.readouterr().out
    assert "unit read 0/3, 2 with outside given" in printed, printed
    assert "title 0.000 (3), 0.667 with outside given" in printed, printed


def test_a_sideways_pages_picture_is_upright(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gold_grids
    import table_eval as te
    from PIL import Image

    turned = [(300.0 + 10 * i, 60.0, "Revenue from operations and other income") for i in range(30)]
    printed_pdf(tmp_path / "s.pdf", [], turned=turned)
    monkeypatch.setattr(te, "VERIFY", tmp_path)
    png = gold_grids._page_png("s.pdf", 1, (0.0, 0.0, 792.0, 606.0), 0.0)
    assert Image.open(io.BytesIO(png)).size == (792 * gold_grids.SCALE, 612 * gold_grids.SCALE)


def _word(text: str, x: float, y: float) -> tuple[str, tuple[float, float, float, float], bool]:
    return (text, (x, y, x + 20.0, y + 8.0), True)


_PAGE_WORDS = (_word("Upper", 10, 10), _word("Lower", 10, 50))  # two tables, one Docling box


@pytest.mark.parametrize(
    ("gold", "found", "lines"),
    [
        pytest.param(
            Gold("a.pdf", 1, 0, "tune", Grid((), 0)),
            [("a.pdf", 1, 0)],
            ("Upper", "Lower"),
            id="Docling's box when the gold has none",
        ),
        pytest.param(
            Gold("a.pdf", 1, 0, "tune", Grid((), 0), box=(0.0, 0.0, 100.0, 30.0)),
            [("a.pdf", 1, 0)],
            ("Upper",),
            id="the gold's own box over Docling's",
        ),
        pytest.param(
            Gold("a.pdf", 1, 1, "tune", Grid((), 0), box=(0.0, 40.0, 100.0, 70.0)),
            [("a.pdf", 1, 0)],
            ("Lower",),
            id="its own box, read from the page's words though Docling drew none for it",
        ),
        pytest.param(
            Gold("a.pdf", 1, 1, "tune", Grid((), 0)),
            [("a.pdf", 1, 0)],
            None,
            id="no box of its own and none from Docling",
        ),
        pytest.param(
            Gold("a.pdf", 1, 0, "tune", Grid((), 0), continued=((2, 0),), box=(0, 0, 100, 30)),
            [("a.pdf", 1, 0)],
            None,
            id="a later box with no inputs, though the first has its own",
        ),
        pytest.param(
            Gold("a.pdf", 1, 0, "tune", Grid((), 0), continued=((2, 0),), box=(0, 0, 100, 30)),
            [("a.pdf", 1, 0), ("a.pdf", 2, 0)],
            ("Upper", "Upper", "Lower"),
            id="its own box on its first page only, Docling's on the next",
        ),
    ],
)
def test_printed_for_reads_the_gold_box_where_it_has_one(
    gold: Gold, found: list[Key], lines: tuple[str, ...] | None
) -> None:
    import gold_grids

    inputs = {k: Inputs(k, (0.0, 0.0, 100.0, 100.0), (), _PAGE_WORDS, (), False) for k in found}
    printed = gold_grids.printed_for(gold, inputs, {})
    assert (printed.lines if printed else None) == lines, printed


@pytest.mark.parametrize(
    ("box", "asked"),
    [
        pytest.param(None, [("a.pdf", 1, 1)], id="its own key"),
        pytest.param(
            (0.0, 0.0, 1.0, 1.0),
            [("a.pdf", 1, -1), ("a.pdf", 1, 1)],
            id="with a box of its own, every table on its page too",
        ),
    ],
)
def test_kept_gold_inputs_ask_for_the_page_of_a_gold_box(
    monkeypatch: pytest.MonkeyPatch, box: tuple[float, float, float, float] | None, asked: list[Key]
) -> None:
    import gold_grids
    import table_eval as te

    got: list[list[Key]] = []
    monkeypatch.setattr(te, "use", lambda name: None)
    monkeypatch.setattr(te, "kept_inputs", lambda s, b, keys: got.append(keys) or [])
    monkeypatch.setattr(gold_grids, "_set_of", lambda g: "verify")
    gold_grids.kept_gold_inputs(
        [Gold("a.pdf", 1, 1, "tune", Grid((GridCell(0, 0, "x"),), 0), box=box)]
    )
    assert got == [asked], got


@pytest.mark.parametrize(
    ("box", "found"),
    [
        pytest.param(None, [], id="a table Docling boxed with the one below, its words allowed"),
        pytest.param(
            (0.0, 40.0, 100.0, 70.0),
            [(("a.pdf", 1, 0), "words")],
            id="but not once the one below has a box of its own",
        ),
    ],
)
def test_a_tables_own_box_ends_its_words_being_allowed_in_the_box_above(
    monkeypatch: pytest.MonkeyPatch,
    box: tuple[float, float, float, float] | None,
    found: list[tuple[Key, str]],
) -> None:
    import gold_grids

    upper = Gold("a.pdf", 1, 0, "tune", Grid((GridCell(0, 0, "Upper"),), 0))
    lower = Gold("a.pdf", 1, 1, "tune", Grid((GridCell(0, 0, "Lower"),), 0), box=box)
    docling = {upper.key: Inputs(upper.key, (0.0, 0.0, 100.0, 100.0), (), _PAGE_WORDS, (), False)}
    monkeypatch.setattr(gold_grids, "read_gold", lambda: [upper, lower])
    monkeypatch.setattr(gold_grids, "kept_gold_inputs", lambda golds: docling)
    monkeypatch.setattr(gold_grids, "_outside_pages", lambda golds: {})
    findings = [f for f in gold_grids.checked() if f.key[0] == "a.pdf" and f.check != "box"]
    assert [(f.key, f.check) for f in findings] == found, findings


# A PDF whose first sheet is a double page: the copy's pages 1 and 2 print page 1, its 3 page 2.
_CUT = {1: 1, 2: 1, 3: 2}


def _copy_words(path: Path, pages: list[int]) -> dict[int, list[tuple[str, Box, bool]]]:
    return {c: [(f"copy{c}", (0.0, 0.0, 9.0, 9.0), False)] for c in pages}


@pytest.mark.parametrize(
    ("printed", "page", "text"),
    [
        pytest.param({}, 2, "copy2", id="nothing cut, the copy's pages the PDF's"),
        pytest.param(_CUT, 1, "copy1 copy2", id="a double page, both its halves"),
        pytest.param(_CUT, 2, "copy3", id="a page after a double page, not the one numbered so"),
        pytest.param({4: 2}, 2, "copy2 copy4", id="a page with an upright twin, itself too"),
    ],
)
def test_a_title_outside_the_box_is_looked_for_on_the_pages_printing_its_page(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, printed: dict[int, int], page: int, text: str
) -> None:
    import gold_grids

    monkeypatch.setattr(gold_grids.te, "RUNS", tmp_path)
    monkeypatch.setattr(gold_grids, "printed_pages", lambda path: printed)
    monkeypatch.setattr(gold_grids, "read_words", _copy_words)
    gold = Gold("a.pdf", page, 0, "tune", Grid((GridCell(0, 0, "x"),), 0), outside=Outside(page))
    got = gold_grids._outside_pages([gold])
    assert got == {"a.pdf": {page: text}}, got


def test_a_tables_box_is_on_its_half_of_a_double_page_below_that_halfs_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import gold_grids

    def on(k: int, copy_page: int, top: float, foot: float) -> Inputs:
        return Inputs(("a.pdf", 1, k), (0.0, top, 9.0, foot), (), (), (), False, read_on=copy_page)

    found = [on(0, 1, 50.0, 80.0), on(1, 2, 10.0, 30.0), on(2, 2, 90.0, 120.0)]
    monkeypatch.setattr(gold_grids.te, "inputs_on", lambda name, pages: iter(found))
    got = gold_grids._box("a.pdf", 1, 2)
    assert got == (2, (0.0, 90.0, 9.0, 120.0), 30.0), got


def test_a_draft_shows_and_lists_the_half_its_table_prints_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import gold_grids

    shown: list[int] = []

    def png(name: str, page: int, box: Box, top: float) -> bytes:
        shown.append(page)
        return b""

    monkeypatch.setattr(gold_grids, "DRAFTS", tmp_path)
    monkeypatch.setattr(gold_grids, "read_gold", lambda: [])
    monkeypatch.setattr(gold_grids, "_box", lambda n, p, k: (3, (0.0, 0.0, 9.0, 9.0), 0.0))
    monkeypatch.setattr(gold_grids, "_page_png", png)
    monkeypatch.setattr(gold_grids, "read_words", _copy_words)
    gold_grids.draft("a.pdf:2:0")
    text = (tmp_path / "a-p2-t0.txt").read_text()
    assert shown == [3] and "copy3" in text, (shown, text)
