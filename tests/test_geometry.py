"""`geometry`: where things sit on a PDF page, in its own space and as displayed."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
import pytest

from cltrplusf import geometry
from cltrplusf.geometry import PdfBox, Word
from cltrplusf.testing import printed_pdf

_LEVEL = [(100.0, 700.0 - 20 * i, f"Revenue from operations {i},234") for i in range(3)]


def _chars(
    text: str, left: float, bottom: float = 100.0, width: float = 5.0
) -> list[geometry.Char]:
    """Characters printed side by side from `left`, a space given no box."""
    return [
        (c, None if c == " " else (left + i * width, bottom, left + (i + 1) * width, bottom + 8))
        for i, c in enumerate(text)
    ]


@pytest.mark.parametrize(
    ("chars", "runs", "words", "spaced"),
    [
        pytest.param(
            _chars("Other income", 0),
            [("Other income", (0, 100, 60, 108))],
            ["Other", "income"],
            [True, False],
            id="a run splits at the spaces between its characters",
        ),
        pytest.param(
            _chars("143.74 174.56 204.80", 0),
            [("143.74 174.56 204.80", (0, 100, 100, 108))],
            ["143.74", "174.56", "204.80"],
            [True, True, False],
            id="a run of figures across columns splits into each figure",
        ),
        pytest.param(
            _chars("11", 0) + _chars(",", 10) + _chars("216.4", 15),
            [("11", (0, 100, 10, 108)), (",", (10, 100, 15, 108)), ("216.4", (15, 100, 40, 108))],
            ["11", ",", "216.4"],
            [False, False, False],
            id="runs with no space between them stay apart, each running on",
        ),
        pytest.param(
            [],
            [("Revenue ", (0, 100, 35, 108))],
            ["Revenue"],
            [True],
            id="a run none of whose characters is found is kept whole",
        ),
    ],
)
def test_split_runs(
    chars: list[geometry.Char],
    runs: list[tuple[str, PdfBox]],
    words: list[str],
    spaced: list[bool],
) -> None:
    split = geometry.split_runs(chars, runs)
    assert [(w, s) for w, _, s in split] == list(zip(words, spaced, strict=True)), split


def test_a_character_is_taken_by_one_run_only() -> None:
    runs: list[tuple[str, PdfBox]] = [("Revenue", (0, 100, 35, 108)), ("Revenue", (0, 98, 40, 110))]
    first, second = geometry.split_runs(_chars("Revenue", 0), runs)
    assert second == ("Revenue", (0, 98, 40, 110), False), "the second run is kept whole"
    assert first == ("Revenue", (0, 100, 35, 108), False), first


def test_a_split_word_is_boxed_by_its_own_characters() -> None:
    split = geometry.split_runs(_chars("12 345", 0), [("12 345", (0, 100, 30, 108))])
    assert split == [("12", (0, 100, 10, 108), True), ("345", (15, 100, 30, 108), False)], split


@pytest.mark.parametrize(
    ("rotation", "box"),
    [
        pytest.param(0, (10, 180, 30, 190), id="an upright page flips its height"),
        pytest.param(90, (10, 10, 20, 30), id="turned a quarter clockwise"),
        pytest.param(180, (70, 10, 90, 20), id="turned upside down"),
        pytest.param(270, (180, 70, 190, 90), id="turned three quarters clockwise"),
        pytest.param(-90, (180, 70, 190, 90), id="a negative turn counts the other way"),
    ],
)
def test_displayed(rotation: int, box: tuple[float, ...]) -> None:
    # a 20 by 10 box 10 from the left and bottom of a 100 by 200 page
    assert geometry.displayed((10, 10, 30, 20), rotation, 100, 200) == box


@pytest.mark.parametrize(
    ("crop", "left", "bottom"),
    [
        pytest.param((0, 0), 55, 628, id="a page shown whole"),
        pytest.param((10, 20), 45, 608, id="a cropped page measured from its crop box"),
    ],
)
def test_page_words_reads_each_word_and_where_it_sits(
    tmp_path: Path, crop: tuple[float, float], left: float, bottom: float
) -> None:
    pdf = pdfium.PdfDocument(printed_pdf(tmp_path / "p.pdf", [(55, 630, "Other income 5")], crop))
    words = geometry.page_words(pdf[0])
    assert [w for w, _, _ in words] == ["Other", "income", "5"], words
    assert all(
        left <= box[0] < box[2] and bottom <= box[1] < box[3] <= bottom + 12 for _, box, _ in words
    ), words


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_box_printed_as_its_own_page_shows_it_is_unmoved(tmp_path: Path, rotation: int) -> None:
    path = printed_pdf(tmp_path / "r.pdf", _LEVEL, crop=(12, 20), rotate=rotation)
    page = pdfium.PdfDocument(str(path))[0]
    box = (10.0, 20.0, 110.0, 70.0)
    assert geometry.printed_box(box, page, page) == pytest.approx(box)


@pytest.mark.parametrize(("rotate", "crop"), [(0, (0, 0)), (90, (12, 20)), (270, (12, 20))])
def test_each_character_sits_inside_its_word_as_displayed(
    tmp_path: Path, rotate: int, crop: tuple[float, float]
) -> None:
    page = pdfium.PdfDocument(printed_pdf(tmp_path / "p.pdf", _LEVEL, crop, rotate=rotate))[0]
    left, bottom, right, top = geometry.crop_box(page)
    words = geometry.on_display(
        geometry.page_words(page), page.get_rotation(), right - left, top - bottom
    )
    chars = geometry.page_chars(page)
    assert len(chars) == sum(len(w) for w, _, _ in words)
    assert all(
        any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for _, b, _ in words) for _, x, y, _ in chars
    ), (chars[:3], words[:3])


@pytest.mark.parametrize(("angle", "turns"), [(0, {0}), (90, {90, 270})])
def test_page_chars_gives_the_quarter_turn_each_character_prints_at(
    tmp_path: Path, angle: int, turns: set[int]
) -> None:
    page = pdfium.PdfDocument(printed_pdf(tmp_path / "p.pdf", _LEVEL, angle=angle))[0]
    found = {turn for _, _, _, turn in geometry.page_chars(page)}
    assert len(found) == 1 and found <= turns, found


def _word(text: str, left: float, top: float, spaced: bool = True) -> Word:
    return (text, (left, top, left + 10 * len(text), top + 10), spaced)


def test_printed_lines_groups_words_by_their_middles_top_down() -> None:
    words = [_word("b", 0, 30), _word("a", 0, 0), _word("c", 40, 2)]
    lines, height = geometry.printed_lines(words, 0.5)
    assert [[w for w, _, _ in line] for line in lines] == [["a", "c"], ["b"]]
    assert height == 10


@pytest.mark.parametrize(
    ("spaced", "joined"),
    [
        pytest.param(False, ["12,345"], id="no space after: run on"),
        pytest.param(True, ["12,", "345"], id="a space after: apart"),
    ],
)
def test_joined_runs_on_a_word_with_no_space_after_it(spaced: bool, joined: list[str]) -> None:
    line = [_word("12,", 0, 0, spaced), _word("345", 31, 0)]
    assert [text for text, _ in geometry.joined(line, 10.0)] == joined
