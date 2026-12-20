"""Which cache layers an edit moves: each edit is simulated in one child process, the modules
owning the fingerprints reloaded there, so no class is redefined in this one."""

from __future__ import annotations

import json
import subprocess
import sys
from functools import cache

import pytest

_CHILD = """
import importlib, inspect, json, sys
from cltrplusf import (
    corpus, filed, geometry, line_rows, pages, parse, preparse, printed, rendering
)
from cltrplusf.tables import read, rules

OWNERS = (parse, rendering, filed)  # reloaded in this order: each reads the one before
LAYERS = {
    "parse": lambda: parse.fingerprint(),
    "rendering": lambda: rendering.fingerprint(),
    "words": lambda: filed.words_fingerprint(),
    "lines": lambda: filed.lines_fingerprint(),
    "reading": lambda: read.reading_fingerprint(),  # the tables reader's, when it is FILED_READER
}
EDITS = json.loads(sys.argv[1])
real = inspect.getsource


def layers():
    for owner in OWNERS:
        importlib.reload(owner)
    return {name: fingerprint() for name, fingerprint in LAYERS.items()}


before = layers()
moved = {}
for edit in EDITS:
    dotted, _, name = edit.rpartition(".")
    module = sys.modules[f"cltrplusf.{dotted}"]

    def edited(obj, module=module, name=name):
        hit = obj is module or (
            getattr(obj, "__module__", None) == module.__name__
            and getattr(obj, "__qualname__", None) == name
        )
        return real(obj) + ("\\n# edited" if hit else "")

    inspect.getsource = edited
    after = layers()
    inspect.getsource = real
    moved[edit] = sorted(k for k in LAYERS if after[k] != before[k])
assert layers() == before
print(json.dumps(moved))
"""

ROWS = [
    pytest.param(
        "parse.convert", ["lines", "parse", "rendering", "words"], id="the parse: above it"
    ),
    pytest.param("corpus.cached_parse", [], id="the cache plumbing: none"),
    pytest.param("rendering.normalise", ["lines", "rendering"], id="rendering text: not words"),
    pytest.param("rendering.tables_of", ["lines", "rendering", "words"], id="which pages: words"),
    pytest.param("pages.read_rules", ["lines", "reading", "words"], id="a page reader: words up"),
    pytest.param("geometry.page_words", ["lines", "reading", "words"], id="geometry: words up"),
    pytest.param("preparse.opened", ["lines", "words"], id="the copy opened: words and up"),
    pytest.param("line_rows.with_line_rows", ["lines"], id="the re-rowing: lines alone"),
    pytest.param("printed.split_figures", ["lines", "reading"], id="printed figures: both readers"),
    pytest.param("tables.rules.within", ["reading"], id="the tables reader: its own alone"),
]


@cache
def _moved() -> dict[str, list[str]]:
    edits = [row.values[0] for row in ROWS]
    child = subprocess.run(
        [sys.executable, "-c", _CHILD, json.dumps(edits)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert child.returncode == 0, child.stderr
    return json.loads(child.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize(("edit", "layers"), ROWS)
def test_an_edit_moves_the_fingerprints_of_the_layers_it_decides(
    edit: str, layers: list[str]
) -> None:
    assert _moved()[edit] == layers, f"{edit} moved {_moved()[edit]}"
