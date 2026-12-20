"""Parse again every PDF whose cached Docling reading is missing under its current key: after a
pre-parse or parse change, exactly the PDFs that change. Each PDF in its own process, so Docling's
memory is returned between them; a failure is logged and the run goes on. Progress is kept a line
per PDF, and `--status` reads it: pages a minute, pages left, when it should be done. Local, free.

    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/reparse.py --dry-run
    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/reparse.py
    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/reparse.py --status [--since ISO-TIME]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import progress
import pypdfium2 as pdfium

from cltrplusf import corpus, preparse

RUNS = Path(__file__).resolve().parents[1] / "evals" / "reports"


def pdfs() -> list[tuple[Path, str]]:
    """Every PDF the readers parse, with the id its reading is cached under: the retrieval corpus
    and training reports by stem, filed PDFs as `<set>-<folder>-<stem>`."""
    root = corpus.CORPUS_DIR
    out = [(p, p.stem) for p in sorted(root.glob("*.pdf"))]
    out += [(p, p.stem) for p in sorted((root / "training").glob("*.pdf"))]
    for filed_set in ("verify", "holdout"):
        manifest = json.loads((root / filed_set / "manifest.json").read_text())
        for name, entry in sorted(manifest.items()):
            if entry.get("format") == "pdf":
                path = Path(name)
                out.append((root / filed_set / name, f"{filed_set}-{path.parent.name}-{path.stem}"))
    return out


def stale(path: Path, doc_id: str) -> bool:
    """Whether a PDF was parsed before but has no reading under its current key."""
    parsed_before = any(corpus.CACHE_DIR.glob(f"{doc_id}.*.docling"))
    return parsed_before and not corpus.parse_file(path, doc_id).exists()


def pages(path: Path) -> int:
    pdf = pdfium.PdfDocument(str(path))
    try:
        return len(pdf)
    finally:
        pdf.close()


def run(todo: list[tuple[Path, str]]) -> None:
    """Each PDF parsed in a child process, its line added to this run's progress file."""
    started = time.time()
    kept = RUNS / f"reparse-{datetime.fromtimestamp(started):%Y%m%d-%H%M%S}.jsonl"
    sizes = [(doc_id, pages(path)) for path, doc_id in todo]
    progress.plan(kept, sizes)
    left = sum(n for _, n in sizes)
    print(f"progress: {kept}", flush=True)
    for k, ((path, doc_id), (_, n)) in enumerate(zip(todo, sizes, strict=True), start=1):
        begun = time.time()
        child = subprocess.run([sys.executable, __file__, "--one", str(path), doc_id], check=False)
        done = progress.Done(doc_id, n, time.time() - begun, child.returncode == 0, time.time())
        progress.append(kept, done)
        left -= n
        rate = progress.pages_a_minute(progress.read(kept), started)
        eta = progress.finish(rate, left, datetime.now())
        print(progress.line(done, k, len(todo), rate, eta), flush=True)


def status(since: datetime | None) -> None:
    """The latest run's progress from its file alone (its plan and the PDFs logged done), opening
    no PDF; with `since`, for a run that kept no file, every PDF's key is worked out instead (slow:
    each PDF's sideways pages are found again)."""
    files = sorted(RUNS.glob("reparse-*.jsonl"))
    if since is None and files and progress.read_plan(files[-1]):
        planned = progress.read_plan(files[-1])
        done = progress.read(files[-1])
        started = datetime.strptime(files[-1].stem, "reparse-%Y%m%d-%H%M%S").timestamp()
        finished = {d.doc_id for d in done}
        left_pages = [n for d, n in planned if d not in finished]
    elif since is not None:
        started = since.timestamp()
        done = []
        left_pages = []
        for path, doc_id in pdfs():  # each PDF classified once, so one finishing now counts once
            kept = corpus.parse_file(path, doc_id)
            if kept.exists() and kept.stat().st_mtime >= started:
                done.append(progress.Done(doc_id, pages(path), 0.0, True, kept.stat().st_mtime))
            elif stale(path, doc_id):
                left_pages.append(pages(path))
    else:
        raise SystemExit("no run with a plan: give --since, the time the run started")
    rate = progress.pages_a_minute(done, started)
    eta = progress.finish(rate, sum(left_pages), datetime.now())
    pace = f"{rate:.0f} pages/min" if rate else "no PDF finished yet"
    print(f"done {len(done)} PDFs, {sum(d.pages for d in done)} pages; {pace}")
    left = f"left {len(left_pages)} PDFs, {sum(left_pages)} pages"
    print(f"{left}; done ~{eta:%H:%M}" if eta else left)
    failed = [d.doc_id for d in done if not d.ok]
    if failed:
        print(f"FAILED: {', '.join(failed)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-parse PDFs whose cached reading is stale.")
    parser.add_argument("--dry-run", action="store_true", help="list them, parse nothing")
    parser.add_argument("--status", action="store_true", help="a run's progress, read-only")
    parser.add_argument("--since", type=datetime.fromisoformat, help="--status: run start time")
    parser.add_argument("--one", nargs=2, help=argparse.SUPPRESS)  # a child: parse one PDF
    args = parser.parse_args()
    if args.one:
        corpus.parse_cached(Path(args.one[0]), args.one[1])
        return
    if args.status:
        status(args.since)
        return
    todo = [(p, d) for p, d in pdfs() if stale(p, d)]
    turned = sum(len(preparse.turns(p)) for p, _ in todo)
    print(f"{len(todo)} PDFs to parse again, {turned} pages turned upright", flush=True)
    for _, doc_id in todo:
        print(f"  {doc_id}", flush=True)
    if not args.dry_run:
        run(todo)


if __name__ == "__main__":
    main()
