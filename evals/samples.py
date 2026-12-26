"""Per-table eval records and samples of the worst tables: a full run's records, a sample of the
tables failing a metric most, a fast run on a sample compared table by table with the full run's
records, and one full run compared with the one before it."""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

from cltrplusf.geometry import Word
from cltrplusf.pages import Glyph
from cltrplusf.tables.model import Box, Cell, Rule

Record = dict[str, object]  # name, page, table, kind, then each metric's count
Key = tuple[str, int, int]  # a filed PDF's name, its page, the table's index on the page

COUNTS = (
    "printed",
    "lost",
    "words",
    "words lost",
    "grid lost",
    "signs",
    "signs lost",
    "tested",
    "ok",
    "values",
    "mixed figures",
    "mixed words",
    "columns",
    "piled",
    "headless",
    "disagree",
    "departed",
)
FAILURES: dict[
    str, tuple[str, str | None]
] = {  # a metric's failures: a count, or a total less passes
    "disagree": ("disagree", None),
    "grid": ("grid lost", None),
    "headless": ("headless", None),
    "mixed-figures": ("mixed figures", None),
    "mixed-words": ("mixed words", None),
    "numbers": ("lost", None),
    "piled": ("piled", None),
    "signs": ("signs lost", None),
    "totals": ("tested", "ok"),
    "words": ("words lost", None),
}


def key_of(record: Mapping[str, object]) -> Key:
    return (str(record["name"]), int(cast(int, record["page"])), int(cast(int, record["table"])))


def failures(record: Mapping[str, object], metric: str) -> int:
    """How many times a table fails a metric of `FAILURES`."""
    total, passed = FAILURES[metric]
    count = int(cast(int, record.get(total, 0)))
    return count - int(cast(int, record.get(passed, 0))) if passed else count


def write_run(path: Path, fingerprint: str, records: Iterable[Record]) -> None:
    """A full run's records, one table a line in key order, after a line holding the fingerprint
    of the reading they score."""
    ordered = sorted(records, key=key_of)
    lines = [json.dumps({"fingerprint": fingerprint})]
    fields = ("name", "page", "table", "kind", *COUNTS)
    lines += [json.dumps({k: r[k] for k in fields}) for r in ordered]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_run(path: Path) -> tuple[str, dict[Key, Record]]:
    """A full run's fingerprint and its records by key."""
    first, *rest = path.read_text(encoding="utf-8").splitlines()
    records = [cast(Record, json.loads(line)) for line in rest if line]
    return str(json.loads(first)["fingerprint"]), {key_of(r): r for r in records}


def runs_of(runs: Path, filed_set: str) -> list[Path]:
    """A set's full runs in `runs`, oldest first."""
    return sorted(runs.glob(f"tables-{filed_set}-*.jsonl"))


def latest_run(runs: Path, filed_set: str) -> Path | None:
    """The newest full run's records of a set of filed PDFs in `runs`; None when there is none."""
    found = runs_of(runs, filed_set)
    return found[-1] if found else None


def stale(runs: Path, filed_sets: Sequence[str], fingerprint: str) -> list[str]:
    """The sets whose latest full run scored another reading than `fingerprint`, or none."""
    out: list[str] = []
    for name in filed_sets:
        latest = latest_run(runs, name)
        if latest is None or read_run(latest)[0] != fingerprint:
            out.append(name)
    return out


def worst(records: Iterable[Record], metric: str, n: int) -> list[Key]:
    """The `n` tables failing `metric` most, ties in key order, then sorted by key."""
    failing = [r for r in records if failures(r, metric) > 0]
    failing.sort(key=lambda r: (-failures(r, metric), key_of(r)))
    return sorted(key_of(r) for r in failing[:n])


def write_sample(path: Path, filed_set: str, source: str, metric: str, keys: Iterable[Key]) -> None:
    """A sample: its set of filed PDFs, the run it was cut from, by which metric, and its tables
    sorted by key; a table index of -1 takes every table on its page."""
    tables = [{"name": a, "page": b, "table": c} for a, b, c in sorted(set(keys))]
    body = {"set": filed_set, "source": source, "metric": metric, "tables": tables}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8")


def read_sample(path: Path) -> list[Key]:
    body = cast(dict[str, list[dict[str, object]]], json.loads(path.read_text(encoding="utf-8")))
    return [key_of(t) for t in body["tables"]]


@dataclass(frozen=True)
class Delta:
    """A sampled table's failures on one metric, in the full run and now."""

    key: Key
    metric: str
    before: int
    after: int


def compare(
    before: Mapping[Key, Record],
    after: Mapping[Key, Record],
    keys: Sequence[Key],
    metrics: Sequence[str] = tuple(FAILURES),
) -> list[Delta]:
    """Each sampled table's failures on every metric of `metrics` that moved, before and after; a
    table the full run lacks counts as failing nothing before."""
    out: list[Delta] = []
    for key in keys:
        old, new = before.get(key, {}), after.get(key, {})
        for metric in metrics:
            a, b = failures(old, metric), failures(new, metric)
            if a != b:
                out.append(Delta(key, metric, a, b))
    return out


@dataclass(frozen=True)
class RunDeltas:
    """One full run against the one before it: each metric's failures in all (`before` None for a
    metric the older run did not count), the tables failing more, tables that changed kind, and
    tables only one run read."""

    totals: dict[str, tuple[int | None, int]]
    worse: list[Delta]
    better: int
    flips: list[tuple[Key, str, str]]
    gone: list[Key]
    new: list[Key]


def run_deltas(before: Mapping[Key, Record], after: Mapping[Key, Record]) -> RunDeltas:
    """`after` against `before`, table by table over the tables both read."""
    counted = {k for r in before.values() for k in r}
    metrics = [m for m in FAILURES if FAILURES[m][0] in counted or not before]
    both = sorted(set(before) & set(after))
    totals: dict[str, tuple[int | None, int]] = {
        m: (
            sum(failures(r, m) for r in before.values()) if m in metrics else None,
            sum(failures(r, m) for r in after.values()),
        )
        for m in FAILURES
    }
    deltas = compare(
        {k: before[k] for k in both}, {k: after[k] for k in both}, both, metrics=metrics
    )
    flips = [
        (k, str(before[k]["kind"]), str(after[k]["kind"]))
        for k in both
        if "kind" in before[k] and before[k]["kind"] != after[k].get("kind")
    ]
    return RunDeltas(
        totals,
        [d for d in deltas if d.after > d.before],
        sum(d.after < d.before for d in deltas),
        flips,
        sorted(set(before) - set(after)),
        sorted(set(after) - set(before)),
    )


@dataclass(frozen=True)
class Inputs:
    """What `read_table` reads one table from, none of it decided by `tables`: its key, box,
    Docling's cells, its page's words and glyphs, whether its document states the brackets note,
    its page's drawn lines and shaded areas, the boxes Docling reads as its furniture, and what
    its document repeats at its pages' edges; `read_on` the page of the pre-parse's copy it was
    read on, where that is not its key's."""

    key: Key
    box: Box
    cells: tuple[Cell, ...]
    words: tuple[Word, ...]
    glyphs: tuple[Glyph, ...]
    prior: bool
    rules: tuple[Rule, ...] = ()
    fills: tuple[Box, ...] = ()
    furniture: tuple[Box, ...] = ()
    running: tuple[str, ...] = ()
    read_on: int | None = None

    @property
    def copy_page(self) -> int:
        """The page of the pre-parse's copy the table was read on."""
        return self.key[1] if self.read_on is None else self.read_on


def write_inputs(path: Path, inputs: Iterable[Inputs]) -> None:
    """A sample's inputs, gzipped, in key order."""
    rows = [asdict(i) for i in sorted(inputs, key=lambda i: i.key)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(rows).encode()))


def read_inputs(path: Path) -> list[Inputs]:
    rows = cast(list[dict[str, list[object]]], json.loads(gzip.decompress(path.read_bytes())))
    out: list[Inputs] = []
    for r in rows:
        a, b, c = cast(list[object], r["key"])
        x0, y0, x1, y1 = cast(list[float], r["box"])
        out.append(
            Inputs(
                (str(a), int(cast(int, b)), int(cast(int, c))),
                (x0, y0, x1, y1),
                tuple(_cell(cast(dict[str, object], c)) for c in r["cells"]),
                tuple(_word(cast(list[object], w)) for w in r["words"]),
                tuple(
                    (float(g[0]), float(g[1]), bool(g[2]), float(g[3]), int(g[4]))
                    for g in cast(list[list[float]], r["glyphs"])
                ),
                bool(r["prior"]),
                tuple(_rule(cast(dict[str, object], d)) for d in r.get("rules", [])),
                tuple(_box(f) for f in r.get("fills", [])),
                tuple(_box(f) for f in r.get("furniture", [])),
                tuple(str(t) for t in r.get("running", [])),
                cast(int | None, r.get("read_on")),
            )
        )
    return out


def _rule(d: dict[str, object]) -> Rule:
    return Rule(
        bool(d["horizontal"]),
        float(cast(float, d["at"])),
        float(cast(float, d["start"])),
        float(cast(float, d["end"])),
    )


def _box(values: object) -> Box:
    x0, y0, x1, y1 = cast(list[float], values)
    return (x0, y0, x1, y1)


def _cell(c: dict[str, object]) -> Cell:
    return Cell(
        str(c["text"]),
        int(cast(int, c["row"])),
        int(cast(int, c["col"])),
        int(cast(int, c["row_end"])),
        int(cast(int, c["col_end"])),
        None if c["box"] is None else _box(c["box"]),
        bool(c["header"]),
    )


def _word(w: list[object]) -> Word:
    return (str(w[0]), _box(w[1]), bool(w[2]))
