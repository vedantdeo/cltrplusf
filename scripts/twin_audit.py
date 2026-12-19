"""Audit each twinned page: every printed character in exactly one kept item, and each item's box on
the page as printed, with the copy it was kept from. Reads cached parses only; never parses.

    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/twin_audit.py OUT_DIR [NAME ...]
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from docling_core.types.doc.common.content_layer import ContentLayer
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import DocItem
from PIL import Image, ImageDraw

from cltrplusf import corpus, line_rows, upright

Box = tuple[float, float, float, float]
SCALE = 2  # pixels a point in the page images
SLACK = 1.0  # points a character's centre may sit outside an item's box
COLOURS = {"turned": (230, 120, 0), "twin": (30, 90, 220)}


@dataclass(frozen=True)
class Placed:
    """One Docling item on a twinned page: the copy it was read on, its box as printed, whether
    `levelled` kept it, and its place in the document's reading order once levelled."""

    copy: str
    label: str
    text: str
    box: Box
    kept: bool
    order: int | None


def raw_of(box: Box, rotation: int, width: float, height: float) -> Box:
    """`line_rows.displayed` undone: a box on the page as displayed back in the page's own space."""
    x1, y1, x2, y2 = box
    return {
        0: (x1, height - y2, x2, height - y1),
        90: (y1, x1, y2, x2),
        180: (width - x2, y1, width - x1, y2),
        270: (width - y2, height - x2, width - y1, height - x1),
    }[rotation % 360]


def _items(document: DoclingDocument, pages: set[int]) -> list[tuple[DocItem, int, Box]]:
    layers = {ContentLayer.BODY, ContentLayer.FURNITURE}
    out: list[tuple[DocItem, int, Box]] = []
    for item, _ in document.iterate_items(traverse_pictures=True, included_content_layers=layers):
        if isinstance(item, DocItem) and item.prov and item.prov[0].page_no in pages:
            number = item.prov[0].page_no
            box = item.prov[0].bbox.to_top_left_origin(document.pages[number].size.height)
            out.append((item, number, box.as_tuple()))
    return out


def _signature(item: DocItem, number: int, box: Box) -> tuple[object, ...]:
    return (number, item.label, getattr(item, "text", ""), tuple(round(v, 2) for v in box))


def _chars(page: pdfium.PdfPage) -> list[tuple[str, float, float]]:
    """Each printed character of a page and its centre on the page as displayed."""
    left, bottom, right, top = line_rows.crop_box(page)
    rotation = page.get_rotation()
    text = page.get_textpage()
    out: list[tuple[str, float, float]] = []
    for i in range(text.count_chars()):
        code = pdfium_c.FPDFText_GetUnicode(text, i)
        if code <= 32:
            continue
        a, b, c, d = text.get_charbox(i)
        x0, y0, x1, y1 = line_rows.displayed(
            (a - left, b - bottom, c - left, d - bottom), rotation, right - left, top - bottom
        )
        out.append((chr(code), (x0 + x1) / 2, (y0 + y1) / 2))
    return out


def _inside(x: float, y: float, box: Box) -> bool:
    return box[0] - SLACK <= x <= box[2] + SLACK and box[1] - SLACK <= y <= box[3] + SLACK


def audit_page(
    raw: DoclingDocument, kept: DoclingDocument, path: Path, page: int, twin: int
) -> tuple[list[Placed], dict[str, object]]:
    """The items of one twinned page, placed as printed, and its character coverage."""
    source, copy = pdfium.PdfDocument(str(path)), pdfium.PdfDocument(str(upright.upright(path)))
    try:
        printed = source[page - 1]
        left, bottom, right, top = line_rows.crop_box(printed)
        width, height = right - left, top - bottom
        turned_rotation, printed_rotation = copy[page - 1].get_rotation(), printed.get_rotation()
        order = {
            _signature(item, n, box): k
            for k, (item, n, box) in enumerate(_items(kept, {page, twin}))
        }
        placed: list[Placed] = []
        for item, number, box in _items(raw, {page, twin}):
            shown = box
            if number == page:
                shown = line_rows.displayed(
                    raw_of(box, turned_rotation, width, height), printed_rotation, width, height
                )
            k = order.get(_signature(item, number, box))
            text = getattr(item, "text", "") or item.label
            placed.append(
                Placed(
                    "turned" if number == page else "twin",
                    str(item.label),
                    text[:60],
                    shown,
                    k is not None,
                    k,
                )
            )
        chars = _chars(printed)
        lost, twice, missed = [], [], []
        for char, x, y in chars:
            texts = [p for p in placed if p.label != "picture"]  # its text is its children's
            anywhere = sum(_inside(x, y, p.box) for p in texts)
            holders = [p for p in texts if p.kept and _inside(x, y, p.box)]
            held = len(holders)
            copies = {p.copy for p in holders}  # one copy nests items (a caption in its table)
            if not anywhere:
                missed.append((char, x, y))
            elif not held:
                lost.append((char, x, y))
            elif len(copies) > 1:
                twice.append((char, x, y))
        coverage: dict[str, object] = {
            "chars": len(chars),
            "never read": len(missed),  # in no item of either copy: Docling's gap, not ours
            "lost": len(lost),  # in an item of some copy, but in none kept
            "kept twice": len(twice),  # inside kept items of both copies
            "lost text": "".join(c for c, _, _ in lost)[:120],
            "twice text": "".join(c for c, _, _ in twice)[:120],
            "_points": {"never read": missed, "lost": lost, "kept twice": twice},
        }
        return placed, coverage
    finally:
        source.close()
        copy.close()


def draw(
    path: Path, page: int, placed: list[Placed], coverage: dict[str, object], out: Path
) -> None:
    """The page as printed: kept items solid in their copy's colour, numbered in reading order and
    labelled with their x0-x1 and y0; dropped items dashed grey; lost characters red, kept twice
    magenta, never read black."""
    pdf = pdfium.PdfDocument(str(path))
    try:
        image = pdf[page - 1].render(scale=SCALE).to_pil().convert("RGB")
    finally:
        pdf.close()
    image = Image.blend(image, Image.new("RGB", image.size, "white"), 0.35)
    pen = ImageDraw.Draw(image)

    def scaled(box: Box) -> tuple[float, float, float, float]:
        return (box[0] * SCALE, box[1] * SCALE, box[2] * SCALE, box[3] * SCALE)

    for p in placed:
        if p.kept:
            continue
        x0, y0, x1, y1 = scaled(p.box)
        for x in range(int(x0), int(x1), 8):
            pen.line([(x, y0), (min(x + 4, x1), y0)], fill=(150, 150, 150))
            pen.line([(x, y1), (min(x + 4, x1), y1)], fill=(150, 150, 150))
        for y in range(int(y0), int(y1), 8):
            pen.line([(x0, y), (x0, min(y + 4, y1))], fill=(150, 150, 150))
            pen.line([(x1, y), (x1, min(y + 4, y1))], fill=(150, 150, 150))
    for p in sorted((p for p in placed if p.kept), key=lambda p: p.order or 0):
        colour = COLOURS[p.copy]
        pen.rectangle(scaled(p.box), outline=colour, width=2)
        x0, y0, x1, _ = p.box
        tag = f"#{p.order} {p.label} x{x0:.0f}-{x1:.0f} y{y0:.0f}"
        pen.text((x0 * SCALE + 2, y0 * SCALE + 2), tag, fill=colour)
    points = coverage["_points"]
    assert isinstance(points, dict)
    for name, colour in (
        ("never read", (0, 0, 0)),
        ("lost", (220, 0, 0)),
        ("kept twice", (200, 0, 200)),
    ):
        for _, x, y in points[name]:
            pen.ellipse((x * SCALE - 3, y * SCALE - 3, x * SCALE + 3, y * SCALE + 3), fill=colour)
    image.save(out)


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    names = sys.argv[2:]
    folder = corpus.CORPUS_DIR / "verify" / "annual"
    pdfs = [folder / f"{n}.pdf" for n in names] or sorted(folder.glob("*.pdf"))
    report: list[dict[str, object]] = []
    for path in pdfs:
        twins = upright.printed_pages(path)
        if not twins:
            continue
        kept_at = corpus.parse_file(path, f"verify-annual-{path.stem}")
        if not kept_at.exists():
            raise SystemExit(f"{path.stem}: no cached parse under its current key; not parsing")
        raw = DoclingDocument.load_from_json(kept_at)
        kept = upright.levelled(DoclingDocument.load_from_json(kept_at), path)
        for twin, page in sorted(twins.items(), key=lambda t: t[1]):
            placed, coverage = audit_page(raw, kept, path, page, twin)
            draw(path, page, placed, coverage, out / f"{path.stem}-p{page}.png")
            row = {k: v for k, v in coverage.items() if not k.startswith("_")}
            row |= {"pdf": path.stem, "page": page, "twin": twin}
            row["items"] = [
                asdict(p) for p in sorted(placed, key=lambda p: (p.order is None, p.order or 0))
            ]
            report.append(row)
            print(
                f"{path.stem} p{page}: {row['chars']} chars, never read {row['never read']}, "
                f"lost {row['lost']}, kept twice {row['kept twice']}; "
                f"items kept {sum(p.kept for p in placed)}/{len(placed)}",
                flush=True,
            )
    (out / "twin_audit.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
