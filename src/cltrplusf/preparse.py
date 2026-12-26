"""The PDF as Docling reads it, worked out before the parse: double pages, two printed pages on one
sheet, cut into their halves in reading order (`spreads_of`); pages whose characters mostly sit at
90 or 270 degrees, counted with their own `/Rotate`, turned upright in a temporary copy; a turned
page still printing a share level appended again as printed, a twin (`twin_pages`); and fonts
whose keys print the rupee read as ₹ (`rupees_decoded`). `docling_input` is what Docling parses
and `opened` what every reader of the page's words, glyphs and drawings opens; `printed_pages` is
the copy's pages as the PDF's; `key` names a PDF's caches by its bytes and its copy. A PDF needing
none of it is used as it is."""

from __future__ import annotations

import atexit
import ctypes
import functools
import hashlib
import inspect
import json
import math
import re
import shutil
import tempfile
from collections import Counter
from collections.abc import Sequence
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple, cast

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from docling.datamodel.base_models import DocumentStream
from pypdf import PdfReader, PdfWriter
from pypdf._codecs.adobe_glyphs import adobe_glyphs
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    PdfObject,
    StreamObject,
)

from cltrplusf.config import (
    PDF_RUPEE_KEYS,
    SPREAD_BACKGROUND,
    SPREAD_BAND_MAX,
    SPREAD_CELL_GAP,
    SPREAD_EDGE,
    SPREAD_LEVEL,
    SPREAD_LINE_GAP,
    SPREAD_LINE_MIN,
    SPREAD_MIN_RATIO,
    SPREAD_MIN_WIDTH,
    SPREAD_NAMED,
    SPREAD_REACH,
    UPRIGHT_MIN_CHARS,
    UPRIGHT_SHARE,
    UPRIGHT_TWIN_SHARE,
)
from cltrplusf.geometry import PdfBox, PdfWord, crop_box, page_words, shows, split_runs

Turns = dict[int, int]  # a 0-based page index, and the /Rotate that shows it upright


_NUMBER = re.compile(r"(?<![\d.,/-])\d{1,4}(?![\d.,/-]|\s*%)")
_LETTERS = re.compile(r"[A-Za-z]{2,}")
_EMPTY = {"NA", "N.A.", "Nil", "nil", "NIL"}  # a cell of words that says there is no figure


def _double(page: pdfium.PdfPage) -> bool:
    """Whether an unrotated page has the shape of two side by side."""
    left, bottom, right, top = crop_box(page)
    width = right - left
    wide = width >= SPREAD_MIN_WIDTH and width >= SPREAD_MIN_RATIO * (top - bottom)
    return wide and page.get_rotation() == 0


def _numbered(page: pdfium.PdfPage) -> bool:
    """Whether a page prints two consecutive numbers, one in each half of its foot or its head."""
    left, bottom, right, top = crop_box(page)
    middle, edge = (left + right) / 2, SPREAD_EDGE * (top - bottom)
    text = page.get_textpage()
    for low, high in ((bottom, bottom + edge), (top - edge, top)):
        first, second = (
            {int(n) for n in _NUMBER.findall(text.get_text_bounded(a, low, b, high))}
            for a, b in ((left, middle), (middle, right))
        )
        if any(n + 1 in second for n in first):
            return True
    return False


def drawn_shapes(page: pdfium.PdfPage) -> list[PdfBox]:
    """The box of each shape a double page draws between its head and foot, backgrounds left out,
    measured from its crop box's corner."""
    left, bottom, right, top = crop_box(page)
    width, height = right - left, top - bottom
    out: list[PdfBox] = []
    kinds = [pdfium_c.FPDF_PAGEOBJ_PATH, pdfium_c.FPDF_PAGEOBJ_SHADING]
    for shape in page.get_objects(filter=kinds, max_depth=15):
        x1, y1, x2, y2 = shape.get_bounds()
        x1, y1, x2, y2 = x1 - left, y1 - bottom, x2 - left, y2 - bottom
        background = x2 - x1 >= SPREAD_BACKGROUND * width and y2 - y1 > SPREAD_BAND_MAX
        if y1 >= SPREAD_EDGE * height and y2 <= (1 - SPREAD_EDGE) * height and not background:
            out.append((x1, y1, x2, y2))
    return out


def row_lines(drawn: Sequence[PdfBox], start: float, end: float) -> list[float]:
    """The heights of the row lines drawn from `start` to `end` across, bottom to top: a line's
    own, a band's two edges."""
    heights: list[float] = []
    for x1, y1, x2, y2 in drawn:
        within = x1 >= start - SPREAD_LEVEL and x2 <= end + SPREAD_LEVEL
        if within and x2 - x1 >= SPREAD_LINE_MIN and y2 - y1 <= SPREAD_BAND_MAX:
            heights += [(y1 + y2) / 2] if y2 - y1 < SPREAD_LINE_GAP else [y1, y2]
    heights.sort()
    out: list[float] = []
    for y in heights:
        if not out or y - out[-1] > SPREAD_LINE_GAP:
            out.append(y)
    return out


def _labelled(words: Sequence[PdfWord], rows: Sequence[float], start: float, end: float) -> bool:
    """Whether the first column printed from `start` to `end` names most of the rows between the
    lines `rows`: words, a different one in each; figures, dashes and repeats name none."""
    cells: list[str] = []
    for low, high in pairwise(rows):
        row = [
            (box, text)
            for text, box, _ in words
            if start <= box[0] < end and low <= (box[1] + box[3]) / 2 < high
        ]
        row.sort()
        if not row:
            continue
        cell, reach = [row[0][1]], row[0][0][2]
        for box, text in row[1:]:
            if box[0] - reach > SPREAD_CELL_GAP:
                break
            cell.append(text)
            reach = max(reach, box[2])
        cells.append(" ".join(cell))
    names = {c for c in cells if _LETTERS.search(c) and c not in _EMPTY}
    return len(names) > SPREAD_NAMED * len(cells)


def _table_spans(page: pdfium.PdfPage, drawn: Sequence[PdfBox]) -> bool:
    """Whether one table runs over a double page's middle: every row line of the right half level
    with one of the left, and row labels printed on the left only."""
    left, _, right, _ = crop_box(page)
    width = right - left
    first, second = row_lines(drawn, 0, width / 2), row_lines(drawn, width / 2, width)
    if len(second) < 2 or not all(any(abs(y - z) <= SPREAD_LEVEL for z in first) for y in second):
        return False
    words = page_words(page)
    if not _labelled(words, first, 0, width / 2):
        return False
    return not _labelled(words, second, width / 2, width)


def _spans(page: pdfium.PdfPage) -> bool:
    """Whether something printed runs over a double page's middle: a line of text, a drawing that
    is no background, or a table (`_table_spans`)."""
    left, _, right, _ = crop_box(page)
    middle = (left + right) / 2
    text = page.get_textpage()
    rects = (text.get_rect(i) for i in range(text.count_rects()))
    if any(x1 < middle < x2 for x1, _, x2, _ in rects):
        return True
    drawn, half = drawn_shapes(page), (right - left) / 2
    if any(x1 < half - SPREAD_REACH and x2 > half + SPREAD_REACH for x1, _, x2, _ in drawn):
        return True
    return _table_spans(page, drawn)


def double_pages(pdf: pdfium.PdfDocument) -> list[int]:
    """The pages (0-based) with the shape of two side by side."""
    return [n for n in range(len(pdf)) if _double(pdf[n])]


def spreads_of(path: Path) -> list[int]:
    """The double pages (0-based) to cut in two: those nothing spans (`_spans`), in a PDF printing
    a pair of page numbers on at least one double page (`_numbered`)."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        double = double_pages(pdf)
        if not any(_numbered(pdf[n]) for n in double):
            return []
        return [n for n in double if not _spans(pdf[n])]
    finally:
        pdf.close()


def _write_halves(path: Path, spreads: Sequence[int], copy: Path) -> None:
    """`path` with each of `spreads` as two pages, its left half then its right."""
    source, out = pdfium.PdfDocument(str(path)), pdfium.PdfDocument(str(path))
    try:
        count = len(source)
        out.import_pages(source, pages=list(spreads))  # the right halves, moved into place below
        right_half = {n: count + k for k, n in enumerate(spreads)}
        order = [k for n in range(count) for k in (n, right_half.get(n)) if k is not None]
        moved = pdfium_c.FPDF_MovePages(out.raw, (ctypes.c_int * len(order))(*order), len(order), 0)
        if not moved:
            raise RuntimeError(f"{path.name}: pdfium could not put its cut pages in order")
        for k, n in enumerate(spreads):
            left, bottom, right, top = crop_box(source[n])
            middle = (left + right) / 2
            for at, start, end in ((n + k, left, middle), (n + k + 1, middle, right)):
                page = out[at]
                for set_box in (
                    page.set_mediabox,
                    page.set_cropbox,
                    page.set_bleedbox,
                    page.set_trimbox,
                    page.set_artbox,
                ):
                    set_box(start, bottom, end, top)
        out.save(str(copy))
    finally:
        out.close()
        source.close()


def _angles(page: pdfium.PdfPage) -> Counter[int]:
    """How many characters a page shows at each quarter turn, in its unrotated frame."""
    text, seen = page.get_textpage(), shows(page)
    out: Counter[int] = Counter()
    for i in range(text.count_chars()):
        if pdfium_c.FPDFText_GetUnicode(text, i) <= 32 or not seen(text.get_charbox(i)):
            continue
        angle = pdfium_c.FPDFText_GetCharAngle(text, i)
        if angle >= 0:
            out[round(math.degrees(angle) / 90) % 4 * 90] += 1
    return out


def turns_of(path: Path) -> Turns:
    """Each sideways page and the `/Rotate` that shows it upright: its characters' main angle and
    its own rotation, added, at 90 or 270 on at least `UPRIGHT_SHARE` of its characters."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        out: Turns = {}
        for n in range(len(pdf)):
            page = pdf[n]
            rotation = page.get_rotation()
            shown: Counter[int] = Counter()
            for angle, count in _angles(page).items():
                shown[(angle + rotation) % 360] += count
            total = sum(shown.values())
            sideways = max((90, 270), key=lambda a: shown[a])
            if total >= UPRIGHT_MIN_CHARS and shown[sideways] > UPRIGHT_SHARE * total:
                out[n] = (rotation + (90 if sideways == 270 else 270)) % 360
        return out
    finally:
        pdf.close()


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _write_copy(path: Path, found: Turns, copy: Path) -> None:
    writer = PdfWriter(clone_from=path)
    for n, rotation in found.items():
        writer.pages[n][NameObject("/Rotate")] = NumberObject(rotation)
    partial = copy.with_suffix(".partial")
    with partial.open("wb") as out:
        writer.write(out)
    partial.replace(copy)


# Everything that decides the pre-parse: the turn rule, its settings, and how the copy is written.
_FINGERPRINT = hashlib.sha256(
    (
        "".join(inspect.getsource(f) for f in (shows, _angles, turns_of, _write_copy))
        + f"|{UPRIGHT_MIN_CHARS}|{UPRIGHT_SHARE}"
    ).encode()
).hexdigest()[:8]


def twins_of(path: Path, turned: Turns) -> list[int]:
    """The turned pages (0-based) still printing at least `UPRIGHT_TWIN_SHARE` of their characters
    level, counted with their own `/Rotate`: a level table beside a sideways one."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        out: list[int] = []
        for n in sorted(turned):
            page = pdf[n]
            counts = _angles(page)
            level = sum(c for a, c in counts.items() if (a + page.get_rotation()) % 180 == 0)
            if level >= UPRIGHT_TWIN_SHARE * sum(counts.values()):
                out.append(n)
        return out
    finally:
        pdf.close()


def _append_twins(path: Path, twins: Sequence[int], copy: Path) -> None:
    """Each of `twins` (0-based pages of `path`) appended to the end of `copy`, as printed."""
    writer = PdfWriter(clone_from=copy)
    source = PdfReader(str(path))
    for n in twins:
        writer.add_page(source.pages[n])
    partial = copy.with_suffix(".partial")
    with partial.open("wb") as out:
        writer.write(out)
    partial.replace(copy)


_WORK = Path(tempfile.mkdtemp(prefix="cltrplusf-preparse-"))  # turned copies, this process only
atexit.register(shutil.rmtree, _WORK, ignore_errors=True)


class _Copy(NamedTuple):
    """The pre-parse of a PDF: the file read, the pages cut in two (0-based, of the PDF), those
    turned and their `/Rotate` (0-based, of the copy), each twin and the page it reprints (1-based,
    of the copy), and the PDF's page for each page of the copy numbered otherwise."""

    path: Path
    spreads: tuple[int, ...]
    turned: tuple[tuple[int, int], ...]
    twins: tuple[tuple[int, int], ...]
    printed: tuple[tuple[int, int], ...]


@functools.cache
def _preparse(path: Path, digest: str) -> _Copy:
    base, spreads = path, spreads_of(path)
    if spreads:
        base = _WORK / f"{digest}-{_SPREAD_FINGERPRINT}-halves.pdf"
        _write_halves(path, spreads, base)
    count = len(PdfReader(str(path)).pages) if spreads else 0
    pages = [n + 1 for n in range(count) for _ in range(2 if n in set(spreads) else 1)]
    found = turns_of(base)
    if not found:
        return _Copy(base, tuple(spreads), (), (), tuple(enumerate(pages, start=1)))
    copy = _WORK / f"{digest}-{_FINGERPRINT}.pdf"
    _write_copy(base, found, copy)
    turned = twins_of(base, found)
    if turned:
        _append_twins(base, turned, copy)
    count = len(PdfReader(str(base)).pages)
    twins = tuple((count + k + 1, n + 1) for k, n in enumerate(turned))
    printed = (
        (*enumerate(pages, start=1), *((twin, pages[n - 1]) for twin, n in twins))
        if spreads
        else twins
    )
    return _Copy(copy, tuple(spreads), tuple(sorted(found.items())), twins, tuple(printed))


def printed_pages(path: Path) -> dict[int, int]:
    """The page of `path` a page of the copy prints (both 1-based): each twin's, and every page's
    once a double page is cut; empty when the copy's pages are the PDF's."""
    return dict(_preparse(path, _digest(path)).printed)


def twin_pages(path: Path) -> dict[int, int]:
    """Each twin page of the copy and the page of the copy it reprints, both 1-based."""
    return dict(_preparse(path, _digest(path)).twins)


def spreads(path: Path) -> list[int]:
    """The double pages of the PDF the pre-parse cuts in two, 0-based."""
    return list(_preparse(path, _digest(path)).spreads)


def turns(path: Path) -> Turns:
    """The pages of the copy the pre-parse turns, and to which `/Rotate`."""
    return dict(_preparse(path, _digest(path)).turned)


def copy_of(path: Path) -> Path:
    """The pre-parse's copy, its double pages cut, sideways pages turned and twins appended, or the
    path itself when no page needs it; worked out once a process, kept for it only."""
    return _preparse(path, _digest(path)).path


def key(path: Path) -> str:
    """The PDF's bytes as a cache key: its digest, and for a PDF the pre-parse changes, a mark of
    the pages cut and turned and the pre-parse's fingerprints."""
    found, cut = turns(path), spreads(path)
    if not found and not cut:
        return _digest(path)
    made = json.dumps(sorted(found.items())) + _FINGERPRINT
    if twins := twin_pages(path):
        made += json.dumps(sorted(twins.items())) + _COPY_FINGERPRINT
    if cut:
        made += json.dumps(cut) + _SPREAD_FINGERPRINT
    return f"{_digest(path)}u{hashlib.sha256(made.encode()).hexdigest()[:6]}"


def fingerprint() -> str:
    """The hash of everything that decides the pre-parse."""
    return _FINGERPRINT


_BFCHAR_BLOCK = re.compile(rb"beginbfchar(.*?)endbfchar", re.DOTALL)
_BFCHAR = re.compile(rb"(<[0-9A-Fa-f]+>\s*)<([0-9A-Fa-f]{4})>")
_RUPEE = "\u20b9"


def _family(font: DictionaryObject) -> str:
    """A font's family: its name without the subset tag or the style, `ABCDEF+IndianRupee-Regular`
    being `IndianRupee`."""
    return str(font.get("/BaseFont", "")).lstrip("/").split("+")[-1].split("-")[0]


def _rupee_entries(cmap: bytes, keys: str) -> bytes:
    """A ToUnicode map with every single-character entry reading as one of `keys` read as ₹."""

    def entry(match: re.Match[bytes]) -> bytes:
        read = chr(int(match.group(2), 16))
        return match.group(1) + (b"<20B9>" if read in keys else b"<" + match.group(2) + b">")

    return _BFCHAR_BLOCK.sub(lambda block: _BFCHAR.sub(entry, block.group(0)), cmap)


def _simple_font_map(font: DictionaryObject, keys: str) -> bytes | None:
    """A ToUnicode map for a one-byte WinAnsi font, each code read as its encoding reads it and the
    codes for `keys` as ₹; None for any other encoding."""
    encoding = font.get("/Encoding")
    encoding = encoding.get_object() if encoding is not None else None
    differences: list[object] = []
    if isinstance(encoding, DictionaryObject):
        differences = list(cast(ArrayObject, encoding.get("/Differences", ArrayObject())))
        encoding = encoding.get("/BaseEncoding")
    if encoding != "/WinAnsiEncoding":
        return None
    read: dict[int, str] = {}
    for code in range(0x20, 0x100):
        try:
            read[code] = bytes([code]).decode("cp1252")
        except UnicodeDecodeError:
            continue
    code = 0
    for item in differences:
        if isinstance(item, int):
            code = item
            continue
        glyph = adobe_glyphs.get(str(item))
        if glyph is None:
            read.pop(code, None)
        else:
            read[code] = glyph
        code += 1
    entries = [
        f"<{code:02X}> <{ord(_RUPEE if text in keys else text):04X}>"
        for code, text in sorted(read.items())
        if len(text) == 1
    ]
    blocks = (entries[i : i + 100] for i in range(0, len(entries), 100))
    return (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        + "".join(
            f"{len(block)} beginbfchar\n" + "\n".join(block) + "\nendbfchar\n" for block in blocks
        )
        + "endcmap CMapName currentdict /CMap defineresource pop end end\n"
    ).encode()


def _fonts_of(resources: PdfObject | None, seen: set[int]) -> list[DictionaryObject]:
    """Every font a page's resources reach, through the form XObjects it draws too; `seen` holds
    the forms already walked, so a form that draws itself ends."""
    if resources is None:
        return []
    held = cast(DictionaryObject, resources.get_object())
    found: list[DictionaryObject] = []
    fonts = held.get("/Font")
    for ref in (
        cast(DictionaryObject, fonts.get_object()) if fonts else DictionaryObject()
    ).values():
        found.append(cast(DictionaryObject, ref.get_object()))
    forms = held.get("/XObject")
    for ref in (
        cast(DictionaryObject, forms.get_object()) if forms else DictionaryObject()
    ).values():
        form = ref.get_object()
        if (
            isinstance(form, StreamObject)
            and form.get("/Subtype") == "/Form"
            and id(form) not in seen
        ):
            seen.add(id(form))
            found += _fonts_of(form.get("/Resources"), seen)
    return found


def rupees_decoded(path: Path) -> Path | DocumentStream:
    """The PDF in memory with the keys `PDF_RUPEE_KEYS` names read as ₹ in their fonts, those its
    form XObjects draw with included; the path itself if no font needed it."""
    writer = PdfWriter(clone_from=path)
    changed = False
    seen: set[int] = set()
    for page in writer.pages:
        for font in _fonts_of(page.get("/Resources"), seen):
            keys = PDF_RUPEE_KEYS.get(_family(font))
            if keys is None:
                continue
            if "/ToUnicode" in font:
                stream = cast(StreamObject, font["/ToUnicode"].get_object())
                before = stream.get_data()
                after = _rupee_entries(before, keys)
                if after != before:
                    stream.set_data(after)
                    changed = True
            elif (cmap := _simple_font_map(font, keys)) is not None:
                stream = DecodedStreamObject()
                stream.set_data(cmap)
                font[NameObject("/ToUnicode")] = writer._add_object(stream)  # no public way in
                changed = True
    if not changed:
        return path
    out = BytesIO()
    writer.write(out)
    out.seek(0)
    return DocumentStream(name=path.name, stream=out)


def docling_input(path: Path) -> Path | DocumentStream:
    """What Docling parses for the PDF at `path`: its copy (`copy_of`), its ₹ read as ₹."""
    return rupees_decoded(copy_of(path))


def opened(path: Path) -> pdfium.PdfDocument:
    """The PDF at `path` opened as Docling read it (`docling_input`)."""
    decoded = docling_input(path)
    return pdfium.PdfDocument(decoded if isinstance(decoded, Path) else decoded.stream.getvalue())


# What decides the copy Docling reads, apart from `_FINGERPRINT`: a PDF with no twin keeps its key.
_COPY_FINGERPRINT = hashlib.sha256(
    (
        "".join(inspect.getsource(f) for f in (twins_of, _append_twins)) + f"|{UPRIGHT_TWIN_SHARE}"
    ).encode()
).hexdigest()[:8]


# What decides which double pages are cut, and how; only a PDF with one has it in its key.
_SPREAD_FINGERPRINT = hashlib.sha256(
    (
        "".join(
            inspect.getsource(f)
            for f in (
                crop_box,
                split_runs,
                page_words,
                _double,
                double_pages,
                _numbered,
                drawn_shapes,
                row_lines,
                _labelled,
                _table_spans,
                _spans,
                spreads_of,
                _write_halves,
            )
        )
        + f"|{_NUMBER.pattern}|{_LETTERS.pattern}|{sorted(_EMPTY)}|{SPREAD_MIN_WIDTH}"
        + f"|{SPREAD_MIN_RATIO}|{SPREAD_EDGE}|{SPREAD_REACH}|{SPREAD_BACKGROUND}|{SPREAD_BAND_MAX}"
        + f"|{SPREAD_LINE_MIN}|{SPREAD_LINE_GAP}|{SPREAD_LEVEL}|{SPREAD_CELL_GAP}|{SPREAD_NAMED}"
    ).encode()
).hexdigest()[:8]


def spread_fingerprint() -> str:
    """The hash of everything deciding which double pages are cut in two and how."""
    return _SPREAD_FINGERPRINT


def copy_fingerprint() -> str:
    """The hash of everything deciding which turned pages get a twin and how it is appended."""
    return _COPY_FINGERPRINT


# What decides how a PDF's fonts read as ₹ for every reader, Docling first.
_RUPEE_FINGERPRINT = hashlib.sha256(
    (
        "".join(
            inspect.getsource(f)
            for f in (_family, _rupee_entries, _simple_font_map, _fonts_of, rupees_decoded)
        )
        + inspect.getsource(docling_input)
        + f"|{sorted(PDF_RUPEE_KEYS.items())}"
    ).encode()
).hexdigest()[:12]


def rupee_fingerprint() -> str:
    """The hash of everything that decides how a PDF's fonts read as ₹."""
    return _RUPEE_FINGERPRINT
