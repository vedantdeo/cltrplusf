"""`scripts/gold_grids.py`: which tables are picked to label, how picks join the gold file, the
PDF's words in printed lines for a draft, and a gold grid as HTML for review."""

from __future__ import annotations

from collections import Counter

import pytest
from gold import Gold
from gold_grids import (
    Candidate,
    above_lines,
    box_lines,
    choose,
    gold_html,
    merged,
    pick,
    printed_lines,
)

from cltrplusf.tables.model import Grid, GridCell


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
