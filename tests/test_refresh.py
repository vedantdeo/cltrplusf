"""`refresh`: migrating the parse cache to a new fingerprint and refreshing what was migrated."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import cache_refresh
import pytest

from cltrplusf import corpus, filed, parse, refresh
from cltrplusf.testing import build_pdf

NOW = datetime(2026, 12, 20, 12, 0)


@pytest.fixture
def home(tmp_path: Path, fake_docling: list[Path], monkeypatch: pytest.MonkeyPatch) -> Path:
    """A corpus of one PDF, its parse kept under fingerprint `000000000000` and migrated."""
    monkeypatch.setattr(corpus, "queue_capped", lambda: None)
    root, cache = tmp_path / "corpus", tmp_path / "corpus" / ".cache"
    cache.mkdir(parents=True)
    path = root / "R-FY25.pdf"
    path.write_bytes(build_pdf([["Revenue 100", "Profit 20"]]))
    live = corpus.parse_file(path, "R-FY25", cache)
    parse.convert(path).save_as_json(live, indent=0)
    live.rename(live.with_name(live.name.replace(parse.fingerprint(), "000000000000")))
    refresh.migrate("000000000000", parse.fingerprint(), cache, NOW)
    return root


def _live(root: Path) -> Path:
    return corpus.parse_file(root / "R-FY25.pdf", "R-FY25", root / ".cache")


def test_migrate_renames_and_records_each_parse_sorted(tmp_path: Path) -> None:
    for name in (
        "B.k1-aaaaaaaaaaaa.docling",
        "A.k2-aaaaaaaaaaaa.docling",
        "C.k3-cccccccccccc.docling",
    ):
        (tmp_path / name).write_text("{}")
    moved = refresh.migrate("aaaaaaaaaaaa", "bbbbbbbbbbbb", tmp_path, NOW)
    assert moved == ["A.k2-bbbbbbbbbbbb.docling", "B.k1-bbbbbbbbbbbb.docling"]
    assert sorted(p.name for p in tmp_path.glob("*.docling")) == [
        *moved,
        "C.k3-cccccccccccc.docling",
    ]
    ledger = (tmp_path / refresh.LEDGER).read_text()
    assert list(json.loads(ledger)) == moved, "kept in file-name order"
    assert json.loads(ledger)[moved[0]] == {"from": "aaaaaaaaaaaa", "at": "2026-12-20T12:00:00"}


def test_migrating_twice_keeps_the_fingerprint_it_was_parsed_under(tmp_path: Path) -> None:
    (tmp_path / "A.k-aaaaaaaaaaaa.docling").write_text("{}")
    refresh.migrate("aaaaaaaaaaaa", "bbbbbbbbbbbb", tmp_path, NOW)
    refresh.migrate("bbbbbbbbbbbb", "cccccccccccc", tmp_path, NOW)
    assert refresh.read_ledger(tmp_path) == {
        "A.k-cccccccccccc.docling": {"from": "aaaaaaaaaaaa", "at": "2026-12-20T12:00:00"}
    }


def test_migrate_renames_nothing_when_a_target_exists(tmp_path: Path) -> None:
    for name in (
        "A.k-aaaaaaaaaaaa.docling",
        "B.k-aaaaaaaaaaaa.docling",
        "B.k-bbbbbbbbbbbb.docling",
    ):
        (tmp_path / name).write_text("{}")
    with pytest.raises(FileExistsError, match="B.k-bbbbbbbbbbbb"):
        refresh.migrate("aaaaaaaaaaaa", "bbbbbbbbbbbb", tmp_path, NOW)
    assert (tmp_path / "A.k-aaaaaaaaaaaa.docling").exists()
    assert refresh.read_ledger(tmp_path) == {}


def _differ(root: Path) -> None:
    live = _live(root)
    kept = json.loads(live.read_text())
    kept["name"] = "parsed by older code"
    live.write_text(json.dumps(kept))


def _jitter(root: Path) -> None:
    live = _live(root)
    kept = json.loads(live.read_text())
    kept["texts"][0]["prov"][0]["bbox"]["t"] += 0.0004  # Docling's float noise between two runs
    live.write_text(json.dumps(kept))


def _moved(root: Path) -> None:
    live = _live(root)
    kept = json.loads(live.read_text())
    kept["texts"][0]["prov"][0]["bbox"]["t"] += 0.01
    live.write_text(json.dumps(kept))


def _gone(root: Path) -> None:
    _live(root).unlink()


def _orphan(root: Path) -> None:
    (root / "R-FY25.pdf").rename(root / "Elsewhere.pdf")


def _superseded(root: Path) -> None:
    (root / "R-FY25.pdf").write_bytes(build_pdf([["Revenue 100", "Profit 21"]]))  # republished


@pytest.mark.parametrize(
    ("change", "outcome", "replaced", "still_migrated"),
    [
        pytest.param(None, "same", False, False, id="a migration that was a no-op: kept"),
        pytest.param(_differ, "differ", True, False, id="one that was not: replaced, reported"),
        pytest.param(_jitter, "same", False, False, id="a box jittered in the 4th place: same"),
        pytest.param(_moved, "differ", True, False, id="a box moved a hundredth: differs"),
        pytest.param(_gone, "gone", False, False, id="a file swept since: forgotten"),
        pytest.param(_orphan, "orphan", False, True, id="a parse with no PDF: left alone"),
        pytest.param(_superseded, "superseded", False, True, id="a parse no longer read: left"),
    ],
)
def test_refresh_one_settles_a_migrated_parse(
    home: Path,
    change: Callable[[Path], None] | None,
    outcome: str,
    replaced: bool,
    still_migrated: bool,
) -> None:
    cache = home / ".cache"
    [name] = refresh.read_ledger(cache)
    if change is not None:
        change(home)
    before = (cache / name).read_bytes() if (cache / name).exists() else None
    assert refresh.refresh_one(name, cache, home) == outcome
    assert (name in refresh.read_ledger(cache)) is still_migrated
    assert list((refresh.work_dir(cache) / "staging").glob("*")) == [], "nothing left staged"
    kept = refresh.work_dir(cache) / "replaced" / name
    assert kept.exists() is replaced
    if replaced:
        assert kept.read_bytes() == before, "the migrated parse kept for inspection"
        fresh = parse.convert(home / "R-FY25.pdf").export_to_dict()
        assert json.loads((cache / name).read_text()) == json.loads(json.dumps(fresh))
    elif before is not None:
        assert (cache / name).read_bytes() == before, "the live file untouched"
    [logged] = [json.loads(line) for line in (refresh.work_dir(cache) / "log.jsonl").open()]
    assert (logged["name"], logged["outcome"]) == (name, outcome)


@pytest.mark.parametrize(("differs", "kept"), [(False, True), (True, False)])
def test_a_differing_parse_takes_the_caches_built_over_it(
    home: Path, differs: bool, kept: bool
) -> None:
    cache, path = home / ".cache", home / "R-FY25.pdf"
    built = [
        filed.words_file(path, "R-FY25", cache),
        filed.lines_file(path, "R-FY25", cache),
        corpus.cache_file(path, "R-FY25", cache),
    ]
    other = cache / "R-FY25-rapidocr-0123456789abcdef-0123456789ab.json"
    for f in [*built, other]:
        f.write_text("{}")
    if differs:
        _differ(home)
    refresh.refresh_one(next(iter(refresh.read_ledger(cache))), cache, home)
    assert [f.exists() for f in built] == [kept] * 3
    assert other.exists(), "another id's cache, though its id begins with this one's"


@pytest.mark.parametrize(
    ("name", "found"),
    [
        pytest.param("R-FY25-words-0123456789abcdefu1a2b3c-0123456789ab.json.gz", True, id="words"),
        pytest.param("R-FY25-lines-0123456789abcdefp01234567-0123456789ab.json", True, id="lines"),
        pytest.param("R-FY25-tables-0123456789abcdef-0123456789ab.json", True, id="tables"),
        pytest.param("R-FY25-0123456789abcdef-0123456789ab.json", True, id="the document"),
        pytest.param("R-FY25-rapidocr-0123456789abcdef-0123456789ab.json", False, id="a re-OCR"),
        pytest.param("R-FY25.0123456789abcdef-0123456789ab.docling", False, id="the parse"),
        pytest.param("R-FY25-H1-0123456789abcdef-0123456789ab.json", False, id="another id"),
    ],
)
def test_derived_names_only_the_caches_over_one_ids_parse(
    tmp_path: Path, name: str, found: bool
) -> None:
    (tmp_path / name).write_text("{}")
    assert (refresh.derived("R-FY25", tmp_path) == [tmp_path / name]) is found


def test_work_refreshes_each_once_pausing_only_between_parses() -> None:
    outcomes: dict[str, refresh.Outcome] = {"a": "same", "b": "orphan", "c": "differ", "e": "same"}
    paused: list[float] = []

    def run_one(name: str) -> refresh.Outcome:
        if name == "d":
            raise RuntimeError("Docling fell over")
        return outcomes[name]

    tally = refresh.work(["a", "b", "c", "d", "e"], run_one, 30.0, paused.append)
    assert dict(tally) == {"same": 2, "orphan": 1, "differ": 1, "failed": 1}
    assert paused == [30.0, 30.0], "after a and c; not after the orphan, the failure or the last"


def test_status_counts_this_runs_outcomes_and_when_the_rest_are_done(home: Path) -> None:
    cache = home / ".cache"
    log = refresh.work_dir(cache) / "log.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    rows = [("x", "same", 99.0, 1.0), ("y", "same", 40.0, 10.0), ("z", "orphan", 0.1, 11.0)]
    fields = ("name", "outcome", "seconds", "at")
    log.write_text("".join(json.dumps(dict(zip(fields, r, strict=True))) + "\n" for r in rows))
    found = refresh.status(cache, since=5.0, now=NOW)
    assert (found.pending, found.outcomes, found.seconds) == (1, {"orphan": 1, "same": 1}, 40.0)
    assert found.done_by == datetime(2026, 12, 20, 12, 0, 40)


def test_worker_pid_is_none_without_a_live_worker(tmp_path: Path) -> None:
    kept = refresh.work_dir(tmp_path) / "worker.pid"
    assert refresh.worker_pid(tmp_path) is None
    kept.parent.mkdir(parents=True)
    kept.write_text(f"{os.getpid()} 0 sha\n")
    assert refresh.worker_pid(tmp_path) == os.getpid()
    dead = subprocess.Popen(["true"])
    dead.wait()
    kept.write_text(f"{dead.pid} 0 sha\n")
    assert refresh.worker_pid(tmp_path) is None, "a pid file left by a worker that died"


def test_start_refuses_a_second_worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(corpus, "CACHE_DIR", tmp_path)
    kept = refresh.work_dir(tmp_path) / "worker.pid"
    kept.parent.mkdir(parents=True)
    kept.write_text(f"{os.getpid()} 0 sha\n")
    with pytest.raises(SystemExit, match="already running"):
        cache_refresh.main(["start"])


def test_the_worker_refuses_code_outside_its_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(corpus, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(cache_refresh, "__file__", str(tmp_path / "scripts" / "cache_refresh.py"))
    with pytest.raises(SystemExit, match="not its snapshot"):
        cache_refresh.main(["work"])


@pytest.mark.parametrize(
    ("available", "head"),
    [
        pytest.param(True, ["caffeinate", "-ims", "taskpolicy", "-b"], id="awake, in background"),
        pytest.param(False, [], id="neither tool: the worker alone"),
    ],
)
def test_the_worker_runs_kept_awake_at_background_priority(
    monkeypatch: pytest.MonkeyPatch, available: bool, head: list[str]
) -> None:
    monkeypatch.setattr(cache_refresh.shutil, "which", lambda tool: tool if available else None)
    command = cache_refresh.worker_command(Path("/snap"))
    assert command[: len(head)] == head
    assert command[len(head) + 1 :] == ["/snap/scripts/cache_refresh.py", "work"]


def test_snapshot_copies_the_working_tree_but_not_what_git_ignores(tmp_path: Path) -> None:
    repo, into = tmp_path / "repo", tmp_path / "into"
    repo.mkdir()
    into.mkdir()

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

    git("init", "-q")
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "src").mkdir()
    (repo / "src" / "tracked.py").write_text("committed")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
    (repo / "src" / "tracked.py").write_text("edited")
    (repo / "new.py").write_text("new")
    (repo / "ignored.txt").write_text("no")
    sha = cache_refresh.snapshot(repo, into)
    assert len(sha) == 40
    assert (into / "src" / "tracked.py").read_text() == "edited", "the tree as it stands"
    assert (into / "new.py").exists() and not (into / "ignored.txt").exists()
