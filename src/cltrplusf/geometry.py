"""Where things sit on a PDF page: boxes in the page's own space and on the page as displayed,
its words and characters placed there, words grouped into printed lines, and Docling items'
boxes. Free of internal imports."""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import DocItem

Box = tuple[float, float, float, float]  # left, top, right, bottom on the page as displayed
PdfBox = tuple[float, float, float, float]  # left, bottom, right, top in the page's own space
PdfWord = tuple[str, PdfBox, bool]  # its text, box, and whether a space follows it
Word = tuple[str, Box, bool]
Char = tuple[str, PdfBox | None]  # a character and its box; None for a space or line break
Printed = tuple[str, float, float, int | None]  # a character, its middle as displayed, its turn


@dataclass(frozen=True)
class Rule:
    """A drawn line: horizontal at `at` (its y) from `start` to `end` along x, or vertical at `at`
    (its x) from `start` to `end` along y; page points as displayed, y down."""

    horizontal: bool
    at: float
    start: float
    end: float


GRID = 8.0  # points per cell of the index that finds a run's characters


def split_runs(chars: Sequence[Char], runs: Sequence[tuple[str, PdfBox]]) -> list[PdfWord]:
    """Each text run split at the spaces between its characters, a piece boxed by its own; a run
    none of whose characters lie inside it is kept whole. A run's last piece is followed by a
    space only when the run's text ends in one."""
    centres: dict[int, tuple[float, float]] = {
        i: ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        for i, (_, box) in enumerate(chars)
        if box is not None
    }
    grid: dict[tuple[int, int], list[int]] = {}
    for i, (x, y) in centres.items():
        grid.setdefault((int(x // GRID), int(y // GRID)), []).append(i)
    used: set[int] = set()
    out: list[PdfWord] = []
    for text, (left, bottom, right, top) in runs:
        spaced = text.endswith(" ")  # a line break alone does not end a word
        near = {
            i
            for gx in range(int((left - 1) // GRID), int((right + 1) // GRID) + 1)
            for gy in range(int((bottom - 1) // GRID), int((top + 1) // GRID) + 1)
            for i in grid.get((gx, gy), [])
        }
        mine = sorted(
            i
            for i in near - used
            if left - 0.5 <= centres[i][0] <= right + 0.5
            and bottom - 0.5 <= centres[i][1] <= top + 0.5
        )
        if not mine:
            out.append((text.strip(), (left, bottom, right, top), spaced))
            continue
        used.update(mine)
        word, box, last = "", None, -1
        for i in mine:
            if word and any(chars[j][0].isspace() for j in range(last + 1, i)):
                out.append((word, box or (left, bottom, right, top), True))
                word, box = "", None
            char, cbox = chars[i]
            if cbox is None:
                continue
            word += char
            box = cbox if box is None else union(box, cbox)
            last = i
        if word:
            out.append((word, box or (left, bottom, right, top), spaced))
    return [w for w in out if w[0]]


def union(a: PdfBox, b: PdfBox) -> PdfBox:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def page_words(page: pdfium.PdfPage) -> list[PdfWord]:
    """The words a PDF page shows, in its own space, measured from its crop box's corner."""
    text = page.get_textpage()
    seen = shows(page)
    try:
        chars: list[Char] = []
        for i in range(text.count_chars()):
            char = chr(pdfium_c.FPDFText_GetUnicode(text.raw, i))
            chars.append((char, None if char.isspace() else text.get_charbox(i)))
        runs = [
            (text.get_text_bounded(*box), box)
            for box in (text.get_rect(i) for i in range(text.count_rects()))
            if seen(box)
        ]
        left, bottom, _, _ = crop_box(page)
        return [
            (word, (x1 - left, y1 - bottom, x2 - left, y2 - bottom), spaced)
            for word, (x1, y1, x2, y2), spaced in split_runs(chars, runs)
        ]
    finally:
        text.close()


def crop_box(page: pdfium.PdfPage) -> PdfBox:
    """The part of a page shown, as left, bottom, right, top; its media box when it has no crop."""
    box = page.get_cropbox() or page.get_mediabox()
    if box is None:
        raise ValueError("a PDF page with neither a crop box nor a media box")
    return box


def shows(page: pdfium.PdfPage) -> Callable[[PdfBox], bool]:
    """Whether a box as pdfium gives it has its middle on the part of `page` shown: pdfium reads
    what a crop hides too."""
    left, bottom, right, top = crop_box(page)

    def shown(box: PdfBox) -> bool:
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        return left <= x <= right and bottom <= y <= top

    return shown


def displayed(box: PdfBox, rotation: int, width: float, height: float) -> Box:
    """A box in the page's own space, `width` by `height` unrotated, on the page as displayed
    after turning it `rotation` degrees clockwise."""
    left, bottom, right, top = box
    corners = {
        0: ((left, height - top), (right, height - bottom)),
        90: ((bottom, left), (top, right)),
        180: ((width - right, bottom), (width - left, top)),
        270: ((height - top, width - right), (height - bottom, width - left)),
    }[rotation % 360]
    (x1, y1), (x2, y2) = corners
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def on_display(words: Sequence[PdfWord], rotation: int, width: float, height: float) -> list[Word]:
    """A page's words placed on the page as displayed (`displayed`)."""
    return [(word, displayed(box, rotation, width, height), spaced) for word, box, spaced in words]


def raw_of(box: Box, rotation: int, width: float, height: float) -> PdfBox:
    """`line_rows.displayed` undone: a box on the page as displayed back in the page's own space."""
    x1, y1, x2, y2 = box
    return {
        0: (x1, height - y2, x2, height - y1),
        90: (y1, x1, y2, x2),
        180: (width - x2, y1, width - x1, y2),
        270: (width - y2, height - x2, width - y1, height - x1),
    }[rotation % 360]


def displayer(page: pdfium.PdfPage) -> Callable[[PdfBox], Box]:
    """A box as pdfium gives it, from the media box's corner, on `page` as displayed."""
    left, bottom, right, top = crop_box(page)
    rotation, width, height = page.get_rotation(), right - left, top - bottom

    def shown(box: PdfBox) -> Box:
        x1, y1, x2, y2 = box
        return displayed((x1 - left, y1 - bottom, x2 - left, y2 - bottom), rotation, width, height)

    return shown


def page_chars(page: pdfium.PdfPage) -> list[Printed]:
    """Each printed character a page shows (spaces and controls left out), its middle as
    displayed, and the quarter turn it prints at in the page's own space; None when pdfium gives
    it no angle."""
    shown, seen = displayer(page), shows(page)
    text = page.get_textpage()
    out: list[Printed] = []
    for i in range(text.count_chars()):
        code = pdfium_c.FPDFText_GetUnicode(text, i)
        if code <= 32 or not seen(text.get_charbox(i)):
            continue
        angle = pdfium_c.FPDFText_GetCharAngle(text, i)
        x0, y0, x1, y1 = shown(text.get_charbox(i))
        turn = round(math.degrees(angle) / 90) % 4 * 90 if angle >= 0 else None
        out.append((chr(code), (x0 + x1) / 2, (y0 + y1) / 2, turn))
    return out


def printed_box(box: Box, turned: pdfium.PdfPage, printed: pdfium.PdfPage) -> Box:
    """A box on a turned page, as displayed, on the same page displayed as `printed` shows it."""
    left, bottom, right, top = crop_box(printed)
    width, height = right - left, top - bottom
    raw = raw_of(box, turned.get_rotation(), width, height)
    return displayed(raw, printed.get_rotation(), width, height)


def box_of(document: DoclingDocument, item: DocItem) -> Box:
    """An item's box on its page as Docling displays it, from the top left."""
    number = item.prov[0].page_no
    return item.prov[0].bbox.to_top_left_origin(document.pages[number].size.height).as_tuple()


def mid_y(box: Box) -> float:
    return (box[1] + box[3]) / 2


def printed_lines(words: Sequence[Word], gap: float) -> tuple[list[list[Word]], float]:
    """Words grouped into printed lines top to bottom, and their median height."""
    ordered = sorted(words, key=_middle_of)
    height = statistics.median(box[3] - box[1] for _, box, _ in ordered)
    lines: list[list[Word]] = []
    middle = 0.0
    for word in ordered:
        y = mid_y(word[1])
        if lines and y - middle <= height * gap:
            lines[-1].append(word)
            middle = statistics.fmean(mid_y(b) for _, b, _ in lines[-1])
        else:
            lines.append([word])
            middle = y
    return lines, height


def _middle_of(word: Word) -> float:
    return mid_y(word[1])


def joined(line: Sequence[Word], height: float) -> list[tuple[str, Box]]:
    """A line's words left to right, each with no space after it joined to the next when that
    starts within `height` of its end."""
    out: list[tuple[str, Box]] = []
    runs_on = False
    for text, box, spaced in line:
        if runs_on and out and abs(box[0] - out[-1][1][2]) < height:
            before, (l0, t0, _, b0) = out[-1]
            out[-1] = (before + text, (l0, min(t0, box[1]), box[2], max(b0, box[3])))
        else:
            out.append((text, box))
        runs_on = not spaced
    return out
