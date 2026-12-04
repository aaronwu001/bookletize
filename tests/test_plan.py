"""Tests for bookletize-plan (needs PyMuPDF, which also builds the test PDFs)."""
import re
import shlex

import pytest

fitz = pytest.importorskip("pymupdf")

from bookletize import plan as P  # noqa: E402
from bookletize.cli import main as cli_main  # noqa: E402
from bookletize.core import make_booklets  # noqa: E402
from bookletize.preview import reading_labels  # noqa: E402

WORDS = ("lorem ipsum dolor amet consectetur adipiscing elit sed tempor incididunt labore "
         "dolore magna aliqua enim minim veniam quis nostrud exercitation ullamco").split()


def filler(page, x, y, width, lines, size=10, seed=0):
    """Body text: every line different, like real prose."""
    import random
    rnd = random.Random(seed)
    n = max(3, int(width / (size * 3.2)))
    for k in range(lines):
        words = [rnd.choice(WORDS) for _ in range(n)]
        page.insert_text((x, y + k * size * 1.35), " ".join(words), fontsize=size, fontname="tiro")


def portrait_book(path, chapters, parts, body_pages=80, front=4):
    """Title, contents (dotted leaders), preface, then body pages with a running
    header (changing chapter name), centred page numbers, and chapter headings
    at the top of their pages."""
    doc = fitz.open()
    W, H = 595, 842
    page = doc.new_page(width=W, height=H)
    page.insert_text((80, 300), "A Test Book", fontsize=30, fontname="hebo")
    for t in range(2):
        page = doc.new_page(width=W, height=H)
        page.insert_text((72, 80), "Contents", fontsize=16, fontname="hebo")
        for k in range(25):
            page.insert_text((72, 120 + k * 22), f"Chapter {k + 1 + 25 * t}. A title " + ". " * 25 + str(k * 3 + 1),
                             fontsize=10, fontname="tiro")
    for _ in range(front - 3):
        page = doc.new_page(width=W, height=H)
        filler(page, 72, 80, 440, 50)
    ch = 0
    for p in range(1, body_pages + 1):
        page = doc.new_page(width=W, height=H)
        if p in chapters:
            ch += 1
        page.insert_text((72, 40), f"A Test Book   Chapter {max(ch, 1)}", fontsize=8, fontname="tiro")
        page.insert_text((W / 2 - 5, 815), str(p), fontsize=9, fontname="tiro")
        y = 90
        if p in parts:
            page.insert_text((72, y), f"Part {parts.index(p) + 1}. A big part", fontsize=22, fontname="hebo")
            y += 40
        if p in chapters:
            page.insert_text((72, y), f"Chapter {ch}. Something", fontsize=16, fontname="hebo")
            y += 35
        filler(page, 72, y, 440, int((780 - y) / 13.5), seed=p)
    doc.save(path)
    return front  # printed page = PDF page - front


def landscape_doc(path, pages, kind, chapters=()):
    """kind: 'two-up' (two book pages, two page numbers), 'two-column' (one page,
    two columns, one centred number), 'slides' (lines across the whole width)."""
    doc = fitz.open()
    W, H = 842, 595
    for p in range(1, pages + 1):
        page = doc.new_page(width=W, height=H)
        if kind == "slides":
            page.insert_text((50, 70), f"Slide {p}: a title that runs across the slide", fontsize=26,
                             fontname="hebo")
            for k in range(8):
                page.insert_text((60, 130 + k * 45), "- " + " ".join(WORDS[:14]), fontsize=16,
                                 fontname="helv")
            continue
        for half in (0, 1):
            x0 = half * W / 2 + 40
            y = 60
            key = (p, "LR"[half])
            if key in chapters:
                page.insert_text((x0, y), f"Chapter {chapters.index(key) + 1}. Heading", fontsize=16,
                                 fontname="hebo")
                y += 30
            filler(page, x0, y, W / 2 - 90, int((540 - y) / 13.5), seed=p * 2 + half)
            if kind == "two-up":
                page.insert_text((half * W / 2 + W / 4 - 5, 575), str(2 * p - 1 + half), fontsize=9,
                                 fontname="tiro")
        if kind == "two-column":
            page.insert_text((W / 2 - 5, 575), str(p), fontsize=9, fontname="tiro")
    doc.save(path)


def run_plan(path, **kw):
    doc = fitz.open(path)
    info = P.analyse(doc)
    return info


def contiguous(booklets, first, last, halves=False):
    """Booklets cover first..last exactly once, in order."""
    units = []
    for b in booklets:
        m = re.fullmatch(r"(\d+)([LR]?)(?:-(\d+)([LR]?))?", b["range"])
        a, ah, z, zh = m.groups()
        z, zh = (z, zh) if z else (a, ah)
        for p in range(int(a), int(z) + 1):
            for h in ("L", "R") if halves else ("",):
                if halves and ((p == int(a) and ah == "R" and h == "L") or (p == int(z) and zh == "L" and h == "R")):
                    continue
                units.append((p, h))
    want = [(p, h) for p in range(first, last + 1) for h in (("L", "R") if halves else ("",))]
    return units == want


# --------------------------------------------------------------------------- #
def test_portrait_book(tmp_path, capsys):
    chapters = [1, 9, 15, 24, 30, 41, 47, 55, 66, 70]
    parts = [1, 41]
    path = str(tmp_path / "book.pdf")
    front = portrait_book(path, chapters, parts)
    info = run_plan(path)
    assert info["layout"] == "portrait"
    assert info["page_offset"] == front
    assert info["toc_pages"] == [2, 3]
    found = sorted({h.page - front for h in info["headings"] if h.text.startswith("Chapter")})
    assert found == chapters                              # running headers not mistaken for chapters
    majors = sorted(h.page - front for h in info["headings"] if h.level == "major" and h.page > 1)
    assert majors == parts

    first = front + 1
    booklets = P.plan(info, first, info["pages"], split=False)
    assert contiguous(booklets, first, info["pages"])
    starts = {b["first"] - front for b in booklets}
    assert starts <= set(chapters)                        # every booklet starts at a chapter
    assert 41 in starts                                   # and a part always starts a booklet
    assert all(7 <= b["sheets"] <= 12 for b in booklets[:-1])


def test_two_up_scan_cuts_between_book_pages(tmp_path):
    chapters = [(1, "L"), (8, "R"), (19, "L"), (27, "R")]
    path = str(tmp_path / "scan.pdf")
    landscape_doc(path, 40, "two-up", chapters)
    info = run_plan(path)
    assert info["layout"] == "two-up"
    booklets = P.plan(info, 1, 40, split=True, cut_halves=True)
    assert contiguous(booklets, 1, 40, halves=True)
    starts = {b["range"].split("-")[0] for b in booklets}
    starts = {s if s[-1] in "LR" else s + "L" for s in starts}   # "1-19" starts at 1L
    assert starts <= {f"{p}{h}" for p, h in chapters}


def test_two_column_page_keeps_whole_pages(tmp_path):
    chapters = [(1, "L"), (12, "R"), (20, "L"), (31, "L")]
    path = str(tmp_path / "cols.pdf")
    landscape_doc(path, 40, "two-column", chapters)
    info = run_plan(path)
    assert info["layout"] == "two-column"
    booklets = P.plan(info, 1, 40, split=True)
    assert contiguous(booklets, 1, 40)
    assert all(re.fullmatch(r"\d+-\d+", b["range"]) for b in booklets)   # never a half-page cut


def test_slides_are_rotated(tmp_path):
    path = str(tmp_path / "slides.pdf")
    landscape_doc(path, 12, "slides")
    assert run_plan(path)["layout"] == "landscape"


@pytest.mark.parametrize("kind", ["portrait", "two-up", "two-column"])
def test_planned_command_runs_and_reads_correctly(tmp_path, capsys, kind):
    path = str(tmp_path / "doc.pdf")
    if kind == "portrait":
        portrait_book(path, [1, 9, 15, 24, 30, 41, 47, 55, 66, 70], [1, 41])
    else:
        landscape_doc(path, 30, kind, [(1, "L"), (9, "R"), (17, "L"), (24, "R")])
    out_json = str(tmp_path / "plan.json")
    P.main([path, "--json", out_json])
    import json
    cmd = json.load(open(out_json))["command"]
    argv = shlex.split(cmd)[3:]                       # drop "python -m bookletize"
    argv[0] = path
    argv += ["-o", str(tmp_path / "out.pdf")]
    assert cli_main(argv) == 0
    out = capsys.readouterr().out
    assert "Preview" in out
    # rebuild the same booklets and check every split half is on its own side
    if kind != "portrait":
        specs = [argv[i + 1] for i, a in enumerate(argv) if a == "-c"]
        res = make_booklets([path], booklets=specs, landscape="split", blank_start=1,
                            output=str(tmp_path / "chk.pdf"))
        for labels in reading_labels(res):
            for page_no, lab in enumerate(labels, 1):
                if lab.endswith("L"):
                    assert page_no % 2 == 0
                elif lab.endswith("R"):
                    assert page_no % 2 == 1
