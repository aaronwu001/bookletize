"""
bookletize-plan: look at a PDF and plan how to print it with bookletize.

It answers the questions you would otherwise judge by eye:
  1. Layout: normal portrait pages, landscape pages, one page in two columns,
     or two book pages side by side on one PDF page (a 2-up scan)?
  2. Margins: how much blank border can be trimmed safely?
  3. Structure: where do parts and chapters start? (running headers/footers
     are ignored, they repeat on every page)
  4. Page numbers: how do PDF page numbers relate to the printed numbers?
  5. Plan: where to cut the document into booklets of a comfortable size,
     always between whole pages, preferring chapter starts.

It prints a report and a ready-to-run bookletize command. It never changes
the PDF. Needs the optional PyMuPDF dependency:
  pip install "bookletize[plan] @ git+https://github.com/aaronwu001/bookletize.git"

Usage:
  bookletize-plan book.pdf
  bookletize-plan book.pdf --first 17 --last 324 --sheets 10
  bookletize-plan book.pdf --mode rotate --json plan.json
  python -m bookletize.plan book.pdf          (same thing)
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass, asdict

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    fitz = None

MM = 72 / 25.4
MAJOR = re.compile(r"^(part|book|volume|appendix|appendices|annex)\b|^第.{1,6}[部篇卷編]", re.I)
CHAPTER = re.compile(
    r"^(chapter|section|lecture|lesson|unit)\b|^§\s*\d|^\d{1,3}(\.\d+)*\.?\s+\S|^[IVXLC]{1,6}\.\s+\S"
    r"|^第.{1,6}[章節讲講課]", re.I)


# --------------------------------------------------------------------------- #
# Low level helpers
# --------------------------------------------------------------------------- #
def lines_of(page):
    """Text lines: (x0, y0, x1, y1, text, size, bold)."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            text = "".join(s["text"] for s in l["spans"]).strip()   # keep space-only spans
            text = re.sub(r"\s+", " ", text)
            spans = [s for s in l["spans"] if s["text"].strip()]
            if not spans:
                continue
            size = max(s["size"] for s in spans)
            bold = all((s["flags"] & 16) or "bold" in s["font"].lower() or "black" in s["font"].lower()
                       for s in spans)
            x0, y0, x1, y1 = l["bbox"]
            out.append((x0, y0, x1, y1, text, size, bold))
    return out


def sample(n, k=40):
    """Up to k page indices spread over the document (skipping the very start)."""
    if n <= k:
        return list(range(n))
    start = min(n // 10, 20)
    return sorted({start + round(i * (n - 1 - start) / (k - 1)) for i in range(k)})


def norm(text):
    return re.sub(r"\d+", "#", text.lower()).strip()


# --------------------------------------------------------------------------- #
# Analysis
# --------------------------------------------------------------------------- #
@dataclass
class Heading:
    page: int          # 1-based PDF page
    half: str          # "L", "R" or "" (whole page)
    y: float           # 0 = top of the text area, 1 = bottom
    level: str         # "major" or "chapter"
    text: str


def analyse(doc, band=0.07):
    n = len(doc)
    idx = sample(n)
    landscape = sum(1 for i in range(n) if doc[i].rect.width > doc[i].rect.height * 1.05)

    # running headers / footers: normalised lines that repeat on many sampled pages
    body_sizes = Counter()
    for i in idx:
        page = doc[i]
        for x0, y0, x1, y1, text, size, bold in lines_of(page):
            body_sizes[round(size, 1)] += len(text)
    body = body_sizes.most_common(1)[0][0] if body_sizes else 10

    # running headers / footers: rows of text that sit at the same height on many
    # pages (the words change from chapter to chapter, the position does not)
    # and whose text mostly repeats (book title, chapter name, page number with
    # digits masked). Ordinary first lines of text and chapter titles sit at fixed
    # heights too, but their text is different every time.
    all_lines = [lines_of(doc[i]) for i in range(n)]
    row_texts: dict[int, Counter] = {}
    for i, ls in enumerate(all_lines):
        H = doc[i].rect.height
        for l in ls:
            if l[1] < H * 0.15 or l[3] > H * 0.85:
                row_texts.setdefault(round(l[1] / H * 200), Counter())[norm(l[4])] += 1
    running_rows = set()
    for y, texts in row_texts.items():
        total = sum(texts.values())
        repeated = sum(c for c in texts.values() if c >= 3)
        if total >= max(3, n * 0.3) and repeated >= total * 0.5:
            running_rows.add(y)

    def is_running(line, H):
        y = round(line[1] / H * 200)
        return any(abs(y - r) <= 1 for r in running_rows)

    # landscape structure
    crossing, two_numbers, one_number, checked = 0, 0, 0, 0
    for i in idx:
        page = doc[i]
        W, H = page.rect.width, page.rect.height
        if W <= H * 1.05:
            continue
        checked += 1
        mid = W / 2
        ls = lines_of(page)
        body_lines = [l for l in ls if H * band < l[1] < H * (1 - band)]
        if body_lines:
            crossing += sum(1 for l in body_lines if l[0] < mid - 15 and l[2] > mid + 15) / len(body_lines)
        nums = [l for l in ls if re.fullmatch(r"\d{1,4}|[ivxlc]{1,6}", l[4].strip(), re.I)
                and (l[1] > H * (1 - band * 1.6) or l[3] < H * band * 1.6)]
        halves = {"L" if (l[0] + l[2]) / 2 < mid - 20 else "R" if (l[0] + l[2]) / 2 > mid + 20 else "C"
                  for l in nums}
        if {"L", "R"} <= halves:
            two_numbers += 1
        elif halves:
            one_number += 1
    crossing = crossing / checked if checked else 0

    if landscape < n * 0.5:
        layout = "portrait"
    elif checked and two_numbers >= checked * 0.4:
        layout = "two-up"            # two book pages side by side
    elif crossing < 0.05:
        layout = "two-column"        # one page, two columns
    else:
        layout = "landscape"         # one wide page (slides, tables)

    # printed page numbers vs PDF pages
    offset, labels = None, [doc[i].get_label() for i in range(n)]
    if any(labels):
        numeric = [(i, int(l)) for i, l in enumerate(labels) if l and l.isdigit()]
        if numeric:
            offset = Counter(i + 1 - v for i, v in numeric).most_common(1)[0][0]
    if offset is None:
        diffs = Counter()
        for i in idx:
            page = doc[i]
            H = page.rect.height
            for l in lines_of(page):
                if re.fullmatch(r"\d{1,4}", l[4].strip()) and (l[1] > H * 0.88 or l[3] < H * 0.12):
                    d = i + 1 - int(l[4])
                    if layout == "two-up":
                        d = None
                    if d is not None:
                        diffs[d] += 1
        if diffs and diffs.most_common(1)[0][1] >= max(3, len(idx) * 0.3):
            offset = diffs.most_common(1)[0][0]

    # headings (whole document)
    split = layout in ("two-up", "two-column")
    heads: list[Heading] = []
    toc_pages = []
    for i in range(n):
        page = doc[i]
        W, H = page.rect.width, page.rect.height
        top, bottom = H * band, H * (1 - band)
        page_lines = all_lines[i]
        # table of contents / index: many dotted leaders or bare page numbers
        leaders = sum(1 for l in page_lines if re.search(r"(\.\s?){5,}|…{2,}", l[4]))
        bare = sum(1 for l in page_lines if re.fullmatch(r"\d{1,4}", l[4]))
        if leaders >= 5 or (bare >= 8 and bare >= len(page_lines) * 0.25):
            toc_pages.append(i + 1)
            continue
        for x0, y0, x1, y1, text, size, bold in page_lines:
            if is_running((x0, y0, x1, y1), H) or len(text) > 90:
                continue
            big = size >= body * 1.15
            if not (big or (bold and (MAJOR.match(text) or CHAPTER.match(text)))):
                continue
            if not (MAJOR.match(text) or CHAPTER.match(text) or size >= body * 1.4):
                continue
            # words decide the level first; size only when there are no such words
            if MAJOR.match(text):
                level = "major"
            elif CHAPTER.match(text):
                level = "chapter"
            else:
                level = "major" if size >= body * 1.6 else "chapter"
            half = ("L" if x0 < W / 2 else "R") if split else ""
            heads.append(Heading(i + 1, half, round(max(0.0, (y0 - top) / (bottom - top)), 3),
                                 level, text[:70]))

    # pages full of heading-like lines are tables of contents or indexes, not chapter starts
    per_page = Counter(h.page for h in heads)
    heads = [h for h in heads if per_page[h.page] <= 4]

    # safe trim from ink on sampled pages (rendered, so images count too)
    ink = None
    for i in idx[:25]:
        page = doc[i]
        pix = page.get_pixmap(dpi=30, colorspace=fitz.csGRAY)
        w, h, s = pix.width, pix.height, pix.samples
        rows = [y for y in range(h) if any(s[y * w + x] < 200 for x in range(w))]
        cols = [x for x in range(w) if any(s[y * w + x] < 200 for y in range(0, h, 2))]
        if not rows or not cols:
            continue
        sx, sy = page.rect.width / w, page.rect.height / h
        box = (cols[0] * sx, rows[0] * sy, page.rect.width - (cols[-1] + 1) * sx,
               page.rect.height - (rows[-1] + 1) * sy)
        ink = box if ink is None else tuple(min(a, b) for a, b in zip(ink, box))
    trim = None
    if ink:
        # left, top, right, bottom margins -> bookletize order left,right,top,bottom, minus 2 mm safety
        l, t, r, b = (max(0, math.floor(v / MM - 2)) for v in ink)
        trim = (l, r, t, b) if max(l, r, t, b) >= 3 else None

    return dict(pages=n, landscape_pages=landscape, layout=layout, toc_pages=toc_pages, crossing=round(crossing, 3),
                two_numbers=two_numbers, checked=checked, body_size=body, page_offset=offset,
                trim_mm=trim, headings=heads)


# --------------------------------------------------------------------------- #
# Planning
# --------------------------------------------------------------------------- #
def plan(info, first, last, split, blank_start=1, target=10, lo=7, hi=12, cut_halves=False):
    """
    Cut pages first..last into booklets. Units are whole PDF pages, or half
    pages when cut_halves is set (2-up scans, where each half is a real page).
    Booklets prefer to start where a chapter starts near the top, never swallow
    a major heading (Part, Book, Appendix...), and aim for `target` sheets.
    """
    if cut_halves:
        units = [(p, h) for p in range(first, last + 1) for h in ("L", "R")]
    else:
        units = [(p, "") for p in range(first, last + 1)]
    per_unit = 2 if (split and not cut_halves) else 1   # booklet pages per unit

    heads_at = {}
    for h in info["headings"]:
        key = (h.page, h.half if cut_halves else "")
        heads_at.setdefault(key, []).append(h)
    major_units = {i for i, u in enumerate(units) if any(h.level == "major" for h in heads_at.get(u, []))}

    def start_cost(i):
        """How good is it to start a booklet at unit i? lower is better."""
        if i >= len(units):
            return 0
        if i in major_units:
            return -100
        hs = heads_at.get(units[i], [])
        first_col = [h for h in hs if cut_halves or h.half in ("", "L")]
        if first_col:
            return min(h.y for h in first_col)          # 0 when the chapter starts at the top
        return 1.5 if hs else 3

    def slots(i, j):
        """Booklet pages for units i..j-1, incl. blank cover and blanks that keep spreads."""
        count = blank_start
        for p, h in units[i:j]:
            if cut_halves and ((h == "L" and count % 2 == 0) or (h == "R" and count % 2 == 1)):
                count += 1
            count += per_unit
        return count

    N = len(units)

    def solve(respect_majors):
        best = [math.inf] * (N + 1)
        prev = [None] * (N + 1)
        best[0] = 0
        for j in range(1, N + 1):
            for i in range(max(0, j - 400), j):
                if best[i] == math.inf:
                    continue
                k = slots(i, j)
                sheets = math.ceil(k / 4)
                if sheets > hi:
                    continue
                if sheets < lo and not (i == 0 and j == N):
                    continue
                if respect_majors and any(i < m < j for m in major_units):
                    continue
                cost = best[i] + 8 * start_cost(j) + (4 * sheets - k) + abs(sheets - target)
                if cost < best[j]:
                    best[j], prev[j] = cost, i
        if best[N] == math.inf:
            return None
        segs, j = [], N
        while j:
            segs.append((prev[j], j))
            j = prev[j]
        return segs[::-1]

    segs = solve(True) or solve(False) or [(0, N)]
    out = []
    for i, j in segs:
        (a, ah), (b, bh) = units[i], units[j - 1]
        rng = f"{a}-{b}" if (ah, bh) in (("", ""), ("L", "R")) else f"{a}{ah}-{b}{bh}"
        if a == b and ah == bh:
            rng = f"{a}{ah}"
        k = slots(i, j)
        sheets = math.ceil(k / 4)
        hs = heads_at.get(units[i], [])
        out.append(dict(range=rng, first=a, last=b, pages=j - i, sheets=sheets,
                        blank=4 * sheets - (j - i) * per_unit,
                        starts_with=(hs[0].text if hs else None),
                        starts_at_top=bool(hs) and min(h.y for h in hs) < 0.15))
    return out


# --------------------------------------------------------------------------- #
def main(argv=None):
    if fitz is None:
        raise SystemExit('bookletize-plan needs PyMuPDF: pip install "bookletize[plan]" '
                         "(or: pip install pymupdf)")
    ap = argparse.ArgumentParser(prog="bookletize-plan",
                                 description="Analyse a PDF and plan bookletize booklets.")
    ap.add_argument("pdf")
    ap.add_argument("--first", type=int, help="first PDF page to print (default: first heading)")
    ap.add_argument("--last", type=int, help="last PDF page to print (default: last page)")
    ap.add_argument("--sheets", type=int, default=10, help="target sheets per booklet (default 10)")
    ap.add_argument("--min-sheets", type=int, default=7)
    ap.add_argument("--max-sheets", type=int, default=12)
    ap.add_argument("--mode", choices=["auto", "split", "rotate", "keep", "portrait"], default="auto",
                    help="how to treat landscape pages (default: decided from the layout)")
    ap.add_argument("--blank-start", type=int, default=1)
    ap.add_argument("--json", help="also write the analysis and plan as JSON")
    args = ap.parse_args(argv)

    doc = fitz.open(args.pdf)
    info = analyse(doc)
    layout = info["layout"]
    mode = args.mode
    if mode == "auto":
        mode = {"two-up": "split", "two-column": "split", "landscape": "rotate"}.get(layout, "portrait")
    split = mode == "split"

    heads = info["headings"]
    first = args.first or 1
    last = args.last or info["pages"]
    if not split:
        for h in heads:
            h.half = ""
    booklets = plan(info, first, last, split, args.blank_start, args.sheets,
                    args.min_sheets, args.max_sheets, cut_halves=(split and layout == "two-up"))

    # ---------------- report ----------------
    off = info["page_offset"]
    printed = (lambda p: f" (printed {p - off})" if off is not None and p - off > 0 else "")
    desc = {
        "portrait": "normal portrait pages",
        "two-up": "two book pages side by side on each PDF page (2-up): split them",
        "two-column": "ONE page laid out in two columns on a landscape sheet. "
                      "split = bigger text, but centred page numbers and full-width footnotes "
                      "get cut; rotate = nothing cut, read the booklet sideways",
        "landscape": "wide single pages (slides, tables): rotate them",
    }[layout]
    print(f"File       {args.pdf}")
    print(f"Pages      {info['pages']} ({info['landscape_pages']} landscape)")
    print(f"Layout     {layout}: {desc}")
    print(f"           [evidence: lines crossing the middle {info['crossing']:.1%}, "
          f"two page numbers on {info['two_numbers']}/{info['checked']} sampled landscape pages]")
    print(f"Numbers    " + (f"printed page = PDF page - {off}" if off is not None else "no consistent printed page numbers found"))
    print(f"Trim       " + (",".join(map(str, info['trim_mm'])) + " mm (left,right,top,bottom; 2 mm safety kept)"
                            if info["trim_mm"] else "margins are small, no trim suggested"))
    majors = [h for h in heads if h.level == "major"]
    print(f"Headings   {len(heads)} found ({len(majors)} major)")
    for h in majors:
        print(f"           p.{h.page}{h.half}{printed(h.page)}  {h.text}")
    if info["toc_pages"]:
        tp = info["toc_pages"]
        print(f"Contents   table of contents / index on PDF pages {', '.join(map(str, tp[:12]))}"
              + (" ..." if len(tp) > 12 else ""))
    body_start = min((h.page for h in heads if h.page not in info["toc_pages"]), default=1)
    if first == 1 and body_start > 1:
        print(f"Front      pages 1-{body_start - 1} come before the first heading (title, contents...). "
              f"Use --first {body_start} to leave them out.")
    print()
    cuts = ("cuts between book pages (halves)" if split and layout == "two-up"
            else "cuts only between whole PDF pages")
    print(f"Plan       mode={mode}, {args.blank_start} blank cover page(s), about {args.sheets} "
          f"sheets per booklet, {cuts}")
    print(f"{'#':>3}  {'PDF pages':<11} {'printed':<10} {'sheets':>6} {'blank':>5}  starts with"
          f"   (blank = blank pages incl. cover)")
    for n, b in enumerate(booklets, 1):
        pr = (f"{b['first'] - off}-{b['last'] - off}" if off is not None and b['first'] - off > 0 else "")
        start = b["starts_with"] or "(continues previous chapter)"
        if b["starts_with"] and not b["starts_at_top"]:
            start += "  [chapter starts lower on the page]"
        print(f"{n:>3}  {b['range']:<11} {pr:<10} "
              f"{b['sheets']:>6} {b['blank']:>5}  {start}")
    print(f"     total {sum(b['sheets'] for b in booklets)} sheets in {len(booklets)} booklets")

    name = args.pdf if " " not in args.pdf else f'"{args.pdf}"'
    parts = [f"python -m bookletize {name}"]
    if mode in ("split", "rotate", "keep"):
        parts.append(f"--landscape {mode}")
    if args.blank_start:
        parts.append(f"--blank-start {args.blank_start}")
    if info["trim_mm"]:
        parts.append("--trim " + ",".join(map(str, info["trim_mm"])))
    parts.append("--preview")
    parts += [f"-c {b['range']}" for b in booklets]
    print()
    print("Command")
    print(" ".join(parts))

    if args.json:
        with open(args.json, "w") as f:
            json.dump(dict(info, headings=[asdict(h) for h in heads], mode=mode,
                           booklets=booklets, command=" ".join(parts)), f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
