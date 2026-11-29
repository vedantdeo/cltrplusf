"""Fixtures shared by the tests; the fakes themselves live in `cltrplusf.testing`."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from cltrplusf.testing import BagOfWordsEmbedder, fake_docling

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))  # scripts/progress.py
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))  # evals/quality.py

__all__ = ["fake_docling"]


@pytest.fixture
def embedder() -> BagOfWordsEmbedder:
    return BagOfWordsEmbedder()
