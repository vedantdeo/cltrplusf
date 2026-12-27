"""Score `cltrplusf.tables` on the filed PDFs: numbers kept, and the hand labels for wrapped labels
and nesting, tuned and held out apart; with `--all`, every table of every
born-digital PDF for numbers, words and signs kept, totals that add up, value cells mixed, and
value columns piled or headless; each full run compared with the set's previous one. Free: no
model, no API.

    uv run python scripts/table_eval.py            # the labelled tables
    uv run python scripts/table_eval.py --all      # every born-digital table too
    uv run python scripts/table_eval.py --compare  # the latest full run against the one before

Reads Docling's cached readings only, and refuses a PDF without one rather than parse it.
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import re
import sys
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import cast

from docling_core.types.doc.document import DoclingDocument

from cltrplusf import corpus, filed, parse, preparse, rendering, twins
from cltrplusf.config import EVAL_WORKERS
from cltrplusf.geometry import Box, box_of
from cltrplusf.tables import Cell, Row, Table, lines, rules
from cltrplusf.tables.columns import DOCLING_DEPARTURES, docling_departed, docling_disagrees
from cltrplusf.tables.nest import addends, adds_up, closer
from cltrplusf.tables.prior import states_prior_in_brackets
from cltrplusf.tables.read import (
    TableArgs,
    cells_of,
    furniture_boxes,
    reading_fingerprint,
    running_lines,
    sources,
)
from cltrplusf.tables.read import read_box as box_read
from cltrplusf.tables.read import read_chain as chain_read
from cltrplusf.tables.render import grid_rows
from cltrplusf.tables.rows import Line, read_line
from cltrplusf.tables.states import Given

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))  # the eval modules

from quality import fingerprint as eval_fingerprint  # noqa: E402
from quality import grid_lost, header_columns, kept_signs, kept_words, mixed_cells  # noqa: E402
from samples import (  # noqa: E402
    COUNTS,
    FAILURES,
    Inputs,
    Key,
    Record,
    compare,
    latest_run,
    read_inputs,
    read_run,
    read_sample,
    run_deltas,
    runs_of,
    stale,
    worst,
    write_inputs,
    write_run,
    write_sample,
)

REFERENCE = Path(__file__).resolve().parents[1] / "evals" / "reference" / "tables"
SAMPLES = REFERENCE / "samples"
RUNS = Path(__file__).resolve().parents[1] / "evals" / "reports"
SETS = ("verify", "holdout")  # the filed PDFs tuned on, and those only ever scored
SET = "verify"
VERIFY = corpus.CORPUS_DIR / SET
_SEP = re.compile(r"(?<=\d),(?=\d{2,3}(?!\d))")


def doc_id_of(name: str) -> str:
    """A filed PDF's name in the parse cache, as aigent names it: `verify-annual-ITC-FY25`."""
    path = Path(name)
    return f"{SET}-{path.parent.name}-{path.stem}"


def use(name: str) -> None:
    """Score the filed PDFs of set `name` from here on."""
    global SET, VERIFY
    SET, VERIFY = name, corpus.CORPUS_DIR / name


def reading(name: str) -> DoclingDocument | None:
    """Docling's cached reading of a filed PDF; None when it has none, rather than parse it."""
    return corpus.cached_reading(VERIFY / name, doc_id_of(name))


def inputs_on(
    name: str, pages: set[int] | None = None, parsed: DoclingDocument | None = None
) -> Iterator[Inputs]:
    """What each Docling table of a PDF (on printed `pages`, when given) is read from, keyed by the
    page it prints on and its index among that page's tables, in the copy's page order;
    `parsed` its Docling reading, when already loaded."""
    parsed = parsed or reading(name)
    if parsed is None:
        raise LookupError(f"{name} has no cached Docling reading; parse it in aigent first")
    printed = preparse.printed_pages(VERIFY / name)
    items = [
        i
        for i in rendering.tables_of(parsed, printed)
        if pages is None or printed.get(i.prov[0].page_no, i.prov[0].page_no) in pages
    ]
    wanted = sorted({i.prov[0].page_no for i in items})
    prior = states_prior_in_brackets(parsed)
    found = sources(VERIFY / name, wanted)
    furniture = furniture_boxes(parsed)
    running = tuple(sorted(running_lines(parsed)))
    seen: Counter[int] = Counter()
    for item in items:
        page = item.prov[0].page_no
        shown = printed.get(page, page)
        k = seen[shown]
        seen[shown] += 1
        height = parsed.pages[page].size.height
        box = box_of(parsed, item)
        yield Inputs(
            (name, shown, k),
            box,
            tuple(cells_of(item, height)),
            tuple(found.words.get(page, [])),
            tuple(found.glyphs.get(page, [])),
            prior,
            tuple(found.rules.get(page, ())),
            tuple(found.fills.get(page, ())),
            tuple(furniture.get(page, ())),
            running,
            None if page == shown else page,
        )


def args_of(i: Inputs, given: Given | None = None) -> TableArgs:
    return TableArgs(
        i.copy_page,
        i.box,
        i.cells,
        i.words,
        i.glyphs,
        i.prior,
        i.rules,
        i.fills,
        given,
        i.furniture,
        frozenset(i.running),
    )


def read(i: Inputs, given: Given | None = None) -> list[Table]:
    """The tables one box holds, read alone (`tables.read.read_box`)."""
    return box_read(args_of(i, given))


def first(i: Inputs) -> Table | None:
    """The table a box opens on, read alone."""
    return next(iter(read(i)), None)


def read_chain(
    inputs: Sequence[Inputs], given: Mapping[Key, Given] | None = None
) -> list[list[Table]]:
    """The tables of each box read in one go, top to bottom, a lower one carrying context (its
    header, its unit) from those above (`tables.read.read_chain`), each with what is `given` for
    it."""
    given = given or {}
    return chain_read([args_of(i, given.get(i.key)) for i in inputs])


def keyed(
    inputs: Sequence[Inputs], reads: Sequence[Sequence[Table]]
) -> Iterator[tuple[Key, Inputs, Table]]:
    """Each table read with its key: a box's first under the box's own, the tables below it in the
    box under the next indexes free on its page, so no other box's key moves."""
    free = Counter[tuple[str, int]]()
    for i in inputs:
        free[i.key[:2]] = max(free[i.key[:2]], i.key[2] + 1)
    for i, tables in zip(inputs, reads, strict=True):
        for k, table in enumerate(tables):
            key = i.key
            if k:
                key = (*i.key[:2], free[i.key[:2]])
                free[i.key[:2]] += 1
            yield key, i, table


def boxed(table: Table, page: int, box: Box) -> Table:
    """The part of a joined table opening in this box of a page: the table itself, or the part
    continuing it there."""
    return next((p for p in table.parts if p.page == page and p.box[:3] == box[:3]), table)


def tables_on(
    name: str, pages: set[int] | None = None
) -> Iterator[tuple[int, int, Table | None, list[Cell]]]:
    """Each Docling table of a PDF (on `pages`, when given) read from its words: page, its index
    among that page's tables, the table, and Docling's cells for it."""
    for i in inputs_on(name, pages):
        yield i.key[1], i.key[2], first(i), list(i.cells)


def runs(text: str) -> list[str]:
    return re.findall(r"\d+", _SEP.sub("", text))


def kept(table: Table) -> tuple[int, int]:
    """Digit runs the table's printed lines hold, and how many its headers and cells lost."""
    printed = Counter(r for line in table.lines for p in line for r in runs(p.text))
    heads = [line for k in range(len(table.blocks) or 1) for line in table.block_header(k)]
    held = Counter(r for line in heads for p in line for r in runs(p.text))
    for row in table.rows:
        for t in row.cells.values():
            held.update(runs(t))
    return sum(printed.values()), sum((printed - held).values())


def parents(table: Table) -> list[int]:
    at = {id(r): i for i, r in enumerate(table.rows)}
    out = [-1] * len(table.rows)

    def walk(node: Row, pid: int) -> None:
        for c in node.children:
            out[at[id(c)]] = pid
            if c.children:
                walk(c, at[id(c)])
                if c.total is not None:
                    out[at[id(c.total)]] = at[id(c)]

    walk(table.root, -1)
    return out


def totals(table: Table) -> tuple[int, int]:
    """Totals the tree can test, and how many of them add up."""
    tested = ok = 0

    def walk(node: Row) -> None:
        nonlocal tested, ok
        kids = node.children
        for i, c in enumerate(kids):
            if c.children:
                if c.total is not None:
                    got = adds_up(addends(c), c.total)
                    if got is not None:
                        tested, ok = tested + 1, ok + got
                walk(c)
            elif closer(c):
                last = max([j for j in range(i) if closer(kids[j])], default=-1)
                scope = Row("", {}, {}, 0.0, False, [], children=kids[last + 1 : i])
                got = adds_up(addends(scope), c)
                if got is not None:
                    tested, ok = tested + 1, ok + got

    walk(table.root)
    return tested, ok


def labelled() -> dict[str, Counter[str]]:
    wraps = json.loads((REFERENCE / "wraps.json").read_text())["lines"]
    nesting = json.loads((REFERENCE / "nesting.json").read_text())["tables"]
    pages: dict[str, set[int]] = {}
    for r in [*wraps, *nesting]:
        pages.setdefault(r["name"], set()).add(r["page"])
    tables: dict[tuple[str, int, int], Table | None] = {}
    for name, ps in sorted(pages.items()):
        found = doc_inputs(name)  # kept per document, shared with the full run
        if found is None:
            raise LookupError(f"{name} has no cached Docling reading; parse it in aigent first")
        tables.update((i.key, first(i)) for i in found if i.key[1] in ps)
    score: dict[str, Counter[str]] = {}
    for r in wraps:
        t = tables.get((r["name"], r["page"], r["table"]))
        c = score.setdefault(f"wrap {r['split']}", Counter())
        if t is None or r["line"] < len(t.header):
            c["unreachable"] += 1
            continue
        body = _body_lines(t)
        i = r["line"] - len(t.header)
        if i >= len(body) or body[i].values or not body[i].label:
            c["unreachable"] += 1
            continue
        c["n"] += 1
        c["ok"] += r["wrap"] in _wraps(t, r["line"])
    for r in nesting:
        t = tables.get((r["name"], r["page"], r["table"]))
        c = score.setdefault(f"nesting {r['split']}", Counter())
        if t is None or [x.label for x in t.rows[: len(r["rows"])]] != r["rows"]:
            c["rows differ"] += 1
            continue
        got = parents(t)[: len(r["parents"])]
        c["n"] += len(r["parents"])
        c["ok"] += sum(a == b for a, b in zip(got, r["parents"], strict=True))
    return score


def _wraps(table: Table, line: int) -> set[str]:
    """Where a printed line's row goes on: up, down or both; none when the line is a whole row."""
    row = next((r.lines for r in table.rows if line in r.lines), [])
    beside = {"up": line - 1, "down": line + 1}
    return {way for way, n in beside.items() if n in row} or {"none"}


def _body_lines(table: Table) -> list[Line]:
    return [read_line(line, table.label_right) for line in table.lines[table.header_lines :]]


def score(name: str, page: int, k: int, t: Table, cells: list[Cell]) -> Record:
    """One table's record: where it is, and every count `samples.COUNTS` names."""
    printed, lost = kept(t)
    tested, ok = totals(t)
    head, body = grid_rows(t)
    values, figures, words_in = mixed_cells(t)
    columns, piled, headless = header_columns(head, body)
    words, words_lost = kept_words(t)
    signs, signs_lost = kept_signs(t)
    record: Record = {
        "name": name,
        "page": page,
        "table": k,
        "kind": t.kind,
        "printed": printed,
        "lost": lost,
        "words": words,
        "words lost": words_lost,
        "grid lost": grid_lost(t, (*head, *body)),
        "signs": signs,
        "signs lost": signs_lost,
        "tested": tested,
        "ok": ok,
        "values": values,
        "mixed figures": figures,
        "mixed words": words_in,
        "columns": columns,
        "piled": piled,
        "headless": headless,
        "disagree": int(docling_disagrees(t.columns, cells, t.departures)),
        "departed": docling_departed(cells, t.departures),
    }
    return record


def report(records: list[Record], unread: int) -> None:
    tally: Counter[str] = Counter()
    for r in records:
        tally.update({k: int(cast(int, r[k])) for k in COUNTS})
    share = tally["ok"] / max(tally["tested"], 1)
    lost = f"{tally['lost']} of {tally['printed']} numbers lost"
    print(f"born-digital: {len(records)} tables; {lost}; {unread} PDFs unread")
    print(f"totals that add up: {tally['ok']}/{tally['tested']} ({share:.1%})")
    values, columns = max(tally["values"], 1), max(tally["columns"], 1)
    print(f"words lost: {tally['words lost']} of {tally['words']}")
    print(f"words lost from the printed grid: {tally['grid lost']} of {tally['words']}")
    print(f"figures lost or sign flipped: {tally['signs lost']} of {tally['signs']}")
    for what in ("mixed figures", "mixed words"):
        print(f"value cells {what}: {tally[what]}/{tally['values']} ({tally[what] / values:.2%})")
    print(f"tables whose columns Docling counts otherwise: {tally['disagree']}/{len(records)}")
    known = ", ".join(sorted(DOCLING_DEPARTURES))
    print(f"Docling column lines left out by decision ({known}): {tally['departed']}")
    for what in ("piled", "headless"):
        print(
            f"value columns {what}: {tally[what]}/{tally['columns']} ({tally[what] / columns:.2%})"
        )


def doc_inputs(name: str) -> list[Inputs] | None:
    """Every table's inputs in one PDF of the set in use, read from it once and kept per document
    under the hash of the code reading them; None when it has no cached Docling reading."""
    stamp = hashlib.sha256(inputs_fingerprint().encode()).hexdigest()[:12]
    folder = RUNS / f"inputs-full-{SET}"
    doc = doc_id_of(name)
    kept = folder / f"{doc}-{stamp}.json.gz"
    if kept.exists():
        return read_inputs(kept)
    parsed = reading(name)
    if parsed is None:
        return None
    found = list(inputs_on(name, parsed=parsed))
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"{doc}-*.json.gz"):
        old.unlink()
    write_inputs(kept, found)
    return found


def doc_records(job: tuple[str, str]) -> list[Record] | None:
    """One PDF's records in set `job[0]`, for a worker process; None when it has no reading."""
    use(job[0])
    found = doc_inputs(job[1])
    if found is None:
        return None
    out: list[Record] = []
    for key, i, t in keyed(found, read_chain(found)):
        own = boxed(t, i.copy_page, i.box) if key == i.key else t  # each box on its own reading
        out.append(score(*key, own, list(i.cells)))
    return out


def full_run(workers: int = EVAL_WORKERS) -> None:
    """Every born-digital table of the set, its PDFs read in `workers` processes (one: in this
    one) and its records, in document order, written as the set's latest full run."""
    manifest = json.loads((VERIFY / "manifest.json").read_text())
    names = [
        name
        for name, entry in sorted(manifest.items())
        if entry.get("format") == "pdf" and not entry.get("ocr_pages")
    ]
    jobs = [(SET, name) for name in names]
    records: list[Record] = []
    unread = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        done = pool.map(doc_records, jobs) if workers > 1 else map(doc_records, jobs)
        for name, found in zip(names, done, strict=True):
            if found is None:
                unread += 1
                print(f"{name}: no cached Docling reading", flush=True)
                continue
            records.extend(found)
            print(name, flush=True)
    path = RUNS / f"tables-{SET}-{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    write_run(path, run_fingerprint(), records)
    report(records, unread)
    print(f"records: {path}")
    compare_runs()


def compare_runs(shown: int = 10) -> None:
    """The set's latest full run against the one before it: each metric's failures, the tables
    failing more, tables that changed kind, and tables only one run read."""
    found = runs_of(RUNS, SET)
    if len(found) < 2:
        print(f"no earlier full run of {SET} to compare with")
        return
    (_, before), (_, after) = read_run(found[-2]), read_run(found[-1])
    d = run_deltas(before, after)
    print(f"{found[-1].name} against {found[-2].name}:")
    for metric, (old, new) in d.totals.items():
        moved = f"new: {new}" if old is None else f"{old} -> {new} ({new - old:+d})"
        print(f"  {metric:14} {moved}")
    print(f"  tables: {len(d.worse)} worse, {d.better} better; {len(d.flips)} changed kind")
    for delta in sorted(d.worse, key=lambda x: (x.before - x.after, x.key))[:shown]:
        name, page, k = delta.key
        print(
            f"    WORSE  {delta.metric:14} {delta.before:4} -> {delta.after:<4} {name} p{page} #{k}"
        )
    for (name, page, k), old_kind, new_kind in d.flips[:shown]:
        print(f"    KIND   {old_kind} -> {new_kind} {name} p{page} #{k}")
    for label, keys in (("GONE", d.gone), ("NEW", d.new)):
        for name, page, k in keys[:shown]:
            print(f"    {label:6} {name} p{page} #{k}")


def sample_inputs(sample: str, keys: list[Key]) -> list[Inputs]:
    """A sample's inputs, kept (`kept_inputs`) under the hash of its sample file."""
    return kept_inputs(sample, (SAMPLES / f"{sample}.json").read_bytes(), keys)


def inputs_fingerprint() -> str:
    """The code deciding a table's inputs: Docling's parse and its twins, the words, the lines, the
    rules, and how they are gathered (`inputs_on`)."""
    reading = parse.fingerprint() + filed.words_fingerprint() + inspect.getsource(lines)
    gathered = inspect.getsource(inputs_on) + twins.placing_fingerprint()
    gathered += preparse.spread_fingerprint() + inspect.getsource(
        sys.modules["cltrplusf.tables.read"]
    )
    return reading + inspect.getsource(rules) + gathered


def kept_inputs(sample: str, body: bytes, keys: list[Key]) -> list[Inputs]:
    """The inputs of these tables of the set in use, read from their PDFs once and kept under the
    hash of `body` (what names the tables) and of the code reading them; a key whose table index
    is -1 takes every table on its page."""
    stamp = hashlib.sha256(body + inputs_fingerprint().encode()).hexdigest()[:12]
    kept = RUNS / f"inputs-{sample}-{stamp}.json.gz"
    if kept.exists():
        return read_inputs(kept)
    pages: dict[str, set[int]] = {}
    for name, page, _ in keys:
        pages.setdefault(name, set()).add(page)
    wanted = set(keys)
    found = [
        i
        for name, ps in sorted(pages.items())
        for i in inputs_on(name, ps)
        if i.key in wanted or (i.key[0], i.key[1], -1) in wanted
    ]
    for old in RUNS.glob(f"inputs-{sample}-*.json.gz"):
        old.unlink()
    write_inputs(kept, found)
    return found


def sampled(sample: str, keys: list[Key]) -> dict[Key, Record]:
    """The records of a sample's tables, read from its kept inputs."""
    out: dict[Key, Record] = {}
    for i in sample_inputs(sample, keys):
        t = first(i)
        if t is not None:
            out[i.key] = score(*i.key, t, list(i.cells))
    return out


def fast_run(sample: str) -> None:
    """A sample's tables scored now, beside the set's latest full run, table by table."""
    body = json.loads((SAMPLES / f"{sample}.json").read_text())
    use(str(body["set"]))
    latest = latest_run(RUNS, SET)
    if latest is None:
        raise SystemExit(f"no full run of {SET} yet: run with --all first")
    fingerprint, before = read_run(latest)
    after = sampled(sample, read_sample(SAMPLES / f"{sample}.json"))
    keys = sorted(after)
    deltas = compare(before, after, keys)
    better = sum(d.after < d.before for d in deltas)
    worse = [d for d in deltas if d.after > d.before]
    for d in deltas:
        mark = "better" if d.after < d.before else "WORSE "
        name, page, k = d.key
        print(f"  {mark} {d.metric:8} {d.before:4} -> {d.after:<4} {name} p{page} #{k}")
    stale = "" if fingerprint == run_fingerprint() else " (the reading has changed since)"
    print(f"{sample}: {len(keys)} tables against {latest.name}{stale}")
    print(f"{better} better, {len(worse)} worse, {len(keys)} tables")
    report(list(after.values()), 0)
    if any(d.metric in ("numbers", "words", "signs", "grid") for d in worse):
        raise SystemExit("a sampled table lost words, numbers or signs")


def make_sample(sample: str, metric: str, n: int) -> None:
    """A sample of the set's `n` tables failing `metric` most in its latest full run."""
    latest = latest_run(RUNS, SET)
    if latest is None:
        raise SystemExit(f"no full run of {SET} yet: run with --all first")
    _, records = read_run(latest)
    keys = worst(records.values(), metric, n)
    write_sample(SAMPLES / f"{sample}.json", SET, latest.name, metric, keys)
    print(f"{sample}: {len(keys)} tables failing {metric} most, from {latest.name}")


def run_fingerprint() -> str:
    """What a full run scores: the tables reading, the pre-parse and its twins, parse and words
    beneath, and the eval code that scores it."""
    parts = (
        reading_fingerprint(),
        preparse.fingerprint(),
        preparse.copy_fingerprint(),
        preparse.spread_fingerprint(),
        twins.placing_fingerprint(),
        parse.fingerprint(),
        eval_fingerprint(),
    )
    joined = "|".join((*parts, filed.words_fingerprint()))
    return hashlib.sha256(joined.encode()).hexdigest()[:12]


def check_stamp() -> None:
    """Refuses (exit 1) when a set's latest full run scored another reading than the code's."""
    now = run_fingerprint()
    behind = stale(RUNS, SETS, now)
    if behind:
        raise SystemExit(f"no full run of this reading ({now}) for {', '.join(behind)}")
    print(f"full runs current for {', '.join(SETS)} ({now})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Score cltrplusf.tables on the filed PDFs. Free.")
    parser.add_argument("--all", action="store_true", help="every born-digital table, recorded")
    parser.add_argument("--set", choices=SETS, default="verify", help="the filed PDFs to score")
    parser.add_argument("--sample", help="score a sample's tables against the latest full run")
    parser.add_argument("--make-sample", help="cut a sample of the worst tables of a full run")
    parser.add_argument("--metric", choices=sorted(FAILURES), help="--make-sample: by which")
    parser.add_argument("--n", type=int, default=50, help="--make-sample: how many tables")
    parser.add_argument("--check-stamp", action="store_true", help="refuse a stale full run")
    parser.add_argument(
        "--compare", action="store_true", help="the latest full run against its previous one"
    )
    args = parser.parse_args()
    use(args.set)
    if args.check_stamp:
        check_stamp()
        return
    if args.compare:
        compare_runs()
        return
    if args.sample:
        fast_run(args.sample)
        return
    if args.make_sample:
        if args.metric is None:
            raise SystemExit("give --metric")
        make_sample(args.make_sample, args.metric, args.n)
        return
    if SET == "verify":
        for what, c in sorted(labelled().items()):
            extra = ", ".join(f"{k} {v}" for k, v in c.items() if k not in ("n", "ok"))
            share = c["ok"] / max(c["n"], 1)
            print(f"{what:18} {c['ok']}/{c['n']} ({share:.1%})" + (f"  {extra}" if extra else ""))
        import gold_grids  # here, not at the top: it imports this script

        gold_grids.report(gold_grids.scores())
    if args.all:
        full_run()


if __name__ == "__main__":
    main()
