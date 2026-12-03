"""
Preview: what the reader sees after the printed sheets are folded.

The preview is built from the output PDF itself (the sheets that go to the
printer), not from the intended page order. Each printed side is cut into its
left and right half, the halves are put in the order a folded booklet is read
(using a physical model of duplex printing and folding), and every page is
labelled with the source page it came from. If the imposition were wrong, the
preview would show it.
"""
from __future__ import annotations

from typing import Optional, Sequence

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, StreamObject

from .core import FONT, BookletInfo, Result, _pdf_text, _text_width, page_as_xobject


# --------------------------------------------------------------------------- #
# Physical model
# --------------------------------------------------------------------------- #
def fold_reading_order(sides: int) -> list[tuple[int, str]]:
    """
    Reading order of one folded stack of sheets.

    `sides` printed sides, in print order: front of sheet 0, back of sheet 0,
    front of sheet 1, ... Sheet 0 is the outermost. Each side is landscape with
    a left (L) and right (R) half, printed double-sided with "flip on short
    edge", so the back's left half lies behind the front's right half.

    Returns, for booklet pages 1, 2, 3 ..., the (side index, half) it is on:
    the cover is the front's right half of the outer sheet; opening the booklet
    goes inward through the right halves of fronts and left halves of backs,
    and after the centre spread comes back out through the right halves of
    backs and left halves of fronts.
    """
    if sides % 2:
        raise ValueError("a stack of sheets has an even number of sides")
    sheets = sides // 2
    order = []
    for k in range(sheets):                 # first half of the booklet, going inward
        order += [(2 * k, "R"), (2 * k + 1, "L")]
    for k in reversed(range(sheets)):       # second half, coming back out
        order += [(2 * k + 1, "R"), (2 * k, "L")]
    return order


def booklet_reading_order(info: BookletInfo) -> list[tuple[int, str, str]]:
    """(page index in output file, half, label) for every page of the booklet, in reading order.
    Signatures are read one after the other."""
    out = []
    side = info.first_side
    local = 0
    for size in info.group_sizes:
        nsides = size // 2
        for s, half in fold_reading_order(nsides):
            left, right = info.side_labels[local + s] if info.side_labels else ("", "")
            out.append((side + s, half, left if half == "L" else right))
        side += nsides
        local += nsides
    return out


def spreads(pages: Sequence) -> list[tuple[Optional[object], Optional[object]]]:
    """Group booklet pages into what you see when the booklet lies open:
    the cover alone (on the right), then pairs (2,3), (4,5)..., the back cover alone (on the left)."""
    pages = list(pages)
    if not pages:
        return []
    out = [(None, pages[0])]
    rest = pages[1:]
    for i in range(0, len(rest), 2):
        pair = rest[i:i + 2]
        out.append((pair[0], pair[1] if len(pair) > 1 else None))
    return out


# --------------------------------------------------------------------------- #
# Preview PDF
# --------------------------------------------------------------------------- #
def _text(x: float, y: float, text: str, size: float, rgb=(0, 0, 0), center=False) -> str:
    if center:
        x -= _text_width(text, size) / 2
    r, g, b = rgb
    return (f"q {r:.2f} {g:.2f} {b:.2f} rg BT /BkF {size:.1f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm "
            f"{_pdf_text(text)} Tj ET Q")


def make_preview(result: Result, path: str) -> str:
    """
    Write a PDF with one page per open spread of every booklet in `result`,
    as the reader will see it after printing and folding. Returns `path`.
    """
    writer = PdfWriter()
    readers: dict[str, PdfReader] = {}
    xcache: dict[tuple[str, int], object] = {}
    font_ref = writer._add_object(FONT.clone(writer))
    red, gray = (0.8, 0.1, 0.1), (0.45, 0.45, 0.45)
    total = len(result.booklets)

    for info in result.booklets:
        reader = readers.setdefault(info.file, PdfReader(info.file))
        first = reader.pages[info.first_side]
        sw, sh = float(first.mediabox.width), float(first.mediabox.height)
        half_w = sw / 2
        pages = booklet_reading_order(info)
        numbered = [(n, *p) for n, p in enumerate(pages, 1)]
        views = spreads(numbered)
        for v, (left, right) in enumerate(views, 1):
            sheet = writer.add_blank_page(width=sw, height=sh)
            xobjs = DictionaryObject()
            ops = [
                # light frame for each page of the spread, fold line in the middle
                "q 0.85 G 0.5 w",
                *(f"{x:.2f} 0 {half_w:.2f} {sh:.2f} re S" for x, pg in ((0, left), (half_w, right)) if pg),
                f"[4 3] 0 d {half_w:.2f} 0 m {half_w:.2f} {sh:.2f} l S Q",
            ]
            for target_x, pg in ((0.0, left), (half_w, right)):
                if pg is None:
                    continue
                num, side, half, label = pg
                key = (info.file, side)
                if key not in xcache:
                    xcache[key] = page_as_xobject(writer, reader.pages[side])
                name = f"/S{len(xobjs)}"
                xobjs[NameObject(name)] = xcache[key]
                src_x = 0.0 if half == "L" else half_w
                ops.append(f"q {target_x:.2f} 0 {half_w:.2f} {sh:.2f} re W n "
                           f"1 0 0 1 {target_x - src_x:.2f} 0 cm {name} Do Q")
                ops.append(_text(target_x + half_w / 2, 6, f"page {num}  |  {label}", 8, red,
                                 center=True))
            title = f"Book {info.number} of {total}  |  {info.source}  |  view {v} of {len(views)}"
            if v == 1:
                title += "  |  closed: front cover"
            elif v == len(views) and views[-1][1] is None:
                title += "  |  closed: back cover"
            ops.append(_text(sw / 2, sh - 10, title, 7, gray, center=True))
            sheet[NameObject("/Resources")] = DictionaryObject({
                NameObject("/XObject"): xobjs,
                NameObject("/Font"): DictionaryObject({NameObject("/BkF"): font_ref}),
            })
            stream = StreamObject()
            stream.set_data("\n".join(ops).encode())
            sheet[NameObject("/Contents")] = writer._add_object(stream)

    with open(path, "wb") as f:
        writer.write(f)
    return path


def reading_labels(result: Result) -> list[list[str]]:
    """Labels of every booklet page in reading order, per booklet (for tests and quick checks)."""
    return [[label for _, _, label in booklet_reading_order(b)] for b in result.booklets]
