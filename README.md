# bookletize

[![CI](https://github.com/aaronwu001/bookletize/actions/workflows/ci.yml/badge.svg)](https://github.com/aaronwu001/bookletize/actions/workflows/ci.yml)

Turn any PDF (or just the chapters you need) into a **foldable booklet**.
Print double-sided, fold the stack in half, staple along the fold, and you get a small book that reads in the right order.

```
Original PDF                    Printed sheet (front)
┌───┐┌───┐┌───┐┌───┐           ┌─────────┬─────────┐
│ 1 ││ 2 ││ 3 ││ 4 │   ──►     │    4    │    1    │   fold here
└───┘└───┘└───┘└───┘           └─────────┴─────────┘        │
                                                            ▼
                               Printed sheet (back)       a booklet
                               ┌─────────┬─────────┐      that reads
                               │    2    │    3    │      1, 2, 3, 4
                               └─────────┴─────────┘
```

What a printed booklet looks like ([MP4 version](docs/demo.mp4)):

<img src="docs/demo.gif" alt="Flipping through a printed and stapled booklet" width="280">

## Features

- **Page ranges**: print only the pages you need, including non-contiguous ranges (`41-51,102-114,332`).
- **Multiple booklets in one run**: each chapter (or group of chapters) becomes its own booklet, so you never fold a booklet that starts in the middle of a sheet.
- **Automatic padding**: each booklet is padded with blank pages to a multiple of 4, independently of the others.
- **Signatures** for thick booklets: split a long booklet into smaller stacks that fold flat.
- **Fast on heavy PDFs**: pages are placed as Form XObjects, so page content is never parsed or rewritten.
- **Landscape pages**: you choose whether to turn them 90 degrees, split them into two pages (for 2-up scans), or keep them as they are.
- **Trim** blank page margins before scaling, so the text prints larger.
- Handles rotated pages, mixed page sizes, A4 / Letter / A3 paper.
- **Command line and desktop app**: use `bookletize` in a terminal, or `bookletize-gui` for a simple window.
- **Optional planner for long books** (`bookletize-plan`): reads a PDF, finds its layout, chapters and margins, and proposes where to cut it into booklets.
- One dependency (`pypdf`, version 6 or 7). The GUI uses tkinter, which ships with Python. The optional planner also needs PyMuPDF.

## Installation

### Windows, no Python needed

Download `bookletize-gui.exe` from the [Releases](https://github.com/aaronwu001/bookletize/releases) page and double-click it.
Python and all dependencies are bundled inside, so nothing else needs to be installed.
The optional planner (`bookletize-plan`) is not included in the `.exe`; install it with pip, see below.

- The `.exe` is not code-signed, so Windows SmartScreen may show "Windows protected your PC" the first time.
  Click **More info**, then **Run anyway**. Some antivirus programs also flag PyInstaller builds by mistake.
- It takes a few seconds to open, because the bundled Python is unpacked on every start.
- The `.exe` is Windows only. On macOS and Linux, install with pip (below).

### With pip

Requires Python 3.9+.

```bash
pip install git+https://github.com/aaronwu001/bookletize.git
```

On Windows, if `pip` is not found:

```powershell
python -m pip install git+https://github.com/aaronwu001/bookletize.git
```

This installs two commands:

| Command | What it does |
|---|---|
| `bookletize` | Command line tool |
| `bookletize-gui` | Desktop window |

**Optional: the planner for long books.** `bookletize-plan` is not installed by default, because it needs an extra package, [PyMuPDF](https://pymupdf.readthedocs.io/). Everything else works without it. To install bookletize together with the planner:

```bash
pip install "bookletize[plan] @ git+https://github.com/aaronwu001/bookletize.git"
```

If bookletize is already installed, `pip install pymupdf` is enough. Without PyMuPDF, `bookletize-plan` stops with a message saying what to install.

If the commands are not found after installing, use `python -m bookletize`, `python -m bookletize.gui` and `python -m bookletize.plan` instead.

## Desktop app

```bash
bookletize-gui
```

![bookletize-gui](docs/screenshot.png)

1. Click **Browse...** and choose a PDF.
2. In **Booklets**, write one booklet per line, for example:
   ```
   262-269, 273-287, 291-312
   315-329, 333-342, 345-364
   ```
   Leave it empty to make the whole PDF into one booklet.
3. Click **Make booklet**. The summary appears at the bottom; **Open folder** shows the result.

## Command line

### One booklet

```bash
bookletize book.pdf                  # whole PDF
bookletize book.pdf -r 5-40          # pages 5 to 40 only
bookletize book.pdf -r 1-3,10-20     # several ranges joined into one booklet
bookletize book.pdf -o my_book.pdf   # custom output name
```

The default output name is `<input>_booklet.pdf`.

### Several booklets (one per chapter)

Use one `-c` per booklet:

```bash
bookletize book.pdf -c 1-12 -c 13-30 -c 31-45
```

To put several non-contiguous ranges into the **same** booklet, separate them with commas inside one `-c`, and wrap it in quotes (required in PowerShell):

```bash
bookletize ostep.pdf -c "262-269,273-287,291-312" -c "315-329,333-342,345-364"
```

This produces two booklets, each containing three ranges.

File names with spaces also need quotes:

```bash
bookletize "Think Faster, Talk Smarter.pdf" -r 92-110
```

You can also pass several PDF files; each file becomes its own booklet:

```bash
bookletize ch1.pdf ch2.pdf ch3.pdf
```

**Output files**

- By default, each booklet is written to its own file:
  `book_booklet_book1.pdf`, `book_booklet_book2.pdf`, ...
- Add `--merge` to put every booklet into one PDF so you can print everything at once:

  ```bash
  bookletize book.pdf -c 1-12 -c 13-30 -c 31-45 --merge
  ```

  Every booklet still starts on a fresh sheet of paper and is padded separately.
  Use the **Location** column of the summary to split the printed stack.

### Summary output

After each run, a summary table is printed:

```
#  Source pages               Pages  Blank  Sheets  Location
-  -------------------------  -----  -----  ------  -----------------------
1  262-269, 273-287, 291-312     45     +3      12  ostep_booklet_book1.pdf
2  315-329, 333-342, 345-364     45     +3      12  ostep_booklet_book2.pdf

Total   2 booklet(s), 24 sheet(s) of paper
Output  ostep_booklet_book1.pdf
Output  ostep_booklet_book2.pdf
Print   double-sided, FLIP ON SHORT EDGE, actual size (100%)
```

| Column | Meaning |
|---|---|
| Source pages | Pages of the original PDF used in this booklet |
| Pages | Number of content pages |
| Blank | Blank pages added to reach a multiple of 4 |
| Sheets | Sheets of paper this booklet uses |
| Stacks | Number of signatures (shown only with `-s`) |
| Location | Output file name, or the sheet numbers inside the merged file when using `--merge` |

## Options

| Option | Description |
|---|---|
| `-r RANGE` | Pages for a single booklet, e.g. `5-40` or `1-3,10-20` |
| `-c RANGE` | Pages for one booklet; repeat for each booklet. Cannot be combined with `-r` |
| `--merge` | Write all booklets into one PDF (default: one PDF per booklet) |
| `--preview` | Also write `<output>_preview.pdf`: every booklet as it reads after printing and folding, each page labelled with its source page. See [Check before printing](#check-before-printing) |
| `--no-keep-spreads` | With `--landscape split`: do not add blank pages to keep split halves on their original side |
| `-s N` | Signatures: split each booklet into stacks of N pages (N must be a multiple of 4) |
| `--blank-start N` | Insert N blank pages at the front of each booklet |
| `--no-cover-label` | Leave the blank cover empty (by default it shows the file name, booklet number and page range) |
| `-o FILE` | Output file name |
| `--paper` | `a4` (default), `letter`, or `a3` |
| `--margin MM` | Margin around each page, in millimetres |
| `--trim MM` | Cut blank margins from every source page before scaling: one value for all sides, or `left,right,top,bottom` (millimetres) |
| `--landscape MODE` | What to do with pages wider than tall: `rotate` (default), `split`, `split-rl`, or `keep`. See the FAQ |
| `-V` | Show the version |

**Range syntax**

| Example | Meaning |
|---|---|
| `5-40` | Pages 5 to 40 |
| `7` | Page 7 only |
| `10-` | Page 10 to the end |
| `1-3,7` | Pages 1 to 3, plus page 7 |
| `29R-41L` | With `--landscape split`: from the right half of page 29 to the left half of page 41 |
| `17L` | With `--landscape split`: only the left half of page 17 |

## Plan a long book automatically

*Optional: needs PyMuPDF, see [Installation](#with-pip).*

`bookletize-plan` reads a PDF and works out how to print it, then prints a report and a ready-to-run command. It is a rule-based program (no AI, works offline): it reads the size, font and position of every line of text. Unusual layouts can fool it, so always check the preview.

```bash
bookletize-plan book.pdf
bookletize-plan book.pdf --first 17 --sheets 10      # skip front matter, about 10 sheets per booklet
```

It works out:

- **Layout**: normal portrait pages, wide single pages (rotate), one page set in two columns, or two book pages side by side on one PDF page (a 2-up scan, split it). The evidence is printed so you can disagree with `--mode`.
- **Trim**: how much blank margin can be cut, from the ink on sampled pages (2 mm kept as safety).
- **Structure**: where parts and chapters start. Running headers and footers are recognised by sitting at the same height on many pages with repeating text, and contents pages by their dotted leaders, so neither is mistaken for a chapter.
- **Page numbers**: how printed page numbers relate to PDF pages.
- **Cuts**: booklets of a comfortable size (7 to 12 sheets by default) that start where chapters start, never in the middle of a part, and always between whole pages. For 2-up scans the cut can fall between the two book pages of a PDF page.

Always look at the preview it asks for (`--preview`) before printing. `--json plan.json` saves the whole analysis.

## Check before printing

Add `--preview` (or keep **Also make a preview PDF** ticked in the desktop app):

```bash
bookletize book.pdf -c 1-12 -c 13-30 --blank-start 1 --preview
```

`book_booklet_preview.pdf` shows each booklet the way you will see it after printing and folding: the front cover, then every open spread (pages 2-3, 4-5, ...), then the back cover. Under each page is its booklet page number and where it comes from (`p.34L` = left half of PDF page 34, `blank`, `cover`).

The preview is not drawn from the intended page order. It cuts the actual printed sheets of the output PDF in half and folds them with a model of double-sided printing, so a wrong layout would show up as wrong pages in the preview.

## Printing

1. Print **double-sided**.
2. Choose **Flip on short edge**.
3. Set scaling to **Actual size / 100%** (not "Fit").

Then keep the sheets in order, fold the whole stack in half, and staple along the fold (saddle stitch).

## How it works

A sheet folded in half holds 4 pages, so each booklet is first padded to `n` pages, where `n` is a multiple of 4.

For sheet `k` (0-based), the pages are placed as follows (0-based page indices):

| Side | Left | Right |
|---|---|---|
| Front | `n-1-2k` | `2k` |
| Back | `2k+1` | `n-2-2k` |

Example with 8 pages (1-based):

| Sheet | Front | Back |
|---|---|---|
| 1 | 8, 1 | 2, 7 |
| 2 | 6, 3 | 4, 5 |

Each source page is wrapped as a PDF Form XObject and drawn onto a landscape sheet with a single transformation matrix (undo any `/Rotate`, trim, turn 90 degrees if that fits better, scale, center), inside a clipping rectangle.
Because the page's drawing commands are copied as raw bytes instead of being parsed, the speed does not depend on how complex the pages are.

## FAQ

**Why are there blank pages?**
A folded sheet holds 4 pages, so each booklet is padded to a multiple of 4. Blank pages are added at the end of each booklet.

**The booklet is too thick to fold.**
Above roughly 10 sheets (40 pages), a single fold gets bulky and the inner pages stick out.
Either split at a chapter boundary with several `-c` options, or use signatures:

```bash
bookletize book.pdf -s 16
```

Note that `-s` splits by page count, so it may cut in the middle of a chapter. Splitting with `-c` lets you choose where the cut happens.

**My PDF has landscape pages.**
Each slot on the sheet is a portrait half page, so a landscape page left as it is shrinks to about half size.
Pick what fits your PDF with `--landscape` (or the **Landscape pages** menu in the desktop app). Only pages wider than tall are affected; portrait pages are left alone.

| Mode | Use it for | Result |
|---|---|---|
| `rotate` (default) | Real landscape pages: slides, wide tables, one page laid out in two columns | Page turned 90 degrees to fill the slot. Read the booklet sideways, like a calendar that flips upward |
| `split` | Scans or exports with **two book pages side by side** on each PDF page | Each PDF page is cut at its middle into a left and a right page, each printed as a normal page |
| `split-rl` | Same, for right-to-left books (e.g. traditional Chinese or Japanese) | Right half comes first |
| `keep` | You want every page upright | Page shrunk to fit |

```bash
bookletize scan.pdf --landscape split
bookletize scan.pdf --landscape split --trim 10      # trim the outer edges of the spread first
```

With a split mode you can start or end a booklet in the middle of a page by adding `L` or `R` to the page number, so long books can be cut into booklets at column or chapter boundaries:

```bash
bookletize book.pdf --landscape split --blank-start 1 -c 17L-29R -c 30L-43L -c 43R-54L
```

**Split pages stay as spreads.** With `--landscape split`, the left half of a page is always printed on a left-hand page of the booklet and the right half on the right-hand page facing it, so opening the booklet shows the original page. Where a range would put a half on the wrong side (for example a booklet that starts with a right half), a blank page is added. Use `--no-keep-spreads` to turn this off. For the cleanest booklets, start and end each booklet on whole pages (`-c 34-48`) and use `--blank-start 1`.

When splitting, the cut is always at the exact middle of the page. Anything that crosses the middle (a centered page number, a footnote spanning both columns) is cut in two, so `split` is only right when the two halves really are separate pages.
`--trim` removes the outer edges of the whole page; the middle is never trimmed.

The summary shows how many pages were turned (**Rotated**) and the page count after splitting (**Pages**).

**The text is too small.**
Most PDFs have wide blank margins. Trim them before scaling:

```bash
bookletize notes.pdf --trim 15                 # 15 mm from every side
bookletize notes.pdf --trim 20,20,12,13        # left, right, top, bottom
```

Trim only the blank area: anything inside the trimmed margin (page numbers, headers) is cut off.

**I want a blank cover.**

```bash
bookletize book.pdf --blank-start 1
```

The blank cover shows the file name, the booklet number (e.g. "Book 2 of 17") and the page range, so a stack of booklets is easy to sort. Add `--no-cover-label` to leave it empty.

**The printed pages are in the wrong order.**
The printer is probably set to "Flip on long edge". Switch to **Flip on short edge** and print again.

**The first sheet is fine, but the rest are shifted, mirrored or upside down.**
The printer skipped a blank page. Many printers have a "Skip blank pages" option, and one skipped side moves every following side onto the wrong sheet.
Since version 1.2.1, bookletize never produces a completely empty side: a side with nothing on it gets a short "This page is intentionally left blank" note, and a blank cover gets a title. If you still see this with another PDF, turn off "Skip blank pages" in the printer settings.

## Use it from Python

```python
from bookletize import make_booklets, format_summary

result = make_booklets(["ostep.pdf"], booklets=["262-269,273-287", "315-329"])
print(format_summary(result))
```

## Development

```bash
git clone https://github.com/aaronwu001/bookletize.git
cd bookletize
pip install -e ".[dev]"
pytest
```

Project layout:

```
src/bookletize/
  core.py      page ordering and PDF placement (shared logic)
  cli.py       command line interface
  gui.py       tkinter desktop window
  preview.py   preview after folding (physical model of duplex printing)
  plan.py      optional planner, bookletize-plan (needs PyMuPDF)
tests/         pytest suite
scripts/       PyInstaller entry points for the Windows .exe
```

Releases: push a tag like `v1.0.0`; GitHub Actions builds the wheel and the Windows `.exe` files and attaches them to a GitHub Release.

## License

MIT, see [LICENSE](LICENSE).

The optional planner uses PyMuPDF, which is licensed separately under the AGPL (or a commercial license from Artifex). It is not installed unless you ask for the `plan` extra, and bookletize itself does not include any of its code.
