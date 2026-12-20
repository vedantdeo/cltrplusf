"""`preparse`: the PDF as Docling reads it, its sideways pages turned, twins appended and ₹ read."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pypdfium2 as pdfium
import pytest
from docling.datamodel.base_models import DocumentStream
from pypdf import PdfReader
from pypdf.generic import DictionaryObject, StreamObject

from cltrplusf import preparse
from cltrplusf.testing import MIXED_LEVEL, build_pdf, mixed_pdf, printed_pdf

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
    assert preparse.turns_of(path) == turns


def test_a_page_with_a_few_sideways_words_or_too_little_text_stays(tmp_path: Path) -> None:
    few = printed_pdf(tmp_path / "few.pdf", [(100.0, 700.0, "Total 5")], angle=90)
    assert preparse.turns_of(few) == {}, "under UPRIGHT_MIN_CHARS characters"
    header = [(40.0, 300.0, "Year ended 31 March 2026")]
    mixed = printed_pdf(tmp_path / "mixed.pdf", _LINES, turned=header)
    assert preparse.turns_of(mixed) == {}, "a sideways header over an upright table"
    most = printed_pdf(tmp_path / "most.pdf", _LINES[:1], turned=[(40.0, 300.0, "x" * 200)])
    assert preparse.turns_of(most) == {0: 90}, "a page mostly sideways is turned"


def test_a_pdf_with_nothing_to_turn_is_used_as_it_is(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES)
    assert preparse.copy_of(path) == path
    assert "u" not in preparse.key(path)


def test_a_sideways_page_is_turned_in_a_temporary_copy(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    copy = preparse.copy_of(path)
    assert copy != path and copy.parent != tmp_path, "the copy is a working file, not beside it"
    assert pdfium.PdfDocument(str(copy))[0].get_rotation() == 90
    assert preparse.turns_of(copy) == {}, "the copy shows every page upright"
    assert pdfium.PdfDocument(str(path))[0].get_rotation() == 0, "the filed PDF is untouched"
    plain, turned = preparse.key(path).split("u")
    assert plain and turned


def test_nothing_is_written_beside_the_pdf_or_kept_on_disk(tmp_path: Path) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    preparse.key(path)
    preparse.copy_of(path)
    assert [p.name for p in tmp_path.iterdir()] == ["p.pdf"]


def test_turns_are_worked_out_once_a_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    calls: list[Path] = []
    real = preparse.turns_of

    def counted(p: Path) -> dict[int, int]:
        calls.append(p)
        return real(p)

    monkeypatch.setattr(preparse, "turns_of", counted)
    preparse._preparse.cache_clear()
    first = preparse.key(path)
    assert preparse.key(path) == first
    assert preparse.copy_of(path) == preparse.copy_of(path)
    assert len(calls) == 1


def test_the_key_moves_with_the_pre_parse_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = printed_pdf(tmp_path / "p.pdf", _LINES, angle=90)
    flat = printed_pdf(tmp_path / "flat.pdf", _LINES)
    before, plain = preparse.key(path), preparse.key(flat)
    monkeypatch.setattr(preparse, "_FINGERPRINT", "another rule or copy")
    assert preparse.key(path) != before
    assert preparse.key(flat) == plain, "a PDF with nothing to turn keeps its key"


@pytest.mark.parametrize(
    ("level", "twins"),
    [
        pytest.param(MIXED_LEVEL, [0], id="a quarter of its characters still level: twinned"),
        pytest.param(MIXED_LEVEL[:1], [], id="a running head's worth level: not"),
    ],
)
def test_twins_of(tmp_path: Path, level: list[tuple[float, float, str]], twins: list[int]) -> None:
    path = mixed_pdf(tmp_path / "m.pdf", level)
    assert preparse.twins_of(path, preparse.turns_of(path)) == twins


def test_a_twinned_page_is_appended_as_printed(tmp_path: Path) -> None:
    path = mixed_pdf(tmp_path / "m.pdf")
    pdf = pdfium.PdfDocument(str(preparse.copy_of(path)))
    assert len(pdf) == 2
    assert pdf[0].get_rotation() == preparse.turns(path)[0], "the page itself is turned"
    assert pdf[1].get_rotation() == 0, "its twin is as printed"
    assert preparse.printed_pages(path) == {2: 1}


DIFFERENCES = b"<< /BaseEncoding /WinAnsiEncoding /Differences [31 /grave] >>"


@pytest.mark.parametrize(
    ("line", "font", "encoding", "to_unicode", "read_as"),
    [
        pytest.param(
            "({`} crore)",
            "ABCDEF+RupeeForadian",
            b"/WinAnsiEncoding",
            None,
            "(₹ crore)",
            id="Foradian's backtick is the rupee",
        ),
        pytest.param(
            "{`}1,068.03 crore",
            "Rupee",
            b"/WinAnsiEncoding",
            None,
            "₹1,068.03 crore",
            id="Rupee's backtick is the rupee",
        ),
        pytest.param(
            "{`}205.36",
            "IndianRupee-Regular",
            b"/WinAnsiEncoding",
            None,
            "₹205.36",
            id="a styled family name is still its family",
        ),
        pytest.param(
            "({C} in millions)",
            "ITFRupee",
            b"/WinAnsiEncoding",
            None,
            "(₹ in millions)",
            id="ITFRupee's C is the rupee",
        ),
        pytest.param(
            "{H} 44,685 {J}9,723 {K}26 ({I} Cr) {D}10 {E}5 {L}9",
            "ITFRupee",
            b"/WinAnsiEncoding",
            None,
            "₹ 44,685 ₹9,723 ₹26 (₹ Cr) ₹10 ₹5 ₹9",
            id="every ITFRupee key seen in the reports is the rupee",
        ),
        pytest.param(
            "{\x1f}10",
            "Rupee",
            DIFFERENCES,
            None,
            "₹10",
            id="a backtick moved by Differences is still the rupee",
        ),
        pytest.param(
            "{` - ^}",
            "Rupee",
            b"/WinAnsiEncoding",
            {"`": "`", "-": "-", "^": "^"},
            "₹ - ^",
            id="a map already present changes only its backtick",
        ),
        pytest.param(
            "{R} 23,768",
            "RupeeForadian",
            b"/WinAnsiEncoding",
            None,
            "R 23,768",
            id="Foradian's R is printed as an R",
        ),
        pytest.param(
            "{Others China 118.6 – -}",
            "RupeeForadian",
            b"/WinAnsiEncoding",
            None,
            "Others China 118.6 – -",
            id="Foradian's letters, digits and dashes stay",
        ),
        pytest.param("{C}", "Rupee", b"/WinAnsiEncoding", None, "C", id="Rupee's C stays a C"),
        pytest.param(
            "{` A Z c 0}",
            "ITFRupee",
            b"/WinAnsiEncoding",
            None,
            "` A Z c 0",
            id="ITFRupee's other keys stay",
        ),
        pytest.param(
            "({`} crore) Class C",
            "Courier",
            b"/WinAnsiEncoding",
            None,
            "(` crore) Class C",
            id="a font that is not a rupee font is untouched",
        ),
        pytest.param(
            "{`}",
            "SuperRupee",
            b"/WinAnsiEncoding",
            None,
            "`",
            id="a family merely containing Rupee is untouched",
        ),
        pytest.param(
            "{`}",
            "Rupee",
            b"/MacRomanEncoding",
            None,
            "`",
            id="an encoding other than WinAnsi is untouched",
        ),
    ],
)
def test_only_a_rupee_font_s_rupee_keys_read_as_the_rupee_sign(
    tmp_path: Path,
    line: str,
    font: str,
    encoding: bytes,
    to_unicode: dict[str, str] | None,
    read_as: str,
) -> None:
    path = tmp_path / "report.pdf"
    path.write_bytes(build_pdf([[line]], font, encoding, to_unicode))
    source = preparse.rupees_decoded(path)
    reader = PdfReader(source.stream if isinstance(source, DocumentStream) else source)
    assert reader.pages[0].extract_text().strip() == read_as


def test_a_pdf_without_a_rupee_font_is_passed_on_untouched(tmp_path: Path) -> None:
    path = tmp_path / "report.pdf"
    path.write_bytes(build_pdf([["({`} crore)"]], second_font="Courier"))
    assert preparse.rupees_decoded(path) == path


def test_a_decoded_pdf_keeps_its_file_name_for_the_parser(tmp_path: Path) -> None:
    path = tmp_path / "HDFCBANK-FY25.pdf"
    path.write_bytes(build_pdf([["({`} crore)"]], second_font="Rupee"))
    source = preparse.rupees_decoded(path)
    assert isinstance(source, DocumentStream) and source.name == path.name, source


def test_a_rupee_font_inside_a_form_xobject_is_read_as_the_rupee_sign_too(tmp_path: Path) -> None:
    path = tmp_path / "report.pdf"
    path.write_bytes(build_pdf([["Balance Sheet"]], "ITFRupee", boxed="({C} in millions)"))

    source = preparse.rupees_decoded(path)

    assert isinstance(source, DocumentStream), "a font only an XObject draws with is repaired"
    text = PdfReader(source.stream).pages[0].extract_text()
    assert "(₹ in millions)" in text and "(C in" not in text, text


def test_a_form_xobject_that_draws_itself_is_walked_once(tmp_path: Path) -> None:
    path = tmp_path / "report.pdf"
    path.write_bytes(build_pdf([["Notes"]], "ITFRupee", boxed="({C} in crore)", loops=True))

    source = preparse.rupees_decoded(path)

    assert isinstance(source, DocumentStream), source


def test_a_code_moved_by_differences_is_mapped_by_its_own_code(tmp_path: Path) -> None:
    path = tmp_path / "report.pdf"
    path.write_bytes(build_pdf([["{\x1f}10"]], "Rupee", DIFFERENCES))
    source = preparse.rupees_decoded(path)
    assert isinstance(source, DocumentStream), source
    resources = cast(DictionaryObject, PdfReader(source.stream).pages[0]["/Resources"])
    font = cast(DictionaryObject, cast(DictionaryObject, resources["/Font"])["/F2"].get_object())
    cmap = cast(StreamObject, font["/ToUnicode"].get_object()).get_data()
    assert b"<1F> <20B9>" in cmap and b"<60> <20B9>" in cmap, cmap


# Cells tile x 50-490 in two columns, three rows from y 660 down; the caption band is y 660-700,
# the empty margin x 490-550, and the first row y 573-660.
