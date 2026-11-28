"""`tables.samples`: per-table eval records, samples of the worst tables, and fast-run deltas."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cltrplusf.tables.samples import (
    COUNTS,
    Delta,
    Record,
    compare,
    failures,
    latest_run,
    read_run,
    read_sample,
    stale,
    worst,
    write_run,
    write_sample,
)


def _record(name: str, page: int, table: int, **counts: int) -> Record:
    out: Record = {"name": name, "page": page, "table": table}
    out.update({k: counts.get(k.replace(" ", "_"), 0) for k in COUNTS})
    return out


@pytest.mark.parametrize(
    ("metric", "counts", "expected"),
    [
        ("fused", {"values": 9, "fused": 3}, 3),
        ("totals", {"tested": 5, "ok": 2}, 3),
        ("dated", {"dated": 4, "one_date": 4}, 0),
        ("words", {"words": 10, "words_lost": 1}, 1),
        ("signs", {"signs": 10, "signs_lost": 2}, 2),
        ("numbers", {"printed": 10, "lost": 0}, 0),
    ],
)
def test_failures(metric: str, counts: dict[str, int], expected: int) -> None:
    assert failures(_record("a.pdf", 1, 0, **counts), metric) == expected


def test_worst_takes_the_most_failing_ties_in_key_order_and_sorts_by_key() -> None:
    records = [
        _record("b.pdf", 1, 0, fused=2),
        _record("a.pdf", 9, 0, fused=5),
        _record("a.pdf", 2, 1, fused=2),
        _record("c.pdf", 1, 0, fused=0),
    ]
    assert worst(records, "fused", 2) == [("a.pdf", 2, 1), ("a.pdf", 9, 0)]
    assert ("c.pdf", 1, 0) not in worst(records, "fused", 10), "a table failing nothing is out"


def test_a_full_run_is_kept_in_key_order_under_its_fingerprint(tmp_path: Path) -> None:
    path = tmp_path / "tables-verify-1.jsonl"
    write_run(path, "abc", [_record("b.pdf", 1, 0, fused=1), _record("a.pdf", 3, 0)])
    lines = path.read_text().splitlines()
    assert json.loads(lines[0]) == {"fingerprint": "abc"}
    assert [json.loads(line)["name"] for line in lines[1:]] == ["a.pdf", "b.pdf"]
    fingerprint, records = read_run(path)
    assert fingerprint == "abc" and records[("b.pdf", 1, 0)]["fused"] == 1


def test_the_latest_run_and_a_stale_one_are_found_per_set(tmp_path: Path) -> None:
    write_run(tmp_path / "tables-verify-20261128-1000.jsonl", "old", [])
    write_run(tmp_path / "tables-verify-20261128-1100.jsonl", "new", [])
    write_run(tmp_path / "tables-holdout-20261128-0900.jsonl", "old", [])
    assert latest_run(tmp_path, "verify") == tmp_path / "tables-verify-20261128-1100.jsonl"
    assert latest_run(tmp_path, "other") is None
    assert stale(tmp_path, ("verify", "holdout", "other"), "new") == ["holdout", "other"]


def test_a_sample_is_written_sorted_once_each(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    write_sample(path, "verify", "run.jsonl", "fused", [("b.pdf", 2, 0), ("a.pdf", 1, -1)] * 2)
    body = json.loads(path.read_text())
    assert (body["set"], body["source"], body["metric"]) == ("verify", "run.jsonl", "fused")
    assert read_sample(path) == [("a.pdf", 1, -1), ("b.pdf", 2, 0)]


def test_compare_reports_each_moved_metric_of_each_sampled_table() -> None:
    key, new = ("a.pdf", 1, 0), ("n.pdf", 1, 0)
    before = {key: _record(*key, fused=3, tested=2, ok=2)}
    after = {
        key: _record(*key, fused=1, tested=2, ok=1),
        new: _record(*new, words=4, words_lost=1),
    }
    assert compare(before, after, [key, new]) == [
        Delta(key, "fused", 3, 1),
        Delta(key, "totals", 0, 1),
        Delta(new, "words", 0, 1),
    ]


def test_a_samples_inputs_read_back_as_written(tmp_path: Path) -> None:
    from cltrplusf.tables.model import Cell
    from cltrplusf.tables.samples import Inputs, read_inputs, write_inputs

    later = Inputs(("b.pdf", 2, 0), (1.0, 2.0, 3.0, 4.0), (), (), (), False)
    first = Inputs(
        ("a.pdf", 1, 1),
        (10.0, 20.0, 300.0, 400.0),
        (Cell("Revenue", 0, 0, 1, 1, (10.0, 20.0, 50.0, 30.0), True), Cell("x", 1, 1, 2, 3, None)),
        (("Revenue", (10.0, 20.0, 50.0, 30.0), True),),
        ((12.5, 25.0, True),),
        True,
    )
    path = tmp_path / "inputs.json.gz"
    write_inputs(path, [later, first])
    assert read_inputs(path) == [first, later]
