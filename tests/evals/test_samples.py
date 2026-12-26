"""`tables.samples`: per-table eval records, samples of the worst tables, fast-run deltas, and a
full run against the one before."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from samples import (
    COUNTS,
    Delta,
    Record,
    compare,
    failures,
    latest_run,
    read_run,
    read_sample,
    run_deltas,
    runs_of,
    stale,
    worst,
    write_run,
    write_sample,
)


def _record(name: str, page: int, table: int, **counts: int) -> Record:
    out: Record = {"name": name, "page": page, "table": table, "kind": "figures"}
    out.update({k: counts.get(k.replace(" ", "_"), 0) for k in COUNTS})
    return out


@pytest.mark.parametrize(
    ("metric", "counts", "expected"),
    [
        ("mixed-figures", {"values": 9, "mixed_figures": 3, "mixed_words": 1}, 3),
        ("mixed-words", {"values": 9, "mixed_figures": 3, "mixed_words": 1}, 1),
        ("piled", {"columns": 4, "piled": 2, "headless": 1}, 2),
        ("headless", {"columns": 4, "piled": 2, "headless": 1}, 1),
        ("disagree", {"disagree": 1}, 1),
        ("grid", {"words": 10, "grid_lost": 2}, 2),
        ("totals", {"tested": 5, "ok": 2}, 3),
        ("words", {"words": 10, "words_lost": 1}, 1),
        ("signs", {"signs": 10, "signs_lost": 2}, 2),
        ("numbers", {"printed": 10, "lost": 0}, 0),
    ],
)
def test_failures(metric: str, counts: dict[str, int], expected: int) -> None:
    assert failures(_record("a.pdf", 1, 0, **counts), metric) == expected


def test_worst_takes_the_most_failing_ties_in_key_order_and_sorts_by_key() -> None:
    records = [
        _record("b.pdf", 1, 0, piled=2),
        _record("a.pdf", 9, 0, piled=5),
        _record("a.pdf", 2, 1, piled=2),
        _record("c.pdf", 1, 0, piled=0),
    ]
    assert worst(records, "piled", 2) == [("a.pdf", 2, 1), ("a.pdf", 9, 0)]
    assert ("c.pdf", 1, 0) not in worst(records, "piled", 10), "a table failing nothing is out"


def test_a_full_run_is_kept_in_key_order_under_its_fingerprint(tmp_path: Path) -> None:
    path = tmp_path / "tables-verify-1.jsonl"
    write_run(path, "abc", [_record("b.pdf", 1, 0, headless=1), _record("a.pdf", 3, 0)])
    lines = path.read_text().splitlines()
    assert json.loads(lines[0]) == {"fingerprint": "abc"}
    assert [json.loads(line)["name"] for line in lines[1:]] == ["a.pdf", "b.pdf"]
    assert json.loads(lines[1])["kind"] == "figures"
    fingerprint, records = read_run(path)
    assert fingerprint == "abc" and records[("b.pdf", 1, 0)]["headless"] == 1


def test_the_latest_run_and_a_stale_one_are_found_per_set(tmp_path: Path) -> None:
    write_run(tmp_path / "tables-verify-20261128-1000.jsonl", "old", [])
    write_run(tmp_path / "tables-verify-20261128-1100.jsonl", "new", [])
    write_run(tmp_path / "tables-holdout-20261128-0900.jsonl", "old", [])
    assert latest_run(tmp_path, "verify") == tmp_path / "tables-verify-20261128-1100.jsonl"
    assert latest_run(tmp_path, "other") is None
    assert [p.name for p in runs_of(tmp_path, "verify")] == [
        "tables-verify-20261128-1000.jsonl",
        "tables-verify-20261128-1100.jsonl",
    ]
    assert stale(tmp_path, ("verify", "holdout", "other"), "new") == ["holdout", "other"]


def test_a_sample_is_written_sorted_once_each(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    write_sample(path, "verify", "run.jsonl", "mixed", [("b.pdf", 2, 0), ("a.pdf", 1, -1)] * 2)
    body = json.loads(path.read_text())
    assert (body["set"], body["source"], body["metric"]) == ("verify", "run.jsonl", "mixed")
    assert read_sample(path) == [("a.pdf", 1, -1), ("b.pdf", 2, 0)]


def test_compare_reports_each_moved_metric_of_each_sampled_table() -> None:
    key, new = ("a.pdf", 1, 0), ("n.pdf", 1, 0)
    before = {key: _record(*key, mixed_words=3, tested=2, ok=2)}
    after = {
        key: _record(*key, mixed_words=1, tested=2, ok=1),
        new: _record(*new, words=4, words_lost=1),
    }
    assert compare(before, after, [key, new]) == [
        Delta(key, "mixed-words", 3, 1),
        Delta(key, "totals", 0, 1),
        Delta(new, "words", 0, 1),
    ]


def test_a_full_run_against_the_one_before() -> None:
    same, gone, new = ("a.pdf", 1, 0), ("g.pdf", 1, 0), ("n.pdf", 1, 0)
    flip, better = ("f.pdf", 1, 0), ("b.pdf", 1, 0)
    before = {
        same: _record(*same, piled=1, headless=0),
        flip: _record(*flip),
        better: _record(*better, piled=4),
        gone: _record(*gone, piled=7),
    }
    for r in before.values():
        del r["mixed figures"]  # an older run that counted no mixed figures
    del before[same]["kind"]  # nor recorded kinds, for some of its tables
    after = {
        same: _record(*same, piled=1, headless=2, mixed_figures=5),
        flip: {**_record(*flip), "kind": "text"},
        better: _record(*better, piled=1),
        new: _record(*new, piled=9),
    }
    d = run_deltas(before, after)
    assert d.worse == [Delta(same, "headless", 0, 2)], "a metric new to this run is no regression"
    assert d.better == 1, d
    assert d.totals["piled"] == (12, 11), "totals over every table each run read"
    assert d.totals["mixed-figures"] == (None, 5), "a metric the older run lacks has no before"
    assert d.flips == [(flip, "figures", "text")]
    assert (d.gone, d.new) == ([gone], [new])


def test_the_first_run_compares_every_metric() -> None:
    key = ("a.pdf", 1, 0)
    d = run_deltas({}, {key: _record(*key, piled=1)})
    assert d.totals["piled"] == (0, 1) and d.new == [key], d


def test_a_samples_inputs_read_back_as_written(tmp_path: Path) -> None:
    from samples import Inputs, read_inputs, write_inputs

    from cltrplusf.tables.model import Cell, Rule

    later = Inputs(("b.pdf", 2, 0), (1.0, 2.0, 3.0, 4.0), (), (), (), False, read_on=3)
    first = Inputs(
        ("a.pdf", 1, 1),
        (10.0, 20.0, 300.0, 400.0),
        (Cell("Revenue", 0, 0, 1, 1, (10.0, 20.0, 50.0, 30.0), True), Cell("x", 1, 1, 2, 3, None)),
        (("Revenue", (10.0, 20.0, 50.0, 30.0), True),),
        ((12.5, 25.0, True, 9.5, 0x0078F0),),
        True,
        (Rule(True, 30.5, 10.0, 300.0), Rule(False, 120.0, 20.0, 400.0)),
        ((10.0, 20.0, 300.0, 36.0),),
    )
    path = tmp_path / "inputs.json.gz"
    write_inputs(path, [later, first])
    assert read_inputs(path) == [first, later]
    assert (first.copy_page, later.copy_page) == (1, 3), "the key's page, or the copy's"
