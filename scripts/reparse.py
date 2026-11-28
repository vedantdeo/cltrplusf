"""Parse again every PDF whose cached Docling reading is missing under its current key: after a
pre-parse or parse change, exactly the PDFs that change. Each PDF in its own process, so Docling's
memory is returned between them; a failure is logged and the run goes on. Local, free.

    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/reparse.py --dry-run
    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/reparse.py
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from cltrplusf import corpus, upright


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


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-parse PDFs whose cached reading is stale.")
    parser.add_argument("--dry-run", action="store_true", help="list them, parse nothing")
    parser.add_argument("--one", nargs=2, help=argparse.SUPPRESS)  # a child: parse one PDF
    args = parser.parse_args()
    if args.one:
        corpus.parse_cached(Path(args.one[0]), args.one[1])
        return
    todo = [(p, d) for p, d in pdfs() if stale(p, d)]
    turned = sum(len(upright.turns(p)) for p, _ in todo)
    print(f"{len(todo)} PDFs to parse again, {turned} pages turned upright", flush=True)
    for _, doc_id in todo:
        print(f"  {doc_id}", flush=True)
    if args.dry_run:
        return
    for k, (path, doc_id) in enumerate(todo, start=1):
        start = time.time()
        done = subprocess.run([sys.executable, __file__, "--one", str(path), doc_id], check=False)
        outcome = "ok" if done.returncode == 0 else f"FAILED exit {done.returncode}"
        print(f"[{k}/{len(todo)}] {doc_id}: {outcome}, {time.time() - start:.0f}s", flush=True)


if __name__ == "__main__":
    main()
