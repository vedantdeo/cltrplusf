"""The eval scripts start as their own processes: each finds `evals/` without the tests' paths."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("script", ["gold_grids.py", "table_eval.py", "table_image.py"])
def test_a_script_runs_on_its_own(script: str, tmp_path: Path) -> None:
    env = {**os.environ, "PYTHONPATH": "", "CLTRPLUSF_HOME": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-500:]
