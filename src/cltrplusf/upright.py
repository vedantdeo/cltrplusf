"""Pages drawn sideways turned upright before a parse: a page whose characters mostly sit at 90 or
270 degrees, counted with its own `/Rotate`, gets the rotation that shows it upright, in a
temporary copy. A PDF with no such page is used as it is, under its own key."""

from __future__ import annotations

import atexit
import functools
import hashlib
import inspect
import json
import math
import shutil
import tempfile
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from pypdf import PdfWriter
from pypdf.generic import NameObject, NumberObject

from cltrplusf.config import UPRIGHT_MIN_CHARS, UPRIGHT_SHARE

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


_WORK = Path(tempfile.mkdtemp(prefix="cltrplusf-upright-"))  # turned copies, this process only
atexit.register(shutil.rmtree, _WORK, ignore_errors=True)


@functools.cache
def _preparse(path: Path, digest: str) -> tuple[tuple[tuple[int, int], ...], Path]:
    found = turns_of(path)
    if not found:
        return (), path
    copy = _WORK / f"{digest}-{_FINGERPRINT}.pdf"
    _write_copy(path, found, copy)
    return tuple(sorted(found.items())), copy


def preparse(path: Path) -> tuple[Turns, Path]:
    """The pages turned and the PDF Docling reads: a temporary copy with those pages upright, or
    the path itself when none turns. Worked out each time, not cached; held for this process."""
    found, read = _preparse(path, _digest(path))
    return dict(found), read


def turns(path: Path) -> Turns:
    """The pages the pre-parse turns, and to which `/Rotate`."""
    return preparse(path)[0]


def upright(path: Path) -> Path:
    """The PDF Docling reads: the pre-parse's copy, or the path itself when no page turns."""
    return preparse(path)[1]


def key(path: Path) -> str:
    """The PDF's bytes as a cache key: its digest, and for a PDF the pre-parse turns, a mark of
    the pages turned and the pre-parse's fingerprint."""
    found = turns(path)
    if not found:
        return _digest(path)
    made = json.dumps(sorted(found.items())) + _FINGERPRINT
    return f"{_digest(path)}u{hashlib.sha256(made.encode()).hexdigest()[:6]}"


def fingerprint() -> str:
    """The hash of everything that decides the pre-parse."""
    return _FINGERPRINT
