"""Check which double pages the pre-parse cuts before a PDF is parsed: the pages it keeps whole, and
the cut ones showing a sign that something belongs to both halves, drawn on sheets with the cut in
red. Reads the PDFs only; never parses.

    CLTRPLUSF_HOME=<aigent checkout> uv run python scripts/spread_audit.py OUT_DIR [DOC_ID ...]
"""

from __future__ import annotations

import re
import sys
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageDraw

from cltrplusf import preparse, refresh
from cltrplusf.config import SPREAD_BACKGROUND, SPREAD_LEVEL
from cltrplusf.geometry import crop_box, page_words

WORKERS = 6
LEVEL_SHARE = 0.5  # a right half with this share of its row lines level with the left's is shown
BARE_ROWS = 4  # rows of the right half starting with a figure beside a left row starting with words
IMAGE_REACH = 40.0  # points an image runs past the middle on both sides
TILE = (520, 385)  # pixels
ACROSS, DOWN = 4, 4  # tiles on a sheet
_FIGURE = re.compile(r"^[(\-–₹]*[\d,]+(\.\d+)?%?\)?$|^[-–]$|^(NA|Nil)$")


def _starts(words: Sequence[tuple[str, tuple[float, float, float, float], bool]]) -> dict[int, str]:
    """The first word of each printed line, by its middle's height to the point."""
    first: dict[int, tuple[float, str]] = {}
    for text, (x, low, _, high), _ in words:
        y = round((low + high) / 2)
        if y not in first or x < first[y][0]:
            first[y] = (x, text)
    return {y: text for y, (_, text) in first.items()}


def signs(page: pdfium.PdfPage) -> list[str]:
    """The signs that something on a double page belongs to both halves; none for a clean cut."""
    left, _, right, _ = crop_box(page)
    width, middle = right - left, (left + right) / 2
    out: list[str] = []
    for image in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=15):
        x1, _, x2, _ = image.get_bounds()
        across = x1 < middle - IMAGE_REACH and x2 > middle + IMAGE_REACH
        if across and x2 - x1 < SPREAD_BACKGROUND * width:
            out.append("image across")
            break
    drawn = preparse.drawn_shapes(page)
    first = preparse.row_lines(drawn, 0, width / 2)
    second = preparse.row_lines(drawn, width / 2, width)
    level = sum(any(abs(y - z) <= SPREAD_LEVEL for z in first) for y in second)
    if level >= 3 and level >= LEVEL_SHARE * max(len(first), len(second)):
        out.append(f"{level} lines level")
    words = page_words(page)
    named = _starts([w for w in words if w[1][0] < width / 2])
    figures = _starts([w for w in words if w[1][0] >= width / 2])
    bare = sum(
        bool(_FIGURE.match(text)) and any(not _FIGURE.match(named.get(y + d, "0")) for d in (0, 1))
        for y, text in figures.items()
    )
    if bare >= BARE_ROWS and bare >= len(figures) / 2:
        out.append(f"{bare} rows without a label")
    return out


def audit(item: tuple[Path, str]) -> tuple[str, list[int], int, list[tuple[int, str]]]:
    """A PDF's double pages kept whole, how many are cut, and the cut ones with signs (1-based)."""
    path, doc_id = item
    cut = preparse.spreads_of(path)
    pdf = pdfium.PdfDocument(str(path))
    try:
        double = preparse.double_pages(pdf)
        whole = [n + 1 for n in double if n not in set(cut)]
        shown = [(n + 1, ", ".join(found)) for n in cut if (found := signs(pdf[n]))]
        return doc_id, whole, len(cut), shown
    finally:
        pdf.close()


def sheet(job: tuple[Path, list[tuple[Path, str, int, str]]]) -> None:
    """One sheet of double pages, each labelled with its signs, the cut drawn red."""
    out, tiles = job
    canvas = Image.new("RGB", (TILE[0] * ACROSS, TILE[1] * DOWN), "gray")
    for k, (path, doc_id, number, why) in enumerate(tiles):
        pdf = pdfium.PdfDocument(str(path))
        image = pdf[number - 1].render(scale=1).to_pil().convert("RGB")
        pdf.close()
        image.thumbnail((TILE[0] - 4, TILE[1] - 4))
        pen = ImageDraw.Draw(image)
        pen.line((image.width // 2, 0, image.width // 2, image.height), fill=(255, 0, 0))
        pen.rectangle((0, 0, 330, 12), fill="yellow")
        pen.text((2, 0), f"{doc_id} p{number}: {why}", fill="black")
        canvas.paste(image, (TILE[0] * (k % ACROSS), TILE[1] * (k // ACROSS)))
    canvas.save(out)


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    out, wanted = Path(sys.argv[1]), set(sys.argv[2:])
    out.mkdir(parents=True, exist_ok=True)
    todo = [(p, d) for p, d in refresh.pdfs() if not wanted or d in wanted]
    if unknown := wanted - {d for _, d in todo}:
        raise SystemExit(f"no such PDF: {', '.join(sorted(unknown))}")
    paths = {d: p for p, d in todo}
    tiles: list[tuple[Path, str, int, str]] = []
    with ProcessPoolExecutor(WORKERS) as pool:
        for doc_id, whole, cut, shown in pool.map(audit, todo):
            if whole or cut:
                print(f"{doc_id}: {cut} cut, whole {whole}, to look at {[n for n, _ in shown]}")
            tiles += [(paths[doc_id], doc_id, n, why) for n, why in shown]
        size = ACROSS * DOWN
        jobs = [
            (out / f"spreads-{k // size + 1:02}.png", tiles[k : k + size])
            for k in range(0, len(tiles), size)
        ]
        list(pool.map(sheet, jobs))
    print(f"{len(tiles)} cut pages to look at, on {len(jobs)} sheets in {out}")


if __name__ == "__main__":
    main()
