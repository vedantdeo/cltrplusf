"""`scripts/progress.py`: a long run's progress by pages."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from progress import Done, append, finish, line, pages_a_minute, plan, read, read_plan

_START = 1_000_000.0


def _done(doc_id: str, pages: int, minutes: float, ok: bool = True) -> Done:
    return Done(doc_id, pages, minutes * 60, ok, _START + minutes * 60)


@pytest.mark.parametrize(
    ("done", "rate"),
    [
        pytest.param([], None, id="nothing finished yet"),
        pytest.param([_done("a", 100, 2.0)], 50.0, id="one PDF"),
        pytest.param(
            [_done("a", 100, 2.0), _done("b", 50, 4.0, ok=False)], 37.5, id="a failure counts"
        ),
    ],
)
def test_pages_a_minute(done: list[Done], rate: float | None) -> None:
    assert pages_a_minute(done, _START) == rate


@pytest.mark.parametrize(
    ("rate", "left", "expected"),
    [
        pytest.param(50.0, 3000, datetime(2026, 11, 28, 21, 0), id="an hour's pages"),
        pytest.param(None, 3000, None, id="no rate yet"),
    ],
)
def test_finish(rate: float | None, left: int, expected: datetime | None) -> None:
    assert finish(rate, left, datetime(2026, 11, 28, 20, 0)) == expected


def test_a_runs_lines_read_back_in_order_a_cut_line_skipped(tmp_path: Path) -> None:
    path = tmp_path / "reparse-1.jsonl"
    first, second = _done("a", 10, 1.0), _done("b", 20, 2.0, ok=False)
    append(path, first)
    append(path, second)
    with path.open("a", encoding="utf-8") as out:
        out.write('{"doc_id": "c", "pages"')  # the run stopped mid-line
    assert read(path) == [first, second]


def test_a_line_names_the_pace_and_the_finish() -> None:
    printed = line(_done("a", 100, 2.0), 3, 43, 51.4, datetime(2026, 11, 29, 0, 43))
    assert printed == "[3/43] a: ok, 100 pages, 120s, 51 pages/min, done ~00:43"
    assert "FAILED" in line(_done("b", 1, 1.0, ok=False), 1, 2, None, None)


def test_a_runs_plan_is_its_first_line_and_not_a_finished_pdf(tmp_path: Path) -> None:
    path = tmp_path / "reparse-1.jsonl"
    plan(path, [("a", 10), ("b", 20)])
    append(path, _done("a", 10, 1.0))
    assert read_plan(path) == [("a", 10), ("b", 20)]
    assert [d.doc_id for d in read(path)] == ["a"]


def test_a_run_without_a_plan_reads_none(tmp_path: Path) -> None:
    path = tmp_path / "reparse-0.jsonl"
    append(path, _done("a", 10, 1.0))
    assert read_plan(path) == []
