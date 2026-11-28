"""`upright`: sideways pages turned upright before a parse."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
import pytest

from cltrplusf import upright
from cltrplusf.testing import printed_pdf

_LINES = [(100.0, 700.0 - 20 * i, f"Revenue from operations {i},234") for i in range(6)]


@pytest.mark.parametrize(
    ("angle", "rotate", "turns"),
    [
        pytest.param(0, 0, {}, id="an upright page stays"),
        pytest.param(90, 0, {0: 90}, id="text drawn up the page is turned a quarter right"),
        pytest.param(270, 0, {0: 270}, id="text drawn down the page is turned a quarter left"),
        pytest.param(90, 90, {}, id="a page its own rotation already shows upright stays"),
        pytest.param(90, 180, {0: 90}, id="the page's own rotation counts"),
    ],
)
def test_turns_of(tmp_path: Path, angle: int, rotate: int, turns: dict[int, int]) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=angle, rotate=rotate)
    assert upright.turns_of(path) == turns


def test_a_page_with_a_few_sideways_words_or_too_little_text_stays(tmp_path: Path) -> None:
    few = printed_pdf(tmp_path / "few.pdf", [(100.0, 700.0, "Total 5")], angle=90)
    assert upright.turns_of(few) == {}, "under UPRIGHT_MIN_CHARS characters"
    header = [(40.0, 300.0, "Year ended 31 March 2026")]
    mixed = printed_pdf(tmp_path / "mixed.pdf", _LINES, turned=header)
    assert upright.turns_of(mixed) == {}, "a sideways header over an upright table"
    most = printed_pdf(tmp_path / "most.pdf", _LINES[:1], turned=[(40.0, 300.0, "x" * 200)])
    assert upright.turns_of(most) == {0: 90}, "a page mostly sideways is turned"


def test_a_pdf_with_nothing_to_turn_is_used_as_it_is(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES)
    assert upright.upright(path) == path
    assert "u" not in upright.key(path)


def test_a_sideways_page_is_turned_in_a_temporary_copy(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    copy = upright.upright(path)
    assert copy != path and copy.parent != tmp_path, "the copy is a working file, not beside it"
    assert pdfium.PdfDocument(str(copy))[0].get_rotation() == 90
    assert upright.turns_of(copy) == {}, "the copy shows every page upright"
    assert pdfium.PdfDocument(str(path))[0].get_rotation() == 0, "the filed PDF is untouched"
    plain, turned = upright.key(path).split("u")
    assert plain and turned


def test_nothing_is_written_beside_the_pdf_or_kept_on_disk(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    upright.key(path)
    upright.upright(path)
    assert [p.name for p in tmp_path.iterdir()] == ["p.pdf"]


def test_turns_are_worked_out_once_a_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    calls: list[Path] = []
    real = upright.turns_of

    def counted(p: Path) -> dict[int, int]:
        calls.append(p)
        return real(p)

    monkeypatch.setattr(upright, "turns_of", counted)
    upright._preparse.cache_clear()
    first = upright.key(path)
    assert upright.key(path) == first
    assert upright.upright(path) == upright.upright(path)
    assert len(calls) == 1


def test_the_key_moves_with_the_pre_parse_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    flat = printed_pdf(tmp_path / "flat.pdf", _LINES)
    before, plain = upright.key(path), upright.key(flat)
    monkeypatch.setattr(upright, "_FINGERPRINT", "another rule or copy")
    assert upright.key(path) != before
    assert upright.key(flat) == plain, "a PDF with nothing to turn keeps its key"
