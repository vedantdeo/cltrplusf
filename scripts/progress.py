"""A long run's progress by pages: its plan as the first line, one line per finished document, the
pages a minute so far, and when the pages left would be done at that rate."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path


@dataclass(frozen=True)
class Done:
    """A finished document: its id, pages, the seconds it took, whether it went well, and when
    it finished (a POSIX time)."""

    doc_id: str
    pages: int
    seconds: float
    ok: bool
    finished: float


def plan(path: Path, planned: Iterable[tuple[str, int]]) -> None:
    """A run's documents and their pages, in the order it will take them, as its first line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"doc_id": d, "pages": n} for d, n in planned]
    path.write_text(json.dumps({"planned": rows}) + "\n", encoding="utf-8")


def read_plan(path: Path) -> list[tuple[str, int]]:
    """A run's planned documents and pages; none when it kept no plan."""
    first = path.read_text(encoding="utf-8").partition("\n")[0]
    try:
        rows = json.loads(first)["planned"]
        return [(str(r["doc_id"]), int(r["pages"])) for r in rows]
    except (ValueError, KeyError, TypeError):
        return []


def append(path: Path, done: Done) -> None:
    """One finished document, added as a line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(asdict(done)) + "\n")


def read(path: Path) -> list[Done]:
    """A run's finished documents in the order they finished; a line cut short is skipped."""
    out: list[Done] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
            out.append(
                Done(
                    str(row["doc_id"]),
                    int(row["pages"]),
                    float(row["seconds"]),
                    bool(row["ok"]),
                    float(row["finished"]),
                )
            )
        except (ValueError, KeyError, TypeError):
            continue
    return out


def pages_a_minute(done: Iterable[Done], started: float) -> float | None:
    """Pages finished a minute since `started`, failures included; None before the first."""
    finished = list(done)
    if not finished:
        return None
    elapsed = max(d.finished for d in finished) - started
    return sum(d.pages for d in finished) / (elapsed / 60) if elapsed > 0 else None


def finish(rate: float | None, pages_left: int, now: datetime) -> datetime | None:
    """When `pages_left` would be done at `rate` pages a minute from `now`; None without a rate."""
    if not rate:
        return None
    return now + timedelta(minutes=pages_left / rate)


def line(done: Done, k: int, n: int, rate: float | None, eta: datetime | None) -> str:
    """A finished document as the run's log prints it."""
    outcome = "ok" if done.ok else "FAILED"
    pace = f", {rate:.0f} pages/min" if rate else ""
    end = f", done ~{eta:%H:%M}" if eta else ""
    return f"[{k}/{n}] {done.doc_id}: {outcome}, {done.pages} pages, {done.seconds:.0f}s{pace}{end}"
