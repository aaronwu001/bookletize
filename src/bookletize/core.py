"""
Core imposition logic shared by the command line tool and the GUI.

A booklet is a list of pages that is padded to a multiple of 4 and laid out
two pages per side on landscape sheets, so that the printed stack can be
folded in half and stapled along the fold.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.errors import PyPdfError
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    FloatObject,
    IndirectObject,
    NameObject,
    StreamObject,
)

PAPER = {  # portrait (width, height) in points
    "a4": (595.276, 841.890),
    "letter": (612.0, 792.0),
    "a3": (841.890, 1190.551),
}

MM = 72 / 25.4  # points per millimetre

# How to handle pages that are wider than tall
LANDSCAPE_MODES = {
    "rotate": "turn 90 degrees to fill the slot",
    "split": "cut into a left and a right page (2-up scans)",
    "split-rl": "cut into two pages, right page first (right-to-left books)",
    "keep": "leave upright and shrink to fit",
}

# progress(booklet_number, sides_done, sides_total)
ProgressFn = Callable[[int, int, int], None]


class BookletError(ValueError):
    """Raised for invalid user input (bad ranges, bad options)."""


# --------------------------------------------------------------------------- #
# Page ordering
# --------------------------------------------------------------------------- #
_TOKEN = re.compile(r"^(\d*)([LR]?)(?:-(\d*)([LR]?))?$", re.IGNORECASE)


def parse_spec(spec: str, total: int) -> list[tuple[int, Optional[str], Optional[str]]]:
    """
    Parse a page range spec into (page_index, from_half, to_half) entries.

    '1-3,7,10-'  -> pages 1..3, 7, 10..end (whole pages)
    '29R-41L'    -> from the right half of page 29 to the left half of page 41
    '17L'        -> only the left half of page 17
    Halves (L / R) only make sense together with a split landscape mode.
    """
    if not spec or not spec.strip():
        return [(i, None, None) for i in range(total)]
    out = []
    for part in spec.split(","):
        raw = part
        part = re.sub(r"\s+", "", part)
        if not part:
            continue
        m = _TOKEN.match(part)
        if not m or (not m.group(1) and not m.group(3) and "-" not in part):
            raise BookletError(f"Invalid range '{raw.strip()}'")
        a_s, a_h, b_s, b_h = m.groups()
        single = "-" not in part
        a = int(a_s) if a_s else 1
        b = a if single else (int(b_s) if b_s else total)
        if single:
            b_h = a_h
        a_h = a_h.upper() or None
        b_h = (b_h or "").upper() or None
        if not (1 <= a <= b <= total):
            raise BookletError(f"Invalid range '{raw.strip()}' (PDF has {total} pages)")
        for p in range(a, b + 1):
            out.append((p - 1, a_h if p == a else None, b_h if p == b else None))
    if not out:
        raise BookletError(f"Empty range '{spec}'")
    return out


def parse_ranges(spec: str, total: int) -> list[int]:
    """'1-3,7,10-' -> [0,1,2,6,9,10,...] (0-based). Empty spec = all pages."""
    return [i for i, _, _ in parse_spec(spec, total)]


def booklet_order(n: int) -> list[tuple[int, int]]:
    """
    For n pages (n divisible by 4) return the list of sheet sides.
    Each side is (left_index, right_index), 0-based within the booklet.
    Sheet k front: (n-1-2k, 2k)   back: (2k+1, n-2-2k)
    """
    if n % 4:
        raise ValueError("n must be a multiple of 4")
    sides = []
    for k in range(n // 4):
        sides.append((n - 1 - 2 * k, 2 * k))
        sides.append((2 * k + 1, n - 2 - 2 * k))
    return sides


def split_signatures(pages: list, signature: int) -> list[list]:
    """Split one booklet's page list into signatures, each padded to a multiple of 4."""
    chunk = signature or len(pages)
    chunk = max(4, -(-chunk // 4) * 4)
    groups = [pages[i:i + chunk] for i in range(0, len(pages), chunk)] or [[]]
    groups[-1] = groups[-1] + [None] * ((-len(groups[-1])) % 4)
    return groups


# --------------------------------------------------------------------------- #
# PDF placement
# --------------------------------------------------------------------------- #
Trim = tuple  # (left, right, top, bottom) in points


@dataclass(frozen=True, eq=False)
class Piece:
    """A page of the source PDF, or its left / right half."""
    page: object          # pypdf PageObject
    part: Optional[str] = None  # None, "L" or "R"


def displayed_size(page) -> tuple[float, float]:
    """Width and height of a page as a viewer shows it (after /Rotate)."""
    w, h = float(page.cropbox.width), float(page.cropbox.height)
    return (h, w) if (page.rotation or 0) % 180 else (w, h)


def build_pieces(reader, spec: str, landscape: str) -> list[Piece]:
    """Pages selected by spec, split into halves where the landscape mode says so.
    L / R suffixes in the spec pick where a range starts or ends inside a page."""
    splitting = landscape in ("split", "split-rl")
    order = ["L", "R"] if landscape != "split-rl" else ["R", "L"]
    pieces = []
    for idx, first, last in parse_spec(spec, len(reader.pages)):
        page = reader.pages[idx]
        w, h = displayed_size(page)
        if splitting and w > h:
            i0 = order.index(first) if first else 0
            i1 = order.index(last) if last else 1
            if i0 > i1:
                raise BookletError(f"Page {idx + 1}: {first} comes after {last} in reading order")
            pieces += [Piece(page, half) for half in order[i0:i1 + 1]]
        else:
            if first or last:
                raise BookletError(
                    f"Page {idx + 1}{first or last}: left/right halves only work with "
                    f"--landscape split (or split-rl) on landscape pages")
            pieces.append(Piece(page))
    return pieces


def expand_pages(pages, landscape: str) -> list[Piece]:
    """Turn source pages into pieces, splitting landscape pages when asked."""
    out = []
    for p in pages:
        w, h = displayed_size(p)
        if landscape in ("split", "split-rl") and w > h:
            first, second = ("L", "R") if landscape == "split" else ("R", "L")
            out += [Piece(p, first), Piece(p, second)]
        else:
            out.append(Piece(p))
    return out


def page_placement(src, x0: float, slot_w: float, slot_h: float, margin: float,
                   trim: Trim = (0, 0, 0, 0), auto_rotate: bool = True,
                   part: Optional[str] = None):
    """
    Work out how to draw src into the slot [x0, x0 + slot_w] x [0, slot_h].

    The page's own /Rotate is applied first. `trim` (left, right, top, bottom,
    in points) is cut from the outer edges of the displayed page. If `part` is
    "L" or "R", only that half of the page (split at its middle) is used. If auto_rotate is on
    and turning the page 90 degrees lets it be drawn noticeably larger (a
    landscape page in a portrait slot, or the other way round), it is rotated
    counter-clockwise, as books do with wide tables.

    Returns (transformation, clip_rect, rotated) where clip_rect is
    (x, y, w, h) in sheet coordinates.
    """
    box = src.cropbox
    w, h = float(box.width), float(box.height)
    rot = (src.rotation or 0) % 360

    # Move the crop box to the origin, then apply the page's display rotation
    # (/Rotate is clockwise; Transformation.rotate is counter-clockwise).
    t = Transformation().translate(-float(box.left), -float(box.bottom))
    if rot == 90:
        t = t.rotate(-90).translate(0, w)
        w, h = h, w
    elif rot == 180:
        t = t.rotate(180).translate(w, h)
    elif rot == 270:
        t = t.rotate(90).translate(h, 0)
        w, h = h, w

    # Trim the outer edges of the displayed page, then keep one half if
    # splitting. The split is always at the middle of the untrimmed page and
    # the inner edges of the halves are never trimmed.
    tl, tr, tt, tb = trim
    mid = w / 2
    if part == "L":
        x_from, x_to = tl, mid
    elif part == "R":
        x_from, x_to = mid, w - tr
    else:
        x_from, x_to = tl, w - tr
    if x_to - x_from <= 0 or tt + tb >= h:
        raise BookletError("Trim is larger than the page")
    t = t.translate(-x_from, -tb)
    w, h = x_to - x_from, h - tt - tb

    avail_w, avail_h = slot_w - 2 * margin, slot_h - 2 * margin
    scale = min(avail_w / w, avail_h / h)
    rotated = False
    if auto_rotate:
        scale_rot = min(avail_w / h, avail_h / w)
        if scale_rot > scale * 1.05:
            t = t.rotate(90).translate(h, 0)  # counter-clockwise
            w, h = h, w
            scale = scale_rot
            rotated = True

    tx = x0 + margin + (avail_w - w * scale) / 2
    ty = margin + (avail_h - h * scale) / 2
    return t.scale(scale).translate(tx, ty), (tx, ty, w * scale, h * scale), rotated


ANNOT_HIDDEN, ANNOT_PRINT = 2, 4


def _appearance(annot):
    """The normal appearance stream (unresolved reference) a printer would draw, or None."""
    flags = int(annot.get("/F", 0))
    if flags & ANNOT_HIDDEN or not flags & ANNOT_PRINT:
        return None
    ap = annot.get("/AP")
    if ap is None:
        return None
    ref = ap.get_object().get("/N")
    if ref is None:
        return None
    if not isinstance(ref.get_object(), StreamObject):  # one appearance per state (check boxes)
        states, state = ref.get_object(), annot.get("/AS")
        if state is None or state not in states:
            return None
        ref = states.raw_get(state)
    return ref


def _annotation_ops(writer: PdfWriter, src, xobjects: DictionaryObject) -> list:
    """
    Drawing commands that paint the page's printable annotations (highlights, comments,
    filled form fields) from their appearance streams, as a PDF viewer does when printing.
    The appearance streams are added to xobjects.
    """
    annots = src.get("/Annots")
    if annots is None:
        return []
    ops = []
    for i, aref in enumerate(annots.get_object()):
        annot = aref.get_object()
        ref = _appearance(annot) if isinstance(annot, DictionaryObject) else None
        if ref is None or "/Rect" not in annot:
            continue
        form = ref.get_object()
        x0, y0, x1, y1 = (float(v) for v in annot["/Rect"])
        rx0, rx1, ry0, ry1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        # PDF 32000 12.5.5: map the appearance BBox (after its /Matrix) onto /Rect
        a, b, c, d, e, f = (float(v) for v in form.get("/Matrix", [1, 0, 0, 1, 0, 0]))
        bx0, by0, bx1, by1 = (float(v) for v in form.get("/BBox", [0, 0, 0, 0]))
        corners = [(x * a + y * c + e, x * b + y * d + f) for x in (bx0, bx1) for y in (by0, by1)]
        tx0, tx1 = min(p[0] for p in corners), max(p[0] for p in corners)
        ty0, ty1 = min(p[1] for p in corners), max(p[1] for p in corners)
        if tx1 - tx0 <= 0 or ty1 - ty0 <= 0:
            continue
        sx, sy = (rx1 - rx0) / (tx1 - tx0), (ry1 - ry0) / (ty1 - ty0)
        copy = ref.clone(writer) if isinstance(ref, IndirectObject) else writer._add_object(form.clone(writer))
        name = f"/BkAnnot{i}"
        xobjects[NameObject(name)] = copy
        ops.append(f"q {sx:.6f} 0 0 {sy:.6f} {rx0 - tx0 * sx:.4f} {ry0 - ty0 * sy:.4f} cm {name} Do Q")
    return ops


def page_as_xobject(writer: PdfWriter, src):
    """
    Wrap a source page as a Form XObject in the writer.
    The page's drawing commands are copied as raw bytes (never parsed),
    which is much faster than merge_transformed_page for heavy pages.
    Printable annotations are drawn on top, as a viewer would print them.
    """
    contents = src.get("/Contents")
    data = b""
    if contents is not None:
        contents = contents.get_object()
        parts = contents if isinstance(contents, ArrayObject) else [contents]
        data = b"\n".join(p.get_object().get_data() for p in parts)

    res = src.get("/Resources")
    res = res.get_object().clone(writer) if res is not None else DictionaryObject()
    annot_xobjects = DictionaryObject()
    annot_ops = _annotation_ops(writer, src, annot_xobjects)
    if annot_ops:
        # q/Q keeps the page's graphics state from leaking into the annotations
        data = b"q\n" + data + b"\nQ\n" + "\n".join(annot_ops).encode()
        res = DictionaryObject(res)  # cloned resources may be shared with other pages
        xobjects = res.get("/XObject")
        xobjects = xobjects.get_object() if xobjects is not None else DictionaryObject()
        xobjects = DictionaryObject({**xobjects, **annot_xobjects})
        res[NameObject("/XObject")] = xobjects

    box = src.cropbox
    xobj = DecodedStreamObject()
    xobj.set_data(data)
    xobj.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/BBox"): ArrayObject(
            [FloatObject(float(v)) for v in (box.left, box.bottom, box.right, box.top)]
        ),
        NameObject("/Resources"): res,
    })
    return writer._add_object(xobj.flate_encode())


def piece_label(piece: Optional["Piece"], is_cover: bool = False) -> str:
    """Short human label of what goes in a slot: 'p.34L', 'p.7', 'cover' or 'blank'."""
    if piece is None:
        return "cover" if is_cover else "blank"
    num = piece.page.page_number
    num = "?" if num is None or num < 0 else num + 1
    return f"p.{num}{piece.part or ''}"


def align_spreads(pages: list) -> tuple[list, int]:
    """
    Insert blank pages so that the halves of a split page sit where they were
    in the original: every left half on a left-hand page and every right half
    on a right-hand page, so a whole page shows as one open spread.
    Page 1 is the cover (right-hand); pages 2, 4, 6... are left-hand pages,
    so a left half needs an odd index in the list and a right half an even one.
    Returns the new list and the number of blanks inserted.
    """
    out, added = [], 0
    for piece in pages:
        part = getattr(piece, "part", None)
        if (part == "L" and len(out) % 2 == 0) or (part == "R" and len(out) % 2 == 1):
            out.append(None)
            added += 1
        out.append(piece)
    return out, added


# --------------------------------------------------------------------------- #
# Text on blank pages
# --------------------------------------------------------------------------- #
# Many printers skip pages with nothing on them ("skip blank pages"). In a
# booklet that shifts every following side by one and scrambles the whole
# stack, so no side of a sheet may ever be completely empty.
BLANK_NOTE = "This page is intentionally left blank"


def _pdf_text(text: str) -> str:
    """Encode text as a PDF string literal for a WinAnsi Helvetica font."""
    raw = text.encode("cp1252", errors="replace").decode("latin-1")
    return "(" + raw.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


def _text_width(text: str, size: float) -> float:
    """Rough Helvetica width, good enough for centering a short line."""
    narrow, wide = set("iljtf.,:;'|!I() "), set("mwMW@%")
    units = sum(0.28 if ch in narrow else 0.85 if ch in wide else 0.56 for ch in text)
    return units * size


def _centered_text(lines, cx: float, cy: float, gray: float = 0.0) -> str:
    """Drawing commands for lines [(text, size), ...] centered on (cx, cy)."""
    total = sum(size * 1.4 for _, size in lines)
    y = cy + total / 2
    ops = [f"q {gray:.2f} g BT"]
    for text, size in lines:
        y -= size * 1.4
        x = cx - _text_width(text, size) / 2
        ops.append(f"/BkF {size:.1f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm {_pdf_text(text)} Tj")
    ops.append("ET Q")
    return " ".join(ops)


FONT = DictionaryObject({
    NameObject("/Type"): NameObject("/Font"),
    NameObject("/Subtype"): NameObject("/Type1"),
    NameObject("/BaseFont"): NameObject("/Helvetica"),
    NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
})


def impose(writer: PdfWriter, groups, sheet_w: float, sheet_h: float, margin: float,
           on_side: Optional[Callable[[int, int], None]] = None,
           trim: Trim = (0, 0, 0, 0), auto_rotate: bool = True,
           cache: Optional[dict] = None, cover: Optional[list] = None,
           labels: Optional[list] = None) -> int:
    """Append the imposed sheet sides for a list of signatures to writer.
    Returns the number of pages that were rotated to fit.

    cover: lines [(text, size), ...] printed on the first page of the booklet
           when that page is blank (a cover added with blank_start).
    labels: if given, (left, right) labels such as ("p.34L", "blank") are
           appended for every printed side, in output order (used by preview).
    A side of a sheet that would otherwise be completely empty gets a short
    note, so printers that skip blank pages do not shift the rest of the stack."""
    slot_w = sheet_w / 2
    total = sum(len(g) for g in groups) // 2
    done = 0
    rotated_count = 0
    cache = {} if cache is None else cache  # page -> XObject, so split halves share one copy
    font_ref = None
    for g, group in enumerate(groups):
        for left, right in booklet_order(len(group)):
            sheet = writer.add_blank_page(width=sheet_w, height=sheet_h)
            xobjects = DictionaryObject()
            ops = []
            text_ops = []
            if labels is not None:
                labels.append(tuple(piece_label(group[i], cover and g == 0 and i == 0)
                                    for i in (left, right)))
            for idx, x0 in ((left, 0), (right, slot_w)):
                if group[idx] is None:
                    if cover and g == 0 and idx == 0:
                        text_ops.append(_centered_text(cover, x0 + slot_w / 2, sheet_h / 2))
                    continue
                piece = group[idx]
                key = id(piece.page)
                if key not in cache:
                    cache[key] = (piece.page, page_as_xobject(writer, piece.page))
                name = f"/P{len(xobjects)}"
                xobjects[NameObject(name)] = cache[key][1]
                t, (cx, cy, cw, ch), rotated = page_placement(
                    piece.page, x0, slot_w, sheet_h, margin, trim, auto_rotate, piece.part)
                rotated_count += rotated
                a, b, c, d, e, f = t.ctm
                ops.append(f"q {cx:.4f} {cy:.4f} {cw:.4f} {ch:.4f} re W n "
                           f"{a:.6f} {b:.6f} {c:.6f} {d:.6f} {e:.4f} {f:.4f} cm {name} Do Q")
            if not ops and not text_ops:
                # nothing on this side at all: print a note in the lower slot area
                side_note = [(BLANK_NOTE, 8)]
                text_ops.append(_centered_text(side_note, sheet_w / 2, sheet_h / 2, gray=0.35))
            resources = DictionaryObject({NameObject("/XObject"): xobjects})
            if text_ops:
                if font_ref is None:
                    font_ref = writer._add_object(FONT.clone(writer))
                resources[NameObject("/Font")] = DictionaryObject({NameObject("/BkF"): font_ref})
                ops += text_ops
            sheet[NameObject("/Resources")] = resources
            stream = StreamObject()
            stream.set_data("\n".join(ops).encode())
            sheet[NameObject("/Contents")] = writer._add_object(stream)
            done += 1
            if on_side:
                on_side(done, total)
    return rotated_count


# --------------------------------------------------------------------------- #
# High level API
# --------------------------------------------------------------------------- #
def open_pdf(path: str) -> PdfReader:
    """Open a PDF, turning unreadable, locked or empty files into a BookletError."""
    name = os.path.basename(path)
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise BookletError(f"{name} is protected by a password; remove it first")
        count = len(reader.pages)
    except PyPdfError as e:
        raise BookletError(f"Cannot read {name}: {e}") from None
    if not count:
        raise BookletError(f"{name} has no pages")
    return reader


@dataclass
class BookletInfo:
    number: int
    source: str        # human readable description of the source pages
    pages: int         # content pages
    blank: int         # blank pages added (incl. --blank-start)
    sheets: int        # sheets of paper
    stacks: int        # signatures
    location: str      # output file name, or "sheet a-b" when merged
    rotated: int = 0   # pages turned 90 degrees to fit
    # where the booklet is in the output, for preview / checking
    file: str = ""                                   # output PDF path
    first_side: int = 0                              # index of its first page in that file
    group_sizes: list = field(default_factory=list)  # booklet pages per signature
    side_labels: list = field(default_factory=list)  # (left, right) label per printed side


@dataclass
class Result:
    booklets: list[BookletInfo] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    signature: int = 0

    @property
    def total_sheets(self) -> int:
        return sum(b.sheets for b in self.booklets)


def make_booklets(
    inputs: Sequence[str],
    booklets: Sequence[str] = (),
    page_range: str = "",
    merge: bool = False,
    signature: int = 0,
    blank_start: int = 0,
    cover_label: bool = True,
    keep_spreads: bool = True,
    paper: str = "a4",
    margin: float = 0.0,
    output: Optional[str] = None,
    progress: Optional[ProgressFn] = None,
    trim: Trim = (0, 0, 0, 0),
    landscape: str = "rotate",
) -> Result:
    """
    Create booklet PDF(s).

    inputs      one or more PDF paths. Several paths = one booklet per file.
    booklets    page range specs for a single input, one booklet each
                (e.g. ["262-269,273-287", "315-329"]). Empty = one booklet.
    page_range  page range for the single booklet (when booklets is empty),
                or applied to every file when several inputs are given.
    merge       put all booklets in one output PDF.
    signature   pages per signature (multiple of 4), 0 = off.
    blank_start blank pages inserted at the front of every booklet.
    cover_label print the file name, booklet number and page range on the
                blank cover (only when blank_start > 0).
    keep_spreads with landscape="split": add a blank page where needed so the
                left half of every split page is on a left-hand page and its
                right half faces it, as in the original page.
    paper       key of PAPER.
    margin      margin around each page, in points.
    output      output path (default: <first input>_booklet.pdf). When several
                files are written, _book1, _book2... are appended to it.
    progress    callback(booklet_number, sides_done, sides_total).
    trim        (left, right, top, bottom) in points, cut from the outer edges
                of every page (the middle is never trimmed when splitting).
    landscape   what to do with pages wider than tall, see LANDSCAPE_MODES:
                "rotate" (default), "split", "split-rl" or "keep".
    """
    inputs = list(inputs)
    booklets = [b for b in booklets if b and b.strip()]
    if not inputs:
        raise BookletError("No input PDF given")
    if signature < 0 or signature % 4:
        raise BookletError("Signature size must be a multiple of 4")
    if blank_start < 0:
        raise BookletError("Blank pages must be 0 or more")
    if booklets and page_range:
        raise BookletError("Use either a single page range or several booklets, not both")
    if booklets and len(inputs) > 1:
        raise BookletError("Several booklets from page ranges need a single input PDF")
    trim = tuple(float(v) for v in trim)
    if len(trim) != 4 or min(trim) < 0:
        raise BookletError("Trim must be 4 values (left, right, top, bottom), each 0 or more")
    if landscape not in LANDSCAPE_MODES:
        raise BookletError(f"Unknown landscape mode '{landscape}' "
                           f"(choose from {', '.join(LANDSCAPE_MODES)})")
    auto_rotate = landscape == "rotate"
    if paper not in PAPER:
        raise BookletError(f"Unknown paper size '{paper}'")
    pw, ph = PAPER[paper]
    sheet_w, sheet_h = ph, pw  # landscape sheet
    if margin < 0:
        raise BookletError("Margin must be 0 or more")
    if 2 * margin >= min(sheet_w / 2, sheet_h):
        raise BookletError(f"Margin is too large for {paper.upper()} paper")

    # Build the list of booklets: (file_tag, source_label, [PageObject, ...])
    plan = []
    if len(inputs) > 1:
        tags = set()
        for path in inputs:
            r = open_pdf(path)
            stem = tag = os.path.splitext(os.path.basename(path))[0]
            k = 1
            while tag.lower() in tags:  # same file name in different folders
                k += 1
                tag = f"{stem}_{k}"
            tags.add(tag.lower())
            label = os.path.basename(path) + (f" p.{page_range}" if page_range else "")
            plan.append((tag, label, build_pieces(r, page_range, landscape), stem))
    else:
        r = open_pdf(inputs[0])
        specs = booklets or [page_range]
        for n, spec in enumerate(specs, 1):
            label = (", ".join(s.strip() for s in spec.split(",") if s.strip())
                     if spec else f"1-{len(r.pages)}")
            stem = os.path.splitext(os.path.basename(inputs[0]))[0]
            plan.append((f"book{n}", label, build_pieces(r, spec, landscape), stem))

    base = output or os.path.splitext(inputs[0])[0] + "_booklet.pdf"
    if not base.lower().endswith(".pdf"):
        base += ".pdf"

    split = len(plan) > 1 and not merge
    writer = None if split else PdfWriter()
    shared: dict = {}
    result = Result(signature=signature)
    sheet_no = 0
    for n, (tag, label, pages, stem) in enumerate(plan, 1):
        cover = None
        if cover_label and blank_start > 0:
            cover = [(stem, 14)]
            if len(plan) > 1:
                cover.append((f"Book {n} of {len(plan)}", 11))
            cover.append((f"Pages {label}", 10))
        content = len(pages)
        pages = [None] * blank_start + pages
        if keep_spreads and landscape == "split":
            pages, _ = align_spreads(pages)
        groups = split_signatures(pages, signature)
        slots = sum(len(g) for g in groups)
        sheets = slots // 4
        cb = (lambda d, t, n=n: progress(n, d, t)) if progress else None
        side_labels: list = []
        if split:
            w = PdfWriter()
            nrot = impose(w, groups, sheet_w, sheet_h, margin, cb, trim, auto_rotate, {}, cover,
                          side_labels)
            out = os.path.splitext(base)[0] + f"_{tag}.pdf"
            with open(out, "wb") as f:
                w.write(f)
            result.outputs.append(out)
            where, file, first_side = os.path.basename(out), out, 0
        else:
            nrot = impose(writer, groups, sheet_w, sheet_h, margin, cb, trim, auto_rotate, shared,
                          cover, side_labels)
            a, b = sheet_no + 1, sheet_no + sheets
            where = f"sheet {a}" if a == b else f"sheet {a}-{b}"
            file, first_side = base, 2 * sheet_no
        sheet_no += sheets
        result.booklets.append(BookletInfo(n, label, content, slots - content,
                                           sheets, len(groups), where, nrot,
                                           file, first_side, [len(g) for g in groups],
                                           side_labels))

    if not split:
        with open(base, "wb") as f:
            writer.write(f)
        result.outputs.append(base)
    return result


def format_summary(result: Result) -> str:
    """Render the result as a plain-text table."""
    head = ["#", "Source pages", "Pages", "Blank", "Sheets", "Stacks", "Rotated", "Location"]
    rows = [[str(b.number), b.source, str(b.pages), f"+{b.blank}", str(b.sheets),
             str(b.stacks), str(b.rotated), b.location] for b in result.booklets]
    right = {0, 2, 3, 4, 5, 6}
    drop = []
    if not any(b.rotated for b in result.booklets):
        drop.append(6)
    if not result.signature:
        drop.append(5)
    for i in drop:  # highest index first
        head.pop(i)
        for row in rows:
            row.pop(i)
    right = {i - sum(1 for d in drop if d < i) for i in right if i not in drop}
    widths = [max(len(head[i]), *(len(r[i]) for r in rows)) for i in range(len(head))]

    def line(cells):
        return "  ".join(c.rjust(w) if i in right else c.ljust(w)
                         for i, (c, w) in enumerate(zip(cells, widths))).rstrip()

    out = [line(head), "  ".join("-" * w for w in widths)]
    out += [line(r) for r in rows]
    out.append("")
    out.append(f"Total   {len(result.booklets)} booklet(s), {result.total_sheets} sheet(s) of paper")
    out += [f"Output  {o}" for o in result.outputs]
    out.append("Print   double-sided, FLIP ON SHORT EDGE, actual size (100%)")
    if any(b.rotated for b in result.booklets):
        out.append("Note    rotated pages are read by turning the booklet sideways")
    return "\n".join(out)
