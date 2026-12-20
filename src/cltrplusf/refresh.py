"""The parse cache's migrated entries: files `migrate` renamed to a new parse fingerprint instead of
parsing again, recorded in `migrated.json` and read as they are until `refresh_one` parses each
afresh, keeps the fresh parse, and reports one that differs. Cache plumbing, in no fingerprint."""

from __future__ import annotations

import fcntl
import json
import math
import os
import re
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, TypedDict, cast

from cltrplusf import corpus, parse
from cltrplusf.config import REFRESH_FLOAT_TOLERANCE

Outcome = Literal["same", "differ", "superseded", "gone", "orphan", "failed"]
Migrated = TypedDict("Migrated", {"from": str, "at": str})

LEDGER = "migrated.json"
_LOCK = "migrated.lock"
# The caches built over a parse, after the PDF's id: words, re-rowed lines or tables, document.
_DERIVED = re.compile(
    r"-(?:words-[0-9a-fpu]+-[0-9a-f]{12}\.json\.gz"
    r"|(?:lines|tables)-[0-9a-fpu]+-[0-9a-f]{12}\.json"
    r"|[0-9a-fpu]+-[0-9a-f]{12}\.json)"
)


def work_dir(cache_dir: Path) -> Path:
    """Where refreshing keeps its staging, the replaced files, its log and the worker's pid."""
    return cache_dir / "refresh"


def pdfs(root: Path | None = None) -> list[tuple[Path, str]]:
    """Every PDF the readers parse, with the id its reading is cached under: the retrieval corpus
    and training reports by stem, filed PDFs as `<set>-<folder>-<stem>`."""
    root = root or corpus.CORPUS_DIR
    out = [(p, p.stem) for p in sorted(root.glob("*.pdf"))]
    out += [(p, p.stem) for p in sorted((root / "training").glob("*.pdf"))]
    for filed_set in ("verify", "holdout"):
        manifest = root / filed_set / "manifest.json"
        if not manifest.exists():
            continue
        for name, entry in sorted(json.loads(manifest.read_text()).items()):
            if entry.get("format") == "pdf":
                path = Path(name)
                out.append((root / filed_set / name, f"{filed_set}-{path.parent.name}-{path.stem}"))
    return out


@contextmanager
def _locked(cache_dir: Path) -> Iterator[None]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    with (cache_dir / _LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def read_ledger(cache_dir: Path) -> dict[str, Migrated]:
    """The migrated entries by file name; none when nothing was migrated."""
    ledger = cache_dir / LEDGER
    if not ledger.exists():
        return {}
    return cast(dict[str, Migrated], json.loads(ledger.read_text()))


def _write_ledger(cache_dir: Path, ledger: dict[str, Migrated]) -> None:
    partial = cache_dir / f"{LEDGER}.partial"
    partial.write_text(json.dumps(dict(sorted(ledger.items())), indent=1) + "\n")
    partial.replace(cache_dir / LEDGER)


def migrate(old: str, new: str, cache_dir: Path, now: datetime | None = None) -> list[str]:
    """Renames every parse kept under fingerprint `old` to `new` and records each as migrated,
    keeping the fingerprint it was first parsed under; FileExistsError, renaming nothing, when a
    target exists. The new names, sorted."""
    at = (now or datetime.now()).isoformat(timespec="seconds")
    with _locked(cache_dir):
        moves = [
            (kept, kept.with_name(kept.name.removesuffix(f"-{old}.docling") + f"-{new}.docling"))
            for kept in sorted(cache_dir.glob(f"*-{old}.docling"))
        ]
        taken = [target.name for _, target in moves if target.exists()]
        if taken:
            raise FileExistsError(f"already kept under {new}: {', '.join(taken)}")
        ledger = read_ledger(cache_dir)
        for kept, target in moves:
            first = ledger.pop(kept.name, {"from": old, "at": at})["from"]
            kept.rename(target)
            ledger[target.name] = {"from": first, "at": at}
        _write_ledger(cache_dir, ledger)
    return [target.name for _, target in moves]


def _forget(cache_dir: Path, name: str) -> None:
    with _locked(cache_dir):
        ledger = read_ledger(cache_dir)
        if ledger.pop(name, None) is not None:
            _write_ledger(cache_dir, ledger)


def derived(doc_id: str, cache_dir: Path) -> list[Path]:
    """The caches built over this PDF's parse (words, re-rowed lines or tables, its document),
    under any fingerprint; never another id's, though one id may begin with another."""
    return sorted(
        kept
        for kept in cache_dir.glob(f"{doc_id}-*")
        if _DERIVED.fullmatch(kept.name.removeprefix(doc_id))
    )


def _log(cache_dir: Path, name: str, outcome: Outcome, seconds: float) -> None:
    log = work_dir(cache_dir) / "log.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    row = {"name": name, "outcome": outcome, "seconds": round(seconds, 1), "at": time.time()}
    with log.open("a") as out:
        out.write(json.dumps(row) + "\n")


def refresh_one(name: str, cache_dir: Path, root: Path | None = None) -> Outcome:
    """Parses a migrated entry's PDF afresh into staging and keeps it: `same` and the entry is
    done; `differ` and the fresh parse replaces the live file (the migrated one kept under
    `replaced/`, the caches built over it deleted). `superseded` when the current code reads
    another file for this PDF, `gone` when the file is, `orphan` when its PDF is: left alone."""
    started = time.time()
    doc_id = name.partition(".")[0]
    live = cache_dir / name
    found = dict((d, p) for p, d in pdfs(root))
    if doc_id not in found:
        outcome: Outcome = "orphan"
    elif not live.exists():
        _forget(cache_dir, name)
        outcome = "gone"
    elif corpus.parse_file(found[doc_id], doc_id, cache_dir).name != name:
        outcome = "superseded"
    else:
        outcome = _compared(name, live, found[doc_id], cache_dir, doc_id)
    _log(cache_dir, name, outcome, time.time() - started)
    return outcome


def same(a: object, b: object) -> bool:
    """Two parses alike but for float jitter: Docling's boxes move in the fifth digit between two
    runs on one PDF, so numbers count as equal within `REFRESH_FLOAT_TOLERANCE` points."""
    if isinstance(a, float) or isinstance(b, float):
        return (
            isinstance(a, int | float)
            and isinstance(b, int | float)
            and math.isclose(a, b, rel_tol=0.0, abs_tol=REFRESH_FLOAT_TOLERANCE)
        )
    if isinstance(a, dict) and isinstance(b, dict):
        x, y = cast(dict[str, object], a), cast(dict[str, object], b)
        return x.keys() == y.keys() and all(same(x[k], y[k]) for k in x)
    if isinstance(a, list) and isinstance(b, list):
        x, y = cast(list[object], a), cast(list[object], b)
        return len(x) == len(y) and all(same(u, v) for u, v in zip(x, y, strict=True))
    return type(a) is type(b) and a == b


def _compared(name: str, live: Path, path: Path, cache_dir: Path, doc_id: str) -> Outcome:
    staging = work_dir(cache_dir) / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    staged, partial = staging / name, staging / f"{name}.partial"
    corpus.queue_capped()
    parse.convert(path).save_as_json(partial, indent=0)
    partial.replace(staged)
    if same(json.loads(staged.read_text()), json.loads(live.read_text())):
        staged.unlink()
        _forget(cache_dir, name)
        return "same"
    replaced = work_dir(cache_dir) / "replaced"
    replaced.mkdir(parents=True, exist_ok=True)
    (replaced / name).unlink(missing_ok=True)
    os.link(live, replaced / name)
    for built in derived(doc_id, cache_dir):
        built.unlink(missing_ok=True)
    staged.replace(live)
    _forget(cache_dir, name)
    return "differ"


def work(
    names: Sequence[str],
    run_one: Callable[[str], Outcome],
    pause: float,
    sleep: Callable[[float], None] = time.sleep,
) -> Counter[Outcome]:
    """Each name refreshed once by `run_one` (a child process, in the worker), pausing between
    two parses; a run that raises counts as `failed` and the rest go on."""
    tally: Counter[Outcome] = Counter()
    for k, name in enumerate(names):
        try:
            outcome = run_one(name)
        except Exception:  # noqa: BLE001  a failed parse is reported, never fatal to the rest
            outcome = "failed"
        tally[outcome] += 1
        if outcome in ("same", "differ") and k < len(names) - 1:
            sleep(pause)
    return tally


@dataclass(frozen=True)
class Status:
    """Where refreshing stands: entries still migrated, outcomes logged since `since`, the mean
    seconds a parse took, and when the rest would be done at that pace."""

    pending: int
    outcomes: dict[str, int]
    seconds: float | None
    done_by: datetime | None


def status(cache_dir: Path, since: float = 0.0, now: datetime | None = None) -> Status:
    """`Status` from the migrated entries and the log; `done_by` only once a parse finished."""
    log = work_dir(cache_dir) / "log.jsonl"
    rows = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    rows = [r for r in rows if r["at"] >= since]
    parsed = [r["seconds"] for r in rows if r["outcome"] in ("same", "differ")]
    pending = len(read_ledger(cache_dir))
    seconds = sum(parsed) / len(parsed) if parsed else None
    done_by = None
    if seconds is not None:
        done_by = datetime.fromtimestamp((now or datetime.now()).timestamp() + seconds * pending)
    return Status(
        pending, dict(sorted(Counter(r["outcome"] for r in rows).items())), seconds, done_by
    )


def worker_pid(cache_dir: Path) -> int | None:
    """The running worker's pid, None when there is none (a pid file left by one that died
    counts as none)."""
    kept = work_dir(cache_dir) / "worker.pid"
    if not kept.exists():
        return None
    pid = int(kept.read_text().split()[0])
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    return pid
