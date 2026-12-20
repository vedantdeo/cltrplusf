"""Migrate the parse cache to a new parse fingerprint instead of parsing again, then refresh the
migrated entries in the background through the day: each parsed afresh at background priority,
one PDF at a time, the Mac kept awake until the last; the migrated files are read meanwhile. Local,
free.

    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/cache_refresh.py migrate OLD NEW
    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/cache_refresh.py start
    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/cache_refresh.py status
    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/cache_refresh.py stop
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import cast, get_args

from cltrplusf import corpus, parse, refresh
from cltrplusf.config import REFRESH_BACKGROUND, REFRESH_PAUSE_S

REPO = Path(__file__).resolve().parents[1]


def snapshot(repo: Path, into: Path) -> str:
    """The working tree of `repo` as it stands (tracked files and new ones git does not ignore),
    copied into `into`, so edits made while the worker runs never change what it parses; the
    commit it stands on."""
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    listed = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for name in filter(None, listed.split("\0")):
        source = repo / name
        if source.is_file():
            (into / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, into / name)
    return sha


def worker_command(code: Path) -> list[str]:
    """The worker run from a snapshot: kept awake by `caffeinate` for as long as it runs, pauses
    between PDFs included, and at background priority where macOS offers it."""
    command = [sys.executable, str(code / "scripts" / "cache_refresh.py"), "work"]
    if REFRESH_BACKGROUND and shutil.which("taskpolicy"):
        command = ["taskpolicy", "-b", *command]
    return ["caffeinate", "-ims", *command] if shutil.which("caffeinate") else command


def start(cache_dir: Path) -> None:
    running = refresh.worker_pid(cache_dir)
    if running is not None:
        raise SystemExit(f"a refresh is already running (pid {running}); stop it first")
    code = Path(tempfile.mkdtemp(prefix="cltrplusf-refresh-"))
    sha = snapshot(REPO, code)
    env = {**os.environ, "PYTHONPATH": str(code / "src"), "CLTRPLUSF_HOME": str(corpus.REPO)}
    log = refresh.work_dir(cache_dir) / "worker.out"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as out:
        child = subprocess.Popen(
            worker_command(code), env=env, stdout=out, stderr=out, start_new_session=True
        )
    (refresh.work_dir(cache_dir) / "worker.pid").write_text(f"{child.pid} {time.time()} {sha}\n")
    print(f"started pid {child.pid} on {sha[:7]}; {len(refresh.read_ledger(cache_dir))} pending")


def stop(cache_dir: Path) -> None:
    pid = refresh.worker_pid(cache_dir)
    if pid is None:
        print("no refresh running")
        return
    os.killpg(pid, signal.SIGTERM)
    (refresh.work_dir(cache_dir) / "worker.pid").unlink(missing_ok=True)
    print(f"stopped pid {pid}")


def show(cache_dir: Path) -> None:
    kept = refresh.work_dir(cache_dir) / "worker.pid"
    pid = refresh.worker_pid(cache_dir)
    since = float(kept.read_text().split()[1]) if pid is not None else 0.0
    found = refresh.status(cache_dir, since)
    print(f"{'running, pid ' + str(pid) if pid else 'not running'}; {found.pending} migrated left")
    print("this run:" if pid else "all runs:", found.outcomes or "nothing yet")
    if found.done_by is not None and pid is not None:
        print(f"about {found.seconds:.0f}s a PDF; done ~{found.done_by:%H:%M}")
    if found.outcomes.get("differ"):
        print("DIFFERED: a migration was not a no-op; see refresh/log.jsonl and refresh/replaced/")


def work(cache_dir: Path) -> None:
    """The worker: refuses code other than its own snapshot's, then each migrated entry in a child
    process, so Docling's memory is returned between them."""
    own = Path(__file__).resolve().parents[1] / "src"
    if not Path(refresh.__file__).resolve().is_relative_to(own):
        raise SystemExit(f"worker is reading {refresh.__file__}, not its snapshot under {own}")

    def run_one(name: str) -> refresh.Outcome:
        child = subprocess.run(
            [sys.executable, __file__, "one", name], stdout=subprocess.PIPE, text=True, check=False
        )
        last = (child.stdout.strip().splitlines() or [""])[-1]
        if child.returncode or last not in get_args(refresh.Outcome):
            raise RuntimeError(f"{name}: exit {child.returncode}, {last!r}")
        print(f"{name}: {last}", flush=True)
        return cast(refresh.Outcome, last)

    names = sorted(refresh.read_ledger(cache_dir))
    print(f"parse fingerprint {parse.fingerprint()}; {len(names)} migrated", flush=True)
    tally = refresh.work(names, run_one, REFRESH_PAUSE_S)
    print(f"done: {dict(tally)}", flush=True)
    (refresh.work_dir(cache_dir) / "worker.pid").unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Migrate the parse cache; refresh it slowly.")
    commands = parser.add_subparsers(dest="command", required=True)
    move = commands.add_parser("migrate", help="rename parses OLD -> NEW and record them")
    move.add_argument("old")
    move.add_argument("new")
    commands.add_parser("start", help="refresh every migrated entry in the background")
    commands.add_parser("status", help="how far a refresh has got")
    commands.add_parser("stop", help="stop the background refresh")
    commands.add_parser("work", help=argparse.SUPPRESS)
    one = commands.add_parser("one", help=argparse.SUPPRESS)
    one.add_argument("name")
    args = parser.parse_args(argv)
    cache_dir = corpus.CACHE_DIR
    if args.command == "migrate":
        moved = refresh.migrate(args.old, args.new, cache_dir)
        print(f"{len(moved)} parses migrated {args.old} -> {args.new}; run `start` to refresh them")
    elif args.command == "start":
        start(cache_dir)
    elif args.command == "status":
        show(cache_dir)
    elif args.command == "stop":
        stop(cache_dir)
    elif args.command == "work":
        work(cache_dir)
    else:
        print(refresh.refresh_one(args.name, cache_dir), flush=True)


if __name__ == "__main__":
    main()
