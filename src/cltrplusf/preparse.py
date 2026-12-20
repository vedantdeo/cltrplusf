"""The PDF as Docling reads it, worked out before the parse: pages whose characters mostly sit at
90 or 270 degrees, counted with their own `/Rotate`, turned upright in a temporary copy; a turned
page still printing a share level appended again as printed, a twin (`printed_pages`); and fonts
whose keys print the rupee read as ₹ (`rupees_decoded`). `docling_input` is what Docling parses
and `opened` what every reader of the page's words, glyphs and drawings opens; `key` names a
PDF's caches by its bytes and its copy. A PDF needing none of it is used as it is."""

from __future__ import annotations

import atexit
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
from pathlib import Path
from typing import cast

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

from cltrplusf.config import PDF_RUPEE_KEYS, UPRIGHT_MIN_CHARS, UPRIGHT_SHARE, UPRIGHT_TWIN_SHARE

Turns = dict[int, int]  # a 0-based page index, and the /Rotate that shows it upright


def _angles(page: pdfium.PdfPage) -> Counter[int]:
    """How many printed characters a page draws at each quarter turn, in its unrotated frame."""
    text = page.get_textpage()
    out: Counter[int] = Counter()
    for i in range(text.count_chars()):
        if pdfium_c.FPDFText_GetUnicode(text, i) <= 32:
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
        "".join(inspect.getsource(f) for f in (_angles, turns_of, _write_copy))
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


@functools.cache
def _preparse(
    path: Path, digest: str
) -> tuple[tuple[tuple[int, int], ...], tuple[tuple[int, int], ...], Path]:
    found = turns_of(path)
    if not found:
        return (), (), path
    copy = _WORK / f"{digest}-{_FINGERPRINT}.pdf"
    _write_copy(path, found, copy)
    twins = twins_of(path, found)
    if twins:
        _append_twins(path, twins, copy)
    count = len(PdfReader(str(path)).pages)
    printed = tuple((count + k + 1, n + 1) for k, n in enumerate(twins))
    return tuple(sorted(found.items())), printed, copy


def printed_pages(path: Path) -> dict[int, int]:
    """Each twin page of the copy (1-based) and the page of `path` it reprints; empty for none."""
    return dict(_preparse(path, _digest(path))[1])


def turns(path: Path) -> Turns:
    """The pages the pre-parse turns, and to which `/Rotate`."""
    return dict(_preparse(path, _digest(path))[0])


def copy_of(path: Path) -> Path:
    """The pre-parse's copy, its sideways pages turned and twins appended, or the path itself
    when no page turns; worked out once a process, kept for it only."""
    return _preparse(path, _digest(path))[2]


def key(path: Path) -> str:
    """The PDF's bytes as a cache key: its digest, and for a PDF the pre-parse turns, a mark of
    the pages turned and the pre-parse's fingerprint."""
    found = turns(path)
    if not found:
        return _digest(path)
    made = json.dumps(sorted(found.items())) + _FINGERPRINT
    if twins := printed_pages(path):
        made += json.dumps(sorted(twins.items())) + _COPY_FINGERPRINT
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
