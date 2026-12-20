"""A read table drawn over its page: each column cut blue, solid where the page draws a line and
dashed where none is drawn, the page's own vertical lines green at their true extent, section rows
shaded, every line labelled with its x in points (cuts at the top, drawn lines at the foot). Free.

    uv run python scripts/table_image.py NAME:PAGE:K out.png [--set holdout]
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

import table_eval as te
from PIL import Image, ImageDraw, ImageFont
from samples import Inputs

from cltrplusf import preparse
from cltrplusf.tables.columns import segments
from cltrplusf.tables.header import gutter_floor, section_row
from cltrplusf.tables.lines import read_words
from cltrplusf.tables.model import Extent, Rule, Table

SCALE = 3  # pixels per point
INK_NEAR = 3.0  # points: a drawn line this close to a cut is the cut's ink
PAD = 12  # points of page kept around the table
BAND = 40  # pixels per label row above and below the page
DASH = 3.0  # points drawn, then as many left blank
CUT = (0, 90, 255)
DRAWN = (0, 150, 60)
SECTION = (255, 220, 0, 90)


def inked(x: float, drawn: Sequence[Rule]) -> list[Extent]:
    """The stretches, top to bottom, where the page draws a line along a cut at x."""
    return sorted((s.start, s.end) for s in drawn if abs(s.at - x) <= INK_NEAR)


def read_on(inputs: Inputs, pdf_path: Path) -> int:
    """The page of the reader's copy a table was read on: its printed page, or that page's twin
    when the twin's words are the ones it was read from (`preparse.printed_pages`)."""
    page = inputs.key[1]
    twins = [t for t, p in preparse.printed_pages(pdf_path).items() if p == page]
    for candidate in twins:
        if tuple(read_words(pdf_path, [candidate]).get(candidate, [])) == inputs.words:
            return candidate
    return page


def draw(table: Table, pdf_path: Path, out: str, page_no: int) -> None:
    """Render `table`'s area of page `page_no` of the reader's copy of `pdf_path` (sideways pages
    upright, twins appended, `preparse.opened`), with its cuts, drawn lines and section rows."""
    page = preparse.opened(pdf_path)[page_no - 1].render(scale=SCALE).to_pil()
    image = page.convert("RGB")
    pen = ImageDraw.Draw(image, "RGBA")
    pieces = [p for line in table.lines for p in line]
    left, right = min(p.box[0] for p in pieces), max(p.box[2] for p in pieces)
    top, bottom = min(p.box[1] for p in pieces), max(p.box[3] for p in pieces)
    floor = gutter_floor(table.lines)
    for line in table.lines[table.header_lines :]:
        if len(line) and section_row(line, None, floor=floor):
            box = [min(p.box[0] for p in line), min(p.box[1] for p in line)]
            box += [max(p.box[2] for p in line), max(p.box[3] for p in line)]
            pen.rectangle([v * SCALE for v in box], fill=SECTION)
    drawn = segments(table.rules, table.lines)
    cuts = [a for a, _ in table.columns[1:]]
    for x in cuts:
        y = top
        while y < bottom:
            pen.line([x * SCALE, y * SCALE, x * SCALE, min(y + DASH, bottom) * SCALE], CUT, 2)
            y += 2 * DASH
        for y0, y1 in inked(x, drawn):
            pen.line([x * SCALE, y0 * SCALE, x * SCALE, y1 * SCALE], CUT, 4)
    for s in drawn:
        pen.line([s.at * SCALE, s.start * SCALE, s.at * SCALE, s.end * SCALE], DRAWN, 2)
    crop = image.crop(
        ((left - PAD) * SCALE, (top - PAD) * SCALE, (right + PAD) * SCALE, (bottom + PAD) * SCALE)
    )
    canvas = Image.new("RGB", (crop.width + 60, crop.height + 4 * BAND), "white")
    canvas.paste(crop, (0, 2 * BAND))
    labels = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=26)
    foot = crop.height + 2 * BAND
    for row, (xs, at, colour) in enumerate(
        [(cuts, 0, CUT), (sorted({round(s.at, 1) for s in drawn}), foot, DRAWN)]
    ):
        for k, x in enumerate(xs):
            px = (x - left + PAD) * SCALE
            y = at + (k % 2) * BAND + 4
            labels.text((px, y), f"{x:.1f}", fill=colour, font=font, anchor="ma")
            if row == 0:
                labels.line([px, y + BAND - 8, px, y + BAND], fill=colour, width=2)
    canvas.save(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="Draw a read table's columns over its page.")
    parser.add_argument("table", help="NAME:PAGE:K, as ITC-FY26:259:1")
    parser.add_argument("out", help="the PNG to write")
    parser.add_argument("--set", choices=te.SETS, default="verify", help="the filed PDFs")
    args = parser.parse_args()
    te.use(args.set)
    name, page, k = args.table.split(":")
    name_in_set = next(
        n
        for n in sorted(p.relative_to(te.VERIFY).as_posix() for p in te.VERIFY.rglob(f"{name}.pdf"))
    )
    found = te.doc_inputs(name_in_set) or []
    inputs = next(i for i in found if i.key[1:] == (int(page), int(k)))
    table = te.read(inputs)
    if table is None:
        raise SystemExit(f"{args.table}: no table read")
    draw(table, te.VERIFY / name_in_set, args.out, read_on(inputs, te.VERIFY / name_in_set))
    print(args.out)


if __name__ == "__main__":
    main()
