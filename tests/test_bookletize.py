import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from bookletize import BookletError, booklet_order, make_booklets, parse_ranges
from bookletize.core import split_signatures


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


def test_split_landscape_pages(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 2, size=(792, 612))
    res = make_booklets([src], landscape="split")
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
    res = make_booklets([src], booklets=["1L-3L", "3R-6R"], landscape="split", blank_start=1)
    assert [b.pages for b in res.booklets] == [5, 7]
    assert [b.sheets for b in res.booklets] == [2, 2]
