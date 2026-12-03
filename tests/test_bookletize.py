import os

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
)

from bookletize import BookletError, booklet_order, cli, make_booklets, parse_ranges
from bookletize.core import MM, split_signatures


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def make_pdf(path, n, rotate=None, size=(595, 842)):
    """PDF whose page i (1-based) has the content stream '% PAGE i'."""
    w = PdfWriter()
    for i in range(1, n + 1):
        page = w.add_blank_page(width=size[0], height=size[1])
        s = DecodedStreamObject()
        s.set_data(f"% PAGE {i}\n".encode())
        page[NameObject("/Contents")] = w._add_object(s)
        if rotate:
            page.rotation = rotate
    with open(path, "wb") as f:
        w.write(f)
    return str(path)


def sides(path):
    """Return [(left, right), ...] page numbers per sheet side (None = blank)."""
    out = []
    for page in PdfReader(path).pages:
        xobjs = page["/Resources"]["/XObject"]
        ops = page.get_contents().get_data().decode()
        found = []
        for line in ops.splitlines():
            tok = line.split()
            name = tok[-3]
            x = float(tok[1])  # left edge of the clip rectangle
            data = xobjs[name].get_object().get_data().decode()
            found.append((x, int(data.split()[-1])))
        left = next((p for x, p in found if x < 421), None)
        right = next((p for x, p in found if x >= 421), None)
        out.append((left, right))
    return out


# --------------------------------------------------------------------------- #
# pure functions
# --------------------------------------------------------------------------- #
def test_booklet_order_8():
    assert booklet_order(8) == [(7, 0), (1, 6), (5, 2), (3, 4)]


@pytest.mark.parametrize("n", [4, 8, 12, 48, 400])
def test_booklet_order_is_permutation(n):
    flat = [p for side in booklet_order(n) for p in side]
    assert sorted(flat) == list(range(n))


def test_booklet_order_rejects_non_multiple_of_4():
    with pytest.raises(ValueError):
        booklet_order(6)


def test_parse_ranges():
    assert parse_ranges("1-3,7,9-", 10) == [0, 1, 2, 6, 8, 9]
    assert parse_ranges("", 3) == [0, 1, 2]
    assert parse_ranges(" 2 - 3 , 5 ", 5) == [1, 2, 4]


@pytest.mark.parametrize("bad", ["0-3", "5-2", "11", "a-b", ","])
def test_parse_ranges_invalid(bad):
    with pytest.raises(BookletError):
        parse_ranges(bad, 10)


def test_split_signatures_pads_each_stack():
    groups = split_signatures(list(range(10)), 8)
    assert [len(g) for g in groups] == [8, 4]
    assert groups[1] == [8, 9, None, None]


# --------------------------------------------------------------------------- #
# end to end
# --------------------------------------------------------------------------- #
def test_single_booklet_order(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 8)
    res = make_booklets([src])
    assert sides(res.outputs[0]) == [(8, 1), (2, 7), (6, 3), (4, 5)]


def test_padding_with_blanks(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 5)
    res = make_booklets([src])
    assert res.booklets[0].blank == 3
    assert sides(res.outputs[0]) == [(None, 1), (2, None), (None, 3), (4, 5)]


def test_several_booklets_split_files(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 20)
    res = make_booklets([src], booklets=["1-3,6", "10-13"])
    assert len(res.outputs) == 2
    assert sides(res.outputs[0]) == [(6, 1), (2, 3)]
    assert sides(res.outputs[1]) == [(13, 10), (11, 12)]


def test_merge_keeps_booklets_separate(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 20)
    res = make_booklets([src], booklets=["1-5", "6-9"], merge=True)
    assert len(res.outputs) == 1
    assert [b.location for b in res.booklets] == ["sheet 1-2", "sheet 3"]
    assert sides(res.outputs[0])[4:] == [(9, 6), (7, 8)]


def test_multiple_files(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 4)
    b = make_pdf(tmp_path / "b.pdf", 2)
    res = make_booklets([a, b], output=str(tmp_path / "out.pdf"))
    assert [o.rsplit("_", 1)[-1] for o in res.outputs] == ["a.pdf", "b.pdf"]


def test_page_with_rotate_attribute_is_not_turned_again(tmp_path):
    # portrait page shown landscape by /Rotate 90 -> turned back to fit the slot
    src = make_pdf(tmp_path / "a.pdf", 4, rotate=90)
    res = make_booklets([src])
    assert res.booklets[0].rotated == 4


def test_portrait_pages_are_not_rotated(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 4)
    assert make_booklets([src]).booklets[0].rotated == 0


def test_landscape_pages_are_rotated_and_fill_slot(tmp_path):
    from bookletize.core import page_placement
    src = make_pdf(tmp_path / "a.pdf", 4, size=(792, 612))
    page = PdfReader(src).pages[0]
    slot_w, slot_h = 841.89 / 2, 595.276
    _, clip, rotated = page_placement(page, 0, slot_w, slot_h, 0)
    assert rotated
    assert abs(clip[2] - slot_w) < 1e-6 or abs(clip[3] - slot_h) < 1e-6
    _, clip0, rotated0 = page_placement(page, 0, slot_w, slot_h, 0, auto_rotate=False)
    assert not rotated0
    assert clip[2] * clip[3] > clip0[2] * clip0[3] * 1.5


def test_keep_option(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 4, size=(792, 612))
    assert make_booklets([src], landscape="keep").booklets[0].rotated == 0
    assert make_booklets([src]).booklets[0].rotated == 4


def test_trim_makes_page_larger(tmp_path):
    from bookletize.core import page_placement
    src = make_pdf(tmp_path / "a.pdf", 1)
    page = PdfReader(src).pages[0]
    a, _, _ = page_placement(page, 0, 420, 595, 0)
    b, _, _ = page_placement(page, 0, 420, 595, 0, trim=(30, 30, 30, 30))
    assert b.ctm[0] > a.ctm[0] * 1.05  # ctm[0] is the scale factor


def test_trim_too_large(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 4)
    with pytest.raises(BookletError):
        make_booklets([src], trim=(400, 400, 0, 0))


def test_parse_trim():
    from bookletize.cli import parse_trim
    from bookletize.core import MM
    assert parse_trim("10") == tuple([10 * MM] * 4)
    assert parse_trim("1,2,3,4") == (MM, 2 * MM, 3 * MM, 4 * MM)
    with pytest.raises(BookletError):
        parse_trim("1,2")


def test_invalid_signature(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 4)
    with pytest.raises(BookletError):
        make_booklets([src], signature=6)


@pytest.mark.parametrize("mm", [-1, 106, 500])
def test_margin_out_of_range(tmp_path, mm):
    # half an A4 landscape sheet is 148.5 mm wide, so 106 mm per side leaves nothing
    src = make_pdf(tmp_path / "a.pdf", 4)
    with pytest.raises(BookletError, match="Margin"):
        make_booklets([src], margin=mm * MM)


def test_same_file_name_in_two_folders(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "y").mkdir()
    a = make_pdf(tmp_path / "x" / "ch.pdf", 4)
    b = make_pdf(tmp_path / "y" / "ch.pdf", 8)
    res = make_booklets([a, b], output=str(tmp_path / "out.pdf"))
    assert [os.path.basename(o) for o in res.outputs] == ["out_ch.pdf", "out_ch_2.pdf"]
    assert [len(PdfReader(o).pages) for o in res.outputs] == [2, 4]


def test_empty_pdf(tmp_path):
    path = tmp_path / "empty.pdf"
    PdfWriter().write(str(path))
    with pytest.raises(BookletError, match="no pages"):
        make_booklets([str(path)])


def test_not_a_pdf(tmp_path):
    path = tmp_path / "bad.pdf"
    path.write_text("hello")
    with pytest.raises(BookletError, match="Cannot read"):
        make_booklets([str(path)])


def test_encrypted_without_user_password_opens(tmp_path):
    # Many PDFs only carry an owner password (print/copy restrictions) and open freely.
    w = PdfWriter(clone_from=make_pdf(tmp_path / "a.pdf", 4))
    w.encrypt(user_password="", owner_password="owner", algorithm="AES-256")
    path = str(tmp_path / "enc.pdf")
    w.write(path)
    res = make_booklets([path])
    assert sides(res.outputs[0]) == [(4, 1), (2, 3)]


def test_encrypted_with_user_password(tmp_path):
    w = PdfWriter(clone_from=make_pdf(tmp_path / "a.pdf", 4))
    w.encrypt(user_password="secret", owner_password="owner", algorithm="AES-256")
    path = str(tmp_path / "enc.pdf")
    w.write(path)
    with pytest.raises(BookletError, match="password"):
        make_booklets([path])


def test_cli_reports_errors_without_traceback(tmp_path, capsys):
    path = tmp_path / "bad.pdf"
    path.write_text("hello")
    assert cli.main([str(path)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: Cannot read bad.pdf") and "Traceback" not in err


# --------------------------------------------------------------------------- #
# annotations (highlights, comments, filled form fields)
# --------------------------------------------------------------------------- #
def add_annot(writer, page, text, flags, rect=(100, 100, 300, 200), matrix=None):
    ap = DecodedStreamObject()
    ap.set_data(f"% {text}\n".encode())
    ap.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/BBox"): ArrayObject([FloatObject(v) for v in (0, 0, 50, 25)]),
    })
    if matrix:
        ap[NameObject("/Matrix")] = ArrayObject([FloatObject(v) for v in matrix])
    annot = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/FreeText"),
        NameObject("/Rect"): ArrayObject([FloatObject(v) for v in rect]),
        NameObject("/F"): NumberObject(flags),
        NameObject("/AP"): DictionaryObject({NameObject("/N"): writer._add_object(ap)}),
    })
    annots = page.get("/Annots")
    if annots is None:
        annots = ArrayObject()
        page[NameObject("/Annots")] = annots
    annots.append(writer._add_object(annot))


def placed_annots(path):
    """{source page number: [(annotation text, cm matrix), ...]} for every placed page."""
    out = {}
    for sheet in PdfReader(path).pages:
        for xref in sheet["/Resources"]["/XObject"].values():
            form = xref.get_object()
            lines = form.get_data().decode().splitlines()
            page_no = int(next(ln for ln in lines if ln.startswith("% PAGE")).split()[-1])
            found = []
            for ln in lines:
                if ln.endswith(" Do Q"):
                    parts = ln.split()
                    data = form["/Resources"]["/XObject"][parts[-3]].get_object().get_data()
                    found.append((data.decode().split()[-1], [float(v) for v in parts[1:7]]))
            out[page_no] = found
    return out


def test_printable_annotations_are_drawn(tmp_path):
    w = PdfWriter(clone_from=make_pdf(tmp_path / "a.pdf", 4))
    add_annot(w, w.pages[0], "NOTE1", flags=4)
    add_annot(w, w.pages[1], "HIDDEN", flags=4 | 2)
    add_annot(w, w.pages[1], "SCREENONLY", flags=0)
    add_annot(w, w.pages[2], "SCALED", flags=4, rect=(0, 0, 100, 100), matrix=(1, 0, 0, 1, 10, 20))
    path = str(tmp_path / "annot.pdf")
    w.write(path)
    res = make_booklets([path])
    placed = placed_annots(res.outputs[0])
    assert placed[1] == [("NOTE1", [4, 0, 0, 4, 100, 100])]   # 50x25 box -> 200x100 rect
    assert placed[2] == [] and placed[4] == []
    assert placed[3] == [("SCALED", [2, 0, 0, 4, -20, -80])]  # bbox moved by /Matrix first


def test_annotations_with_shared_resources(tmp_path):
    # Pages that share one /Resources object must each keep their own annotation.
    w = PdfWriter(clone_from=make_pdf(tmp_path / "a.pdf", 4))
    shared = w._add_object(DictionaryObject())
    for i, page in enumerate(w.pages, 1):
        page[NameObject("/Resources")] = shared
        add_annot(w, page, f"A{i}", flags=4)
    path = str(tmp_path / "shared.pdf")
    w.write(path)
    placed = placed_annots(make_booklets([path]).outputs[0])
    assert {p: [t for t, _ in a] for p, a in placed.items()} == {1: ["A1"], 2: ["A2"], 3: ["A3"], 4: ["A4"]}


def test_split_landscape_pages(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 2, size=(792, 612))
    res = make_booklets([src], landscape="split", keep_spreads=False)
    b = res.booklets[0]
    assert (b.pages, b.blank, b.sheets, b.rotated) == (4, 0, 1, 0)
    # one XObject per source page even though each is used twice
    xobjs = set()
    for page in PdfReader(res.outputs[0]).pages:
        for ref in page["/Resources"]["/XObject"].values():
            xobjs.add(ref.idnum)
    assert len(xobjs) == 2


def test_split_halves_left_then_right(tmp_path):
    from bookletize.core import Piece, page_placement
    src = make_pdf(tmp_path / "a.pdf", 1, size=(800, 600))
    page = PdfReader(src).pages[0]
    tl, _, _ = page_placement(page, 0, 400, 600, 0, part="L")
    tr, _, _ = page_placement(page, 0, 400, 600, 0, part="R")
    # the right half is shifted left by half the page width (times the scale)
    assert tl.ctm[0] == tr.ctm[0]
    assert abs((tl.ctm[4] - tr.ctm[4]) - 400 * tl.ctm[0]) < 1e-6


def test_split_rl_order(tmp_path):
    from bookletize.core import expand_pages
    src = make_pdf(tmp_path / "a.pdf", 1, size=(800, 600))
    page = PdfReader(src).pages[0]
    assert [p.part for p in expand_pages([page], "split")] == ["L", "R"]
    assert [p.part for p in expand_pages([page], "split-rl")] == ["R", "L"]


def test_split_leaves_portrait_pages(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 4)
    assert make_booklets([src], landscape="split").booklets[0].pages == 4


def test_unknown_landscape_mode(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 4)
    with pytest.raises(BookletError):
        make_booklets([src], landscape="sideways")


def test_split_trim_keeps_middle(tmp_path):
    from bookletize.core import page_placement
    src = make_pdf(tmp_path / "a.pdf", 1, size=(800, 600))
    page = PdfReader(src).pages[0]
    # left half after trimming 100 from the left edge: x 100..400 (300 wide)
    # right half after trimming 100 from the right edge: x 400..700 (300 wide)
    tl, cl, _ = page_placement(page, 0, 300, 600, 0, trim=(100, 100, 0, 0), part="L")
    tr, cr, _ = page_placement(page, 0, 300, 600, 0, trim=(100, 100, 0, 0), part="R")
    assert abs(tl.ctm[0] - 1) < 1e-9 and abs(tr.ctm[0] - 1) < 1e-9
    assert abs(tl.ctm[4] + 100) < 1e-9   # content x=100 lands at slot x=0
    assert abs(tr.ctm[4] + 400) < 1e-9   # content x=400 lands at slot x=0


def test_parse_spec_halves():
    from bookletize.core import parse_spec
    assert parse_spec("2R-4L", 5) == [(1, "R", None), (2, None, None), (3, None, "L")]
    assert parse_spec("3l", 5) == [(2, "L", "L")]
    assert parse_spec("2-3", 5) == [(1, None, None), (2, None, None)]
    with pytest.raises(BookletError):
        parse_spec("2X", 5)


def _parts(res_pieces):
    return [(int(p.page.get_contents().get_data().split()[-1]), p.part) for p in res_pieces]


def test_half_page_ranges(tmp_path):
    from bookletize.core import build_pieces
    src = make_pdf(tmp_path / "a.pdf", 5, size=(800, 600))
    r = PdfReader(src)
    assert _parts(build_pieces(r, "2R-4L", "split")) == [
        (2, "R"), (3, "L"), (3, "R"), (4, "L")]


def test_half_page_ranges_rl(tmp_path):
    from bookletize.core import build_pieces
    src = make_pdf(tmp_path / "a.pdf", 3, size=(800, 600))
    r = PdfReader(src)
    # right-to-left: R comes first on each page
    assert _parts(build_pieces(r, "1L-3R", "split-rl")) == [
        (1, "L"), (2, "R"), (2, "L"), (3, "R")]


def test_half_needs_split(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 3, size=(800, 600))
    with pytest.raises(BookletError):
        make_booklets([src], page_range="1R-2L")
    with pytest.raises(BookletError):
        make_booklets([src], page_range="2R-2L", landscape="split")


def test_half_page_booklet_end_to_end(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 6, size=(800, 600))
    res = make_booklets([src], booklets=["1L-3L", "3R-6R"], landscape="split", blank_start=1,
                        keep_spreads=False)
    assert [b.pages for b in res.booklets] == [5, 7]
    assert [b.sheets for b in res.booklets] == [2, 2]


# --------------------------------------------------------------------------- #
# no completely blank sides (printers that skip blank pages)
# --------------------------------------------------------------------------- #
def _side_is_empty(page):
    return not page.get_contents().get_data().strip()


@pytest.mark.parametrize("n,blank", [(1, 0), (5, 1), (6, 2), (2, 3), (29, 1), (30, 1)])
def test_no_side_is_completely_empty(tmp_path, n, blank):
    src = make_pdf(tmp_path / "a.pdf", n)
    for label in (True, False):
        res = make_booklets([src], blank_start=blank, cover_label=label,
                            output=str(tmp_path / f"o{label}.pdf"))
        pages = PdfReader(res.outputs[0]).pages
        assert not any(_side_is_empty(p) for p in pages)


def test_blank_side_gets_note(tmp_path):
    # 30 pages + 1 blank cover -> 32: the outer sheet's front holds the
    # padding page and the blank cover, nothing else
    src = make_pdf(tmp_path / "a.pdf", 30)
    res = make_booklets([src], blank_start=1, cover_label=False)
    first = PdfReader(res.outputs[0]).pages[0].get_contents().get_data()
    assert b"intentionally left blank" in first


def test_cover_label(tmp_path):
    src = make_pdf(tmp_path / "My Book.pdf", 20)
    res = make_booklets([src], booklets=["1-6", "7-20"], blank_start=1)
    for i, out in enumerate(res.outputs, 1):
        first = PdfReader(out).pages[0].get_contents().get_data()
        assert b"(My Book)" in first
        assert f"(Book {i} of 2)".encode() in first
    assert b"(Pages 7-20)" in PdfReader(res.outputs[1]).pages[0].get_contents().get_data()


def test_no_cover_label_without_blank_start(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 8)
    res = make_booklets([src])
    for page in PdfReader(res.outputs[0]).pages:
        assert b"Tj" not in page.get_contents().get_data()


def test_pdf_text_escaping():
    from bookletize.core import _pdf_text
    assert _pdf_text("a(b)\\c") == "(a\\(b\\)\\\\c)"


# --------------------------------------------------------------------------- #
# Physical check: fold the printed sheets and read the booklet
# --------------------------------------------------------------------------- #
# These tests do not use booklet_order(). They read what is actually drawn on
# each printed side of the output PDF, fold the sheets with the physical model
# in preview.fold_reading_order(), and compare the reading order with the
# pages that were asked for.
import itertools

from bookletize.preview import fold_reading_order, make_preview, reading_labels


def test_fold_model_by_hand():
    # one sheet: cover = front right, then back left, back right, front left
    assert fold_reading_order(2) == [(0, "R"), (1, "L"), (1, "R"), (0, "L")]
    # two nested sheets
    assert fold_reading_order(4) == [(0, "R"), (1, "L"), (2, "R"), (3, "L"),
                                     (3, "R"), (2, "L"), (1, "R"), (0, "L")]


def printed_slots(path):
    """For every printed side: {"L": label, "R": label} read from the drawing commands.
    label is "<page>" or "<page>L"/"<page>R" for split halves; missing = nothing drawn."""
    out = []
    for page in PdfReader(path).pages:
        xobjs = page["/Resources"]["/XObject"]
        half_w = float(page.mediabox.width) / 2
        slots = {}
        for line in page.get_contents().get_data().decode("latin-1").splitlines():
            tok = line.split()
            if "Do" not in tok or "re" not in tok:
                continue
            clip_x = float(tok[1])
            e = float(tok[tok.index("cm") - 2])
            name = tok[tok.index("Do") - 1]
            num = int(xobjs[name].get_object().get_data().decode().split()[-1])
            half = "L" if clip_x < half_w - 1 else "R"
            part = "R" if e < clip_x - 1 else ""   # right half of a split page is shifted left
            slots[half] = f"{num}{part}"
        out.append(slots)
    return out


def read_booklets(result):
    """Booklet pages in reading order, per booklet, from the printed sheets."""
    books = []
    cache = {}
    for info in result.booklets:
        sides = cache.setdefault(info.file, printed_slots(info.file))
        pages, first = [], info.first_side
        for size in info.group_sizes:
            for s, half in fold_reading_order(size // 2):
                pages.append(sides[first + s].get(half))
            first += size // 2
        books.append(pages)
    return books


def _expected(pieces):
    return [f"{p}" for p in pieces]


@pytest.mark.parametrize("n,blank,sig", [
    (n, blank, sig)
    for n, blank, sig in itertools.product([1, 2, 3, 4, 5, 7, 8, 9, 15, 16, 17, 33],
                                           [0, 1, 2, 3], [0, 4, 8, 12])
])
def test_folded_booklet_reads_in_order(tmp_path, n, blank, sig):
    src = make_pdf(tmp_path / "a.pdf", n)
    res = make_booklets([src], blank_start=blank, signature=sig, cover_label=False)
    pages = read_booklets(res)[0]
    assert pages[:blank] == [None] * blank                       # blank pages first
    content = [p for p in pages if p is not None]
    assert content == [str(i) for i in range(1, n + 1)]          # every page once, in order
    assert all(p is None for p in pages[blank + n:])             # padding only at the end


@pytest.mark.parametrize("ranges,blank", [
    (["1-3"], 0), (["1-3"], 1), (["2-5"], 1), (["1L-3R"], 1), (["1R-4L"], 1),
    (["1R-4L"], 0), (["2L-2R", "3R-5R"], 1), (["1-6"], 2), (["1L", "2R-3L"], 0),
])
def test_split_pages_read_in_order_and_face_each_other(tmp_path, ranges, blank):
    src = make_pdf(tmp_path / "a.pdf", 6, size=(800, 600))
    res = make_booklets([src], booklets=ranges if len(ranges) > 1 else [],
                        page_range=ranges[0] if len(ranges) == 1 else "",
                        landscape="split", blank_start=blank, cover_label=False)
    from bookletize.core import build_pieces
    reader = PdfReader(src)
    for spec, pages in zip(ranges, read_booklets(res)):
        want = [f"{p.page.page_number + 1}{'R' if p.part == 'R' else ''}"
                for p in build_pieces(reader, spec, "split")]
        assert [p for p in pages if p is not None] == want
        assert pages[:blank] == [None] * blank
        for i, p in enumerate(pages):
            page_no = i + 1                       # page 1 = cover (right-hand)
            if p is None:
                continue
            if p.endswith("R"):
                assert page_no % 2 == 1, f"right half {p} on left-hand page {page_no}"
            else:
                assert page_no % 2 == 0, f"left half {p} on right-hand page {page_no}"
                if i + 1 < len(pages) and pages[i + 1] is not None:
                    # its right half faces it whenever both are in this booklet
                    if f"{p}R" in want:
                        assert pages[i + 1] == f"{p}R"


def test_merged_booklets_fold_separately(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 20)
    res = make_booklets([src], booklets=["1-5", "6-13", "14-20"], merge=True, blank_start=1,
                        cover_label=False)
    books = read_booklets(res)
    assert [[p for p in b if p] for b in books] == [
        [str(i) for i in r] for r in (range(1, 6), range(6, 14), range(14, 21))]


def test_preview_matches_printed_sheets(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 6, size=(800, 600))
    res = make_booklets([src], booklets=["1-3", "4-6"], landscape="split", blank_start=1)
    labels = reading_labels(res)
    printed = read_booklets(res)
    for lab, pr in zip(labels, printed):
        assert [l.replace("p.", "").replace("L", "") for l in lab if l.startswith("p.")] == \
            [p for p in pr if p is not None]
    path = make_preview(res, str(tmp_path / "preview.pdf"))
    pages = PdfReader(path).pages
    # 2 booklets x (cover + spreads + back cover)
    assert len(pages) == sum(len(b) // 2 + 1 for b in printed)
    text = pages[1].get_contents().get_data()
    assert b"page 2" in text and b"p.1L" in text
