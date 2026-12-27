"""`scripts/te.py`: a full run's inputs kept per document, and its documents read in
worker processes into one run."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest
import table_eval as te
from samples import COUNTS, Inputs, Record, read_run

from cltrplusf import preparse, twins
from cltrplusf.tables import read as tables_read
from cltrplusf.tables.model import Box, Row, Table
from cltrplusf.testing import Grid, docling


def _inputs(name: str, pages: tuple[int, ...]) -> list[Inputs]:
    return [Inputs((name, p, 0), (0.0, 0.0, 1.0, 1.0), (), (), (), False) for p in pages]


def _table(page: int, box: Box, title: str = "") -> Table:
    return Table(page, box, [], 0, 0.0, [], Row("", {}, {}, 0.0, False, []), title=title)


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Inputs kept under `tmp_path`, read from a fake PDF of two tables; the names read listed."""
    read: list[str] = []

    def inputs_on(name: str, pages: object = None, parsed: object = None) -> Iterator[Inputs]:
        read.append(name)
        assert parsed == "parsed", parsed  # the reading loaded once, passed on
        yield from _inputs(name, (1, 2))

    monkeypatch.setattr(te, "RUNS", tmp_path)
    monkeypatch.setattr(te, "reading", lambda name: None if "none" in name else "parsed")
    monkeypatch.setattr(te, "inputs_on", inputs_on)
    monkeypatch.setattr(te, "inputs_fingerprint", lambda: "one")
    return read


def test_doc_inputs_read_a_pdf_once_and_again_when_the_input_code_changes(
    kept: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = te.doc_inputs("annual/A-FY25.pdf")
    again = te.doc_inputs("annual/A-FY25.pdf")
    assert first == again == _inputs("annual/A-FY25.pdf", (1, 2))
    assert kept == ["annual/A-FY25.pdf"], kept
    monkeypatch.setattr(te, "inputs_fingerprint", lambda: "two")
    te.doc_inputs("annual/A-FY25.pdf")
    assert len(kept) == 2, kept
    assert len(list((tmp_path / "inputs-full-verify").glob("*.json.gz"))) == 1  # old swept


def test_doc_inputs_of_a_pdf_with_no_reading_are_none(kept: list[str], tmp_path: Path) -> None:
    assert te.doc_inputs("annual/none-FY25.pdf") is None
    assert kept == [] and not (tmp_path / "inputs-full-verify").exists()


def _record(name: str, page: int) -> Record:
    return cast(
        Record, {"name": name, "page": page, "table": 0, "kind": "text"} | dict.fromkeys(COUNTS, 0)
    )


def test_a_full_run_writes_every_read_pdfs_records_and_counts_the_unread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = {
        "annual/B-FY25.pdf": {"format": "pdf"},
        "annual/A-FY25.pdf": {"format": "pdf"},
        "annual/C-FY25.pdf": {"format": "pdf"},  # no Docling reading
        "annual/S-FY25.pdf": {"format": "pdf", "ocr_pages": [1]},  # scanned: left out
        "annual/H-FY25.htm": {"format": "html"},  # not a PDF: left out
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    jobs: list[tuple[str, str]] = []

    def doc_records(job: tuple[str, str]) -> list[Record] | None:
        jobs.append(job)
        return None if job[1].startswith("annual/C") else [_record(job[1], 2), _record(job[1], 1)]

    unread: list[int] = []
    monkeypatch.setattr(te, "VERIFY", tmp_path)
    monkeypatch.setattr(te, "RUNS", tmp_path)
    monkeypatch.setattr(te, "doc_records", doc_records)
    monkeypatch.setattr(te, "run_fingerprint", lambda: "abc")
    monkeypatch.setattr(te, "report", lambda records, n: unread.append(n))
    monkeypatch.setattr(te, "compare_runs", lambda: None)
    te.full_run(workers=1)
    assert [name for _, name in jobs] == [
        "annual/A-FY25.pdf",
        "annual/B-FY25.pdf",
        "annual/C-FY25.pdf",
    ]
    [path] = tmp_path.glob("tables-verify-*.jsonl")
    fingerprint, records = read_run(path)
    assert fingerprint == "abc" and unread == [1]
    assert sorted(records) == [
        (n, p, 0) for n in ("annual/A-FY25.pdf", "annual/B-FY25.pdf") for p in (1, 2)
    ]


def test_the_tables_below_a_boxes_first_take_the_next_free_indexes_on_its_page() -> None:
    keys = [("a.pdf", 1, 0), ("a.pdf", 1, 1), ("a.pdf", 2, 0)]
    inputs = [Inputs(k, (0.0, 0.0, 1.0, 1.0), (), (), (), False) for k in keys]
    reads = [[_table(1, (0, 0, 1, 1), t) for t in held] for held in ("abc", "d", "ef")]
    found = {key[1:]: table.title for key, _, table in te.keyed(inputs, reads)}
    assert found == {(1, 0): "a", (1, 2): "b", (1, 3): "c", (1, 1): "d", (2, 0): "e", (2, 1): "f"}


def test_each_table_is_scored_on_what_its_own_box_prints(monkeypatch: pytest.MonkeyPatch) -> None:
    box: Box = (0.0, 0.0, 1.0, 1.0)
    upper, rest, below = _table(1, box), _table(2, (0.0, 0.0, 1.0, 0.5)), _table(2, box)
    upper.parts.append(rest)  # continued on page 2, whose box holds another table below
    scored: list[tuple[int, int, Table]] = []

    def score(name: str, page: int, k: int, t: Table, cells: object) -> Record:
        scored.append((page, k, t))
        return {}

    monkeypatch.setattr(te, "use", lambda name: None)
    monkeypatch.setattr(te, "doc_inputs", lambda name: _inputs(name, (1, 2)))
    monkeypatch.setattr(te, "read_chain", lambda found: [[upper], [upper, below]])
    monkeypatch.setattr(te, "score", score)
    te.doc_records(("verify", "a.pdf"))
    assert [(p, k) for p, k, _ in scored] == [(1, 0), (2, 0), (2, 1)], scored
    assert [id(t) for _, _, t in scored] == [id(upper), id(rest), id(below)]


def test_labelled_tables_are_read_from_the_kept_inputs_of_their_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nesting = [
        {"name": "a.pdf", "page": p, "table": 0, "split": "tune", "rows": ["x"], "parents": [0]}
        for p in (2, 3)
    ]
    for file, field, rows in (("wraps.json", "lines", []), ("nesting.json", "tables", nesting)):
        (tmp_path / file).write_text(json.dumps({field: rows}))
    asked: list[str] = []

    def doc_inputs(name: str) -> list[Inputs] | None:
        asked.append(name)
        return _inputs(name, (1, 2, 3))

    def read(i: Inputs) -> list[Table]:
        return [_table(i.key[1], i.box)]

    monkeypatch.setattr(te, "REFERENCE", tmp_path)
    monkeypatch.setattr(te, "doc_inputs", doc_inputs)
    monkeypatch.setattr(te, "read", read)
    found = te.labelled()
    assert asked == ["a.pdf"], asked  # one kept read per document
    assert found["nesting tune"]["rows differ"] == 2, found  # both pages read
    monkeypatch.setattr(te, "doc_inputs", lambda name: None)
    with pytest.raises(LookupError):
        te.labelled()


@pytest.mark.parametrize(
    ("pages", "keys"),
    [
        pytest.param(
            None, [1, 1, 2], id="a twin's table keyed on the page it prints on, after its own"
        ),
        pytest.param({1}, [1, 1], id="asking for a printed page brings its twin's tables too"),
    ],
)
def test_inputs_on_keys_a_twins_tables_by_their_printed_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pages: set[int] | None, keys: list[int]
) -> None:
    (tmp_path / "r.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(te, "VERIFY", tmp_path)
    monkeypatch.setattr(preparse, "printed_pages", lambda p: {3: 1})
    for reader in ("read_words", "read_glyphs", "read_rules", "read_fills"):
        monkeypatch.setattr(tables_read, reader, lambda p, wanted: {})
    grid = Grid(
        rows=(("Particulars", "2025"), ("Sales", "10")), header_rows=1, box=(50, 600, 300, 700)
    )
    found = list(te.inputs_on("r.pdf", pages, docling([[grid], [grid], [grid]])))
    assert [i.key[1] for i in found] == keys
    assert [i.key[2] for i in found][:2] == [0, 1], "a twin's table counted after its page's own"
    assert [i.copy_page for i in found][:2] == [1, 3], "each read on its own page of the copy"


@pytest.mark.parametrize(
    ("module", "rule"),
    [
        pytest.param(twins, "_PLACING_FINGERPRINT", id="which twinned items are kept and where"),
        pytest.param(preparse, "_SPREAD_FINGERPRINT", id="which double pages are cut"),
    ],
)
def test_the_inputs_fingerprint_moves_with_the_rules_beneath(
    monkeypatch: pytest.MonkeyPatch, module: ModuleType, rule: str
) -> None:
    before = te.inputs_fingerprint()
    monkeypatch.setattr(module, rule, "another rule")
    assert te.inputs_fingerprint() != before


@pytest.mark.parametrize(
    ("module", "rule"),
    [
        pytest.param(preparse, "_COPY_FINGERPRINT", id="which pages get a twin"),
        pytest.param(preparse, "_SPREAD_FINGERPRINT", id="which double pages are cut"),
        pytest.param(twins, "_PLACING_FINGERPRINT", id="which items are kept and where"),
    ],
)
def test_a_full_runs_stamp_moves_with_the_twin_rules(
    monkeypatch: pytest.MonkeyPatch, module: ModuleType, rule: str
) -> None:
    before = te.run_fingerprint()
    monkeypatch.setattr(module, rule, "another rule")
    assert te.run_fingerprint() != before


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param(1, {"down"}, id="a row's first line"),
        pytest.param(2, {"up", "down"}, id="its middle one"),
        pytest.param(3, {"up"}, id="its last"),
        pytest.param(4, {"none"}, id="a whole row"),
        pytest.param(9, {"none"}, id="a line in no row"),
    ],
)
def test_a_lines_wrap_is_read_from_the_row_holding_it(line: int, expected: set[str]) -> None:
    rows = [Row("", {}, {}, 0.0, False, lines) for lines in ([1, 2, 3], [4])]
    table = Table(1, (0, 0, 1, 1), [], 1, 0.0, rows, Row("", {}, {}, 0.0, False, []))
    assert te._wraps(table, line) == expected
