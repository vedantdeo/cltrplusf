"""The gold grids: pick the tables to label, draft one from its page and the PDF's own words, review
the labels beside their pages, and score the reading against them. Free: no model, no API.

    uv run python scripts/gold_grids.py --select            # pick tables, add them unlabelled
    uv run python scripts/gold_grids.py --draft NAME:PAGE:K  # its page image and printed words
    uv run python scripts/gold_grids.py --review            # labels beside their pages, as HTML
    uv run python scripts/gold_grids.py --score             # GriTS per split
    uv run python scripts/gold_grids.py --check             # the gold's sanity checks
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import html
import inspect
import io
import json
import random
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

import table_eval as te

from cltrplusf.geometry import Box
from cltrplusf.pages import read_words
from cltrplusf.preparse import opened, printed_pages
from cltrplusf.tables import Table, render
from cltrplusf.tables.lines import lines_in
from cltrplusf.tables.model import Grid, GridCell
from cltrplusf.tables.states import Given

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))  # the eval modules

from gold import (  # noqa: E402
    GOLD,
    Gold,
    Key,
    Score,
    read_chains,
    read_gold,
    read_no_tables,
    score,
    title_score,
    unit_score,
    write_gold,
)
from gold_checks import (  # noqa: E402
    PAGE_CHECKS,
    Finding,
    Printed,
    accepted,
    file_findings,
    on_hold,
    page_findings,
    stale_acceptances,
    stale_holds,
)
from samples import Inputs  # noqa: E402

REVIEW = te.RUNS / "gold-review.html"
DRAFTS = te.RUNS / "gold"
QUOTA = {"verify": 35, "holdout": 15}  # tables per set; verify's are the tune split
RESULTS = {"verify": 8, "holdout": 0}  # of each set's quota, tables from quarterly results
SPLIT = {"verify": "tune", "holdout": "holdout"}
BODY_ROWS = (3, 40)  # a candidate's body rows, at least and at most
KINDS = ("totals", "spanning header", "figures", "text")  # taken in turn within a company
SEED = 7
SCALE = 2


@dataclass(frozen=True)
class Candidate:
    """A table that may be labelled: where it is, its company and its kind."""

    key: te.Key
    company: str
    kind: str


def kind_of(table: Table) -> str:
    """Which of `KINDS` a table is: a header of three lines or more, a total that adds up, a table
    of text, else plain figures."""
    if table.kind == "text":
        return "text"
    if table.header_lines >= 3:
        return "spanning header"
    return "totals" if te.totals(table)[1] else "figures"


def choose(candidates: Iterable[Candidate], quota: int, seed: int = SEED) -> list[te.Key]:
    """`quota` tables spread over companies (each its share, the first ones one more), each
    company's taken one kind at a time in `KINDS` order, at random within a kind; sorted."""
    by_company: dict[str, dict[str, list[te.Key]]] = defaultdict(lambda: defaultdict(list))
    for c in sorted(candidates, key=lambda c: c.key):
        by_company[c.company][c.kind].append(c.key)
    companies = sorted(by_company)
    if not companies:
        return []
    rng = random.Random(seed)
    share, extra = divmod(quota, len(companies))
    picked: list[te.Key] = []
    for n, company in enumerate(companies):
        pools = {k: rng.sample(v, len(v)) for k, v in by_company[company].items()}
        want = share + (n < extra)
        taken: list[te.Key] = []
        while len(taken) < want and any(pools.values()):
            for kind in KINDS:
                if pools.get(kind) and len(taken) < want:
                    taken.append(pools[kind].pop())
        picked.extend(taken)
    return sorted(picked)


def pick(found: Sequence[Candidate], quota: int, results: int) -> list[te.Key]:
    """`results` tables from quarterly results, the rest of `quota` from the other documents."""
    is_results = [c for c in found if c.key[0].startswith("results/")]
    others = [c for c in found if not c.key[0].startswith("results/")]
    taken = choose(is_results, results)
    return sorted([*taken, *choose(others, quota - len(taken))])


def merged(existing: Sequence[Gold], keys: Iterable[te.Key], split: str) -> list[Gold]:
    """The gold tables with `keys` added unlabelled; a table already there is left as it is."""
    have = {k for g in existing for k in g.keys}
    new = [Gold(n, p, t, split, Grid((), 0)) for n, p, t in keys if (n, p, t) not in have]
    return [*existing, *new]


def candidates(filed_set: str) -> list[Candidate]:
    """Every born-digital table of a set within `BODY_ROWS` body rows and two columns or more."""
    te.use(filed_set)
    manifest = json.loads((te.VERIFY / "manifest.json").read_text())
    out: list[Candidate] = []
    for name, entry in sorted(manifest.items()):
        if entry.get("format") != "pdf" or entry.get("ocr_pages") or te.reading(name) is None:
            continue
        company = name.split("/")[-1].split("-")[0]
        for page, k, table, _ in te.tables_on(name):
            if table is None or len(table.columns) < 3:
                continue
            if BODY_ROWS[0] <= len(table.rows) <= BODY_ROWS[1]:
                out.append(Candidate((name, page, k), company, kind_of(table)))
        print(name, flush=True)
    return out


def select() -> None:
    golds = (
        [g for g in read_gold() if g.grid.cells] if GOLD.exists() else []
    )  # unlabelled picks redone
    for filed_set, quota in QUOTA.items():
        found = candidates(filed_set)
        keys = pick(found, quota, RESULTS[filed_set])
        golds = merged(golds, keys, SPLIT[filed_set])
        kinds = Counter(c.kind for c in found if c.key in set(keys))
        print(f"{filed_set}: {len(keys)} picked of {len(found)} candidates; {dict(kinds)}")
    write_gold(golds)
    print(f"written: {GOLD}")


def _page_png(name: str, page: int, box: Box, top: float) -> bytes:
    """The copy's page (`_box`), upright, from `top` down to the table's foot, full width."""
    pdf = opened(te.VERIFY / name)
    try:
        image = pdf[page - 1].render(scale=SCALE).to_pil()
        crop = image.crop((0, int(top * SCALE), image.width, int((box[3] + 6) * SCALE)))
        out = io.BytesIO()
        crop.save(out, format="PNG")
        return out.getvalue()
    finally:
        pdf.close()


def _set_of(gold: Gold) -> str:
    """The filed set a gold table's PDF lives in: the one whose manifest lists it, else its
    split's (a holdout table may come from a training report, kept unopened since)."""
    return _listed().get(gold.name) or next(s for s, split in SPLIT.items() if split == gold.split)


@cache
def _listed() -> dict[str, str]:
    """Each filed PDF's name, and the set whose manifest lists it."""
    out: dict[str, str] = {}
    for filed_set in te.SETS:
        manifest = te.corpus.CORPUS_DIR / filed_set / "manifest.json"
        if manifest.exists():
            for name in json.loads(manifest.read_text()):
                out.setdefault(name, filed_set)
    return out


def _box(name: str, page: int, k: int) -> tuple[int, Box, float]:
    """The page of the pre-parse's copy a table was read on, its box there, and the top of what
    prints above it: the foot of the table above it on that page, else the page top."""
    on_page = {i.key[2]: i for i in te.inputs_on(name, {page})}
    own = on_page[k]
    above = (i.box[3] for i in on_page.values() if i is not own and i.copy_page == own.copy_page)
    return own.copy_page, own.box, max((y for y in above if y <= own.box[1] + 2), default=0.0)


def _copy_pages(path: Path, page: int) -> list[int]:
    """The pages of the pre-parse's copy that print a PDF's page: both halves of a double page."""
    printed = printed_pages(path)
    own = [] if page in printed else [page]
    return own + sorted(c for c, p in printed.items() if p == page)


def above_lines(words: Sequence[tuple[str, Box]], box: Box, top: float) -> list[str]:
    """The lines printed between `top` and the table's box, at any width: a page's heading and a
    table's unit note print there."""
    return printed_lines([(t, b) for t, b in words if top - 2 <= (b[1] + b[3]) / 2 < box[1]])


def box_lines(words: Sequence[tuple[str, Box]], box: Box) -> list[str]:
    """The lines printed across the table's box, at any width: a word outside its sides marked
    with a dagger, so nothing printed beside the table drops out of a draft."""
    rows = [
        (t if box[0] - 2 <= b[0] and b[2] <= box[2] + 2 else f"{t}†", b)
        for t, b in words
        if box[1] <= (b[1] + b[3]) / 2 <= box[3]
    ]
    return printed_lines(rows)


def printed_lines(words: Sequence[tuple[str, Box]]) -> list[str]:
    """The PDF's own words in printed lines, top to bottom, each word with its left x."""
    ordered = sorted(words, key=lambda w: ((w[1][1] + w[1][3]) / 2, w[1][0]))
    lines: list[list[tuple[str, Box]]] = []
    for w in ordered:
        middle = (w[1][1] + w[1][3]) / 2
        if lines and abs(middle - (lines[-1][0][1][1] + lines[-1][0][1][3]) / 2) <= 2.0:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [
        "  ".join(f"{t}@{b[0]:.0f}" for t, b in sorted(line, key=lambda w: w[1][0]))
        for line in lines
    ]


def draft(spec: str) -> None:
    name, page_s, k_s = spec.rsplit(":", 2)
    page, k = int(page_s), int(k_s)
    gold = next((g for g in read_gold() if g.key == (name, page, k)), None)
    te.use(_set_of(gold) if gold else "verify")
    copy_page, box, top = _box(name, page, k)
    DRAFTS.mkdir(parents=True, exist_ok=True)
    stem = f"{name.split('/')[-1][:-4]}-p{page}-t{k}"
    (DRAFTS / f"{stem}.png").write_bytes(_page_png(name, copy_page, box, top))
    words = [(t, b) for t, b, _ in read_words(te.VERIFY / name, [copy_page])[copy_page]]
    lines = [f"ABOVE  {line}" for line in above_lines(words, box, top)]
    (DRAFTS / f"{stem}.txt").write_text("\n".join([*lines, *box_lines(words, box)]) + "\n")
    print(DRAFTS / f"{stem}.png")
    print(DRAFTS / f"{stem}.txt")


def gold_html(gold: Gold) -> str:
    """A gold grid as an HTML table, spanning cells merged, header rows as headings."""
    at = {(c.row, c.col): c for c in gold.grid.cells}
    covered = {
        (r, c)
        for cell in gold.grid.cells
        for r in range(cell.row, cell.row + cell.rows)
        for c in range(cell.col, cell.col + cell.cols)
        if (r, c) != (cell.row, cell.col)
    }
    rows = 1 + max((c.row + c.rows - 1 for c in gold.grid.cells), default=-1)
    cols = 1 + max((c.col + c.cols - 1 for c in gold.grid.cells), default=-1)
    out = [
        f"<p>Title: {html.escape(gold.grid.title)}</p>" if gold.grid.title else "",
        f"<p>Unit: {html.escape(gold.grid.unit)}</p>" if gold.grid.unit else "",
        "<table>",
    ]
    for r in range(rows):
        out.append("<tr>")
        for c in range(cols):
            if (r, c) in covered:
                continue
            cell = at.get((r, c), GridCell(r, c, ""))
            tag = "th" if r < gold.grid.header else "td"
            span = f' rowspan="{cell.rows}"' * (cell.rows > 1) + f' colspan="{cell.cols}"' * (
                cell.cols > 1
            )
            text = html.escape(cell.text).replace("&lt;sup&gt;", "<sup>")
            out.append(f"<{tag}{span}>{text.replace('&lt;/sup&gt;', '</sup>')}</{tag}>")
        out.append("</tr>")
    out.append("</table>")
    out.extend(f"<p>{html.escape(n.mark)} {html.escape(n.text)}</p>" for n in gold.grid.notes)
    return "".join(out)


def review() -> None:
    parts = [
        "<!doctype html><meta charset='utf-8'><title>Gold grids</title><style>"
        "body{font:13px system-ui;margin:16px} section{display:flex;gap:16px;margin:24px 0;"
        "align-items:flex-start} img{max-width:48vw;border:1px solid #ccc}"
        "table{border-collapse:collapse} td,th{border:1px solid #999;padding:2px 5px;"
        "vertical-align:top} th{background:#eef}</style>"
    ]
    for gold in read_gold():
        if not gold.grid.cells:
            continue
        te.use(_set_of(gold))
        pngs = [_page_png(n, *_box(n, p, t)) for n, p, t in gold.keys]
        srcs = ["data:image/png;base64," + base64.b64encode(png).decode() for png in pngs]
        images = "".join(f"<img src='{src}'>" for src in srcs)
        parts.append(
            f"<h3>{html.escape(gold.name)} p{gold.page} t{gold.table} ({gold.split}, "
            f"{gold.grid.header} header rows)</h3>"
            f"<section><div>{images}</div>{gold_html(gold)}</section>"
        )
    REVIEW.write_text("".join(parts))
    print(REVIEW)


def given_for(gold: Gold) -> Given | None:
    """The gold title and unit printed outside the table's box; None when neither is."""
    title = gold.grid.title if gold.outside.title is not None else ""
    unit = gold.grid.unit if gold.outside.unit is not None else ""
    return Given(title, unit) if title or unit else None


def _tables_read(
    golds: Sequence[Gold], found: dict[Key, Inputs], given: dict[Key, Given]
) -> dict[Key, Table]:
    """Every gold table's reading, a chain's in one go, each with what is `given` for it; one
    continued over boxes read over all of them, as the reader joins them; one below another in its
    box under the key `table_eval.keyed` gives it."""
    tables: dict[Key, Table] = {}
    for chain in read_chains():
        keys = [k for k in chain.keys if k in found]
        inputs = [found[k] for k in keys]
        read = te.read_chain(inputs, given) if given else te.read_chain(inputs)
        tables.update((k, held[0]) for k, held in zip(keys, read, strict=True) if held)
    for gold in golds:
        if gold.continued and all(k in found for k in gold.keys):
            tables[gold.key] = te.read_chain([found[k] for k in gold.keys], given)[0][0]
    alone = [found[k] for k in sorted(found) if k not in tables]
    reads = [te.read(i, given.get(i.key)) for i in alone]
    for key, _, table in te.keyed(alone, reads):
        tables.setdefault(key, table)
    return tables


def scored() -> dict[Key, tuple[str, Score]]:
    """Each labelled table's split and score, read from inputs kept per set (`kept_inputs`): PDFs
    are reread only when the labelled tables or the reading code change. A chain's tables are read
    in one go (`table_eval.read_chain`), as is one continued over boxes, every other table
    alone. Each is read again with its
    title and unit printed outside its box handed over (`given_for`), scored apart."""
    golds = [g for g in read_gold() if g.grid.cells]
    found = kept_gold_inputs(golds)
    given = {g.key: extra for g in golds if (extra := given_for(g))}
    tables = _tables_read(golds, found, {})
    handed = _tables_read(golds, found, given) if given else tables
    out: dict[Key, tuple[str, Score]] = {}
    for gold in golds:
        table = tables.get(gold.key)
        found_score = score(gold.grid, render.grid(table)) if table else Score(0.0, 0.0, 0.0)
        more = handed.get(gold.key)
        if more:
            grid = render.grid(more)
            found_score = replace(
                found_score,
                unit_given=unit_score(gold.grid.unit, grid.unit),
                title_given=title_score(gold.grid.title, grid.title),
            )
        out[gold.key] = (gold.split, found_score)
    return out


def scores(found: dict[Key, tuple[str, Score]] | None = None) -> dict[str, list[Score]]:
    """Each labelled table's score, by split, in the gold file's order."""
    out: dict[str, list[Score]] = defaultdict(list)
    for split, s in (scored() if found is None else found).values():
        out[split].append(s)
    return out


def chain_scores(found: dict[Key, tuple[str, Score]]) -> dict[str, list[tuple[float, int]]]:
    """Each chain's average adjusted score over its tables, and how many tables it holds, by
    split."""
    out: dict[str, list[tuple[float, int]]] = defaultdict(list)
    for chain in read_chains():
        got = [found[k][1].adjusted for k in chain.keys if k in found]
        if got:
            out[chain.split].append((sum(got) / len(got), len(got)))
    return out


def left_alone() -> dict[str, list[bool]]:
    """Whether the reader read no table from each box holding none (`read_no_tables`), by split."""
    golds = read_no_tables()
    out: dict[str, list[bool]] = defaultdict(list)
    for name in sorted({_set_of(g) for g in golds}):
        te.use(name)
        split = {g.key: g.split for g in golds if _set_of(g) == name}
        keys = sorted(split)
        for i in te.kept_inputs(f"no-tables-{name}", json.dumps(keys).encode(), keys):
            out[split[i.key]].append(not any(render.grid(t).cells for t in te.read(i)))
    return out


def report(
    found: dict[str, list[Score]],
    chains: dict[str, list[tuple[float, int]]] | None = None,
    empty: dict[str, list[bool]] | None = None,
) -> None:
    for split in ("tune", "holdout"):
        got = found.get(split, [])
        if not got:
            continue
        n = len(got)
        top = sum(s.top for s in got) / n
        con = sum(s.con for s in got) / n
        adj = sum(s.adjusted for s in got) / n
        units = [s.unit for s in got if s.unit is not None]
        read = f"; unit read {sum(units):.0f}/{len(units)}" if units else ""
        handed = [s.unit_given for s in got if s.unit_given is not None]
        read += f", {sum(handed):.0f} with outside given" if handed else ""
        for name in ("title", "notes"):
            some = [v for s in got if (v := getattr(s, name)) is not None]
            read += f"; {name} {sum(some) / len(some):.3f} ({len(some)})" if some else ""
            if name == "title" and (more := [v for s in got if (v := s.title_given) is not None]):
                read += f", {sum(more) / len(more):.3f} with outside given"
        print(f"grits {split:12} top {top:.3f}  con {con:.3f}  adjusted {adj:.3f}  ({n}){read}")
        linked = (chains or {}).get(split, [])
        if linked:
            mean = sum(a for a, _ in linked) / len(linked)
            held = sum(k for _, k in linked)
            print(f"chains {split:11} adjusted {mean:.3f}  ({len(linked)} chains, {held} tables)")
        alone = (empty or {}).get(split, [])
        if alone:
            print(f"no table {split:9} left alone {sum(alone)}/{len(alone)}")


def kept_gold_inputs(golds: Sequence[Gold]) -> dict[Key, Inputs]:
    """Every box of the gold tables' inputs, kept per set (`table_eval.kept_inputs`)."""
    found: dict[Key, Inputs] = {}
    for name in sorted({_set_of(g) for g in golds}):
        te.use(name)
        keys = sorted(
            {k for g in golds if _set_of(g) == name for k in g.keys}
            | {(g.name, g.page, -1) for g in golds if _set_of(g) == name and g.box}
        )
        found.update(
            (i.key, i) for i in te.kept_inputs(f"gold-{name}", json.dumps(keys).encode(), keys)
        )
    return found


def printed_for(gold: Gold, found: dict[Key, Inputs], pages: dict[int, str]) -> Printed | None:
    """What the page prints for a gold table, box by box, its first in the gold's own box when it
    has one; None when a box has no inputs."""
    on_page = {k[:2]: i for k, i in found.items()}
    lines: list[str] = []
    for k in gold.keys:
        own = gold.box if k == gold.key else None
        inputs = found.get(k) or (on_page.get(k[:2]) if own else None)
        if inputs is None:
            return None
        box = own or inputs.box
        lines += [" ".join(p.text for p in ln) for ln in lines_in(box, inputs.words, inputs.glyphs)]
    return Printed(tuple(lines), pages)


def _outside_pages(golds: Sequence[Gold]) -> dict[str, dict[int, str]]:
    """The words of each page from an outside title or unit down to its table's, per PDF, read
    once and kept under the hash of the pages wanted and of the code reading them."""
    wanted: dict[str, set[int]] = defaultdict(set)
    for g in golds:
        for page in (g.outside.title, g.outside.unit):
            if page is not None:
                wanted[g.name].update(range(page, g.page + 1))
    body = json.dumps({n: sorted(p) for n, p in sorted(wanted.items())})
    code = "".join(inspect.getsource(f) for f in (_outside_pages, _copy_pages))
    stamp = hashlib.sha256((body + code + te.inputs_fingerprint()).encode()).hexdigest()[:12]
    kept = te.RUNS / f"gold-pages-{stamp}.json.gz"
    if kept.exists():
        read = json.loads(gzip.decompress(kept.read_bytes()))
        return {n: {int(p): t for p, t in pages.items()} for n, pages in read.items()}
    out: dict[str, dict[int, str]] = {}
    for name, pages in sorted(wanted.items()):
        te.use(_set_of(next(g for g in golds if g.name == name)))
        copies = {p: _copy_pages(te.VERIFY / name, p) for p in sorted(pages)}
        words = read_words(te.VERIFY / name, sorted({c for cs in copies.values() for c in cs}))
        out[name] = {p: " ".join(t for c in cs for t, _, _ in words[c]) for p, cs in copies.items()}
    for old in te.RUNS.glob("gold-pages-*.json.gz"):
        old.unlink()
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(gzip.compress(json.dumps(out).encode()))
    return out


def checked() -> list[Finding]:
    """Every gold sanity check's findings (`gold_checks`), file checks first, then each table's
    page checks; a table with a box of no inputs is a finding of its own, its words allowed in the
    other boxes of its page; findings of a check a table is held out of left out; an acceptance or
    a hold no finding needs any more is a finding too."""
    golds = [g for g in read_gold() if g.grid.cells]
    found = kept_gold_inputs(golds)
    pages = _outside_pages(golds)
    boxless = {g.key for g in golds if g.key not in found and not g.box}
    every = file_findings(golds, every=True)
    for gold in golds:
        inside = [g for g in golds if g.inside and (g.name, g.page, g.inside[0]) == gold.key]
        inside += [g for g in golds if g.key in boxless and g.key[:2] == gold.key[:2]]
        printed = printed_for(gold, found, pages.get(gold.name, {}))
        if printed is None:
            every.append(Finding(gold.key, "box", "a box has no inputs: it shares or lacks one"))
            continue
        every += page_findings(gold, printed, inside, every=True)
    of = {g.key: g for g in golds}
    out = [f for f in every if not accepted(f) and not on_hold(of[f.key], f)]
    return out + stale_acceptances(every, [*PAGE_CHECKS, "box"]) + stale_holds(golds, every)


def report_checks(findings: Sequence[Finding]) -> None:
    """Findings by check, a count first, then one line each."""
    by: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        by[f.check].append(f)
    for check, some in by.items():
        print(f"{check}: {len(some)} findings in {len({f.key for f in some})} tables")
        for f in some:
            name, page, k = f.key
            print(f"  {name.split('/')[-1][:-4]} p{page} t{k}: {f.detail}")
    print(f"{len(findings)} findings" if findings else "every check holds")
    held = Counter(hold for g in read_gold() for hold in g.hold)
    for (check, why), n in sorted(held.items()):
        print(f"on hold: {check} on {n} table{'s' * (n > 1)}, {why}")


def main() -> None:
    parser = argparse.ArgumentParser(description="The gold grids. Free.")
    parser.add_argument("--select", action="store_true", help="pick tables, add them unlabelled")
    parser.add_argument("--draft", metavar="NAME:PAGE:TABLE", help="a table's page and words")
    parser.add_argument("--review", action="store_true", help="labels beside their pages")
    parser.add_argument("--score", action="store_true", help="GriTS per split")
    parser.add_argument("--check", action="store_true", help="the gold's sanity checks")
    args = parser.parse_args()
    if args.select:
        select()
    if args.draft:
        draft(args.draft)
    if args.review:
        review()
    if args.score:
        found = scored()
        report(scores(found), chain_scores(found), left_alone())
    if args.check:
        findings = checked()
        report_checks(findings)
        sys.exit(1 if findings else 0)


if __name__ == "__main__":
    main()
