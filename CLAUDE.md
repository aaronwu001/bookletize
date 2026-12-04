# bookletize

Python package that rearranges PDF pages into foldable, saddle-stitched booklets.
Command line tool (`bookletize`) and tkinter desktop app (`bookletize-gui`).

## Layout

```
src/bookletize/
  core.py       page ordering + PDF placement; the only place with PDF logic
  cli.py        argparse front end -> core.make_booklets()
  gui.py        tkinter front end  -> core.make_booklets() (runs in a worker thread)
  __main__.py   python -m bookletize
tests/          pytest suite (builds tiny PDFs with pypdf; no fixtures on disk)
scripts/        PyInstaller entry points for the Windows .exe builds
docs/           screenshot, Traditional Chinese guide (使用說明.txt)
.github/workflows/
  ci.yml        tests on Linux / Windows / macOS, Python 3.9 / 3.12 / 3.13
  release.yml   on tag v*: wheel + sdist + Windows .exe -> GitHub Release; optional PyPI
```

## Commands

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q
bookletize --help
bookletize-gui            # needs python3-tk on Ubuntu: sudo apt install python3-tk
python -m build           # wheel + sdist into dist/
```

## Design notes

- Imposition: booklet of n pages (n % 4 == 0), sheet k front = (n-1-2k, 2k), back = (2k+1, n-2-2k).
- Pages are placed as Form XObjects with raw content bytes (never parsed); this keeps heavy PDFs fast
  and avoids pypdf 7's restriction on modifying pages not attached to a writer. Do not switch back to
  `merge_transformed_page` / `transfer_rotation_to_content`.
- `/Rotate`, `--trim` and auto-rotation are all handled inside `page_placement()`, never by modifying
  the source page. Each placement is clipped to its slot (`re W n`), which is what makes trim work.
- `landscape` mode (user's choice, `--landscape` / GUI menu): `rotate` (default) turns a page 90 degrees
  counter-clockwise when that makes it >5% larger (all-landscape PDF -> top-bound booklet, printer
  settings unchanged); `split` / `split-rl` cut pages wider than tall at their exact middle into two
  `Piece`s (L/R); `keep` shrinks. Split halves share one XObject (cache in `impose`).
- Trim always applies to the outer edges of the whole page; the split line is never trimmed.
- Range specs accept L/R half suffixes (`29R-41L`, `17L`), parsed by `parse_spec()` and turned into
  `Piece`s by `build_pieces()`; halves are only valid with split modes on landscape pages.
- Must work with pypdf 6 and 7. CI tests pypdf 6 on the ubuntu-24.04 / Python 3.9 job
  (ubuntu-latest has no Python 3.9).
- Printable annotations (highlights, comments, filled form fields) are drawn into the page XObject
  from their `/AP /N` streams, like a viewer printing; hidden or non-print annotations are skipped.
  Page `/Resources` may be shared between pages, so copy the cloned dict before adding to it.
- Dependency is `pypdf[crypto]` so AES-encrypted PDFs (owner password only) open; this also gets
  `cryptography` into the PyInstaller .exe. PDFs needing a user password raise `BookletError`.
- Bad input (unreadable, password, no pages, margin too large) raises `BookletError` from core;
  the CLI also turns `PyPdfError` / `OSError` into `error: ...` with exit code 2.
- Several booklets are written to separate files by default; `--merge` puts them in one file.
- Each booklet is padded to a multiple of 4 independently.
- `--margin` is in millimetres on the CLI and GUI; `core.make_booklets(margin=...)` takes points.
- User-facing text and docs: do not use a double dash as punctuation (CLI flags are fine).

- No side of a printed sheet may be completely empty: many printers "skip blank pages", which shifts
  every following side and scrambles the booklet. `impose()` prints the cover title (blank_start +
  cover_label) or BLANK_NOTE on such sides; tests assert no output page has empty contents.

- Split pages keep their original sides (`align_spreads()`): an L half always lands on a left-hand
  (even) booklet page and an R half on a right-hand (odd) page, adding blanks where needed.
- `preview.py` checks layout independently: it cuts the *printed output* sheets in half and orders
  them with `fold_reading_order()` (a physical model of short-edge duplex + folding), not with
  `booklet_order()`. Tests in `test_bookletize.py` do the same from the drawing commands, over many
  page counts / blank pages / signatures / split ranges. Keep new layout features covered there.

- `plan.py` (`bookletize-plan`, optional dependency PyMuPDF via the `plan` extra) analyses a PDF and
  proposes booklet cuts. Heuristics that matter and are covered by `tests/test_plan.py`:
  running headers/footers = rows at the same height on many pages whose text mostly repeats (digits
  masked); contents pages = >= 5 dotted leaders; layout two-up = two page numbers per landscape page,
  two-column = almost no text line crosses the middle; cuts only between whole pages except for
  two-up scans. Test PDFs there are built with PyMuPDF and must use non-repeating body text.

## Releasing

Repo: github.com/aaronwu001/bookletize (WSL has `gh` logged in as aaronwu001).

1. Bump `version` in both `pyproject.toml` and `src/bookletize/__init__.py`.
2. `git tag vX.Y.Z && git push origin vX.Y.Z`; the Release workflow attaches the wheel, sdist,
   `bookletize-gui.exe` and `bookletize.exe` to a GitHub Release.
3. Ask the owner to test the .exe on Windows.

PyPI publishing is not used (the owner decided against it); the `pypi` job stays off unless the
repo variable `PUBLISH_PYPI=true` is set.
