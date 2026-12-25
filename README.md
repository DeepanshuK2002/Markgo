<p align="center"><img src="assets/icons/app-256.png" width="112" alt="Markgo app icon"></p>

<h1 align="center">Markgo</h1>

<p align="center"><strong>Version 0.07</strong> - offline Windows desktop app for removing watermarks and
overlays from PDFs you own, with a before/after preview, batch queue and
optional OCR.</p>

![Markgo, dark theme](docs/gui_dark.png)

Markgo is built around a conservative **structural** engine: it understands how
a watermark is embedded in the PDF and removes exactly that object, leaving the
rest of the content stream, fonts, tables, hyperlinks and page geometry
untouched. It never rasterises the document and never modifies the original
file.

## Download & run

Two builds are published on the
[Releases page](https://github.com/DeepanshuK2002/Markgo/releases) (and the
[website](https://deepanshuk2002.github.io/Markgo/)):

- **`MarkgoSetup.exe`** — guided installer (recommended). Installs the app into
  `%LOCALAPPDATA%\Markgo`, adds Start Menu / desktop shortcuts and an entry in
  Windows Apps & Features. Because it installs an unpacked folder, Markgo
  **opens noticeably faster** than the single-file build and can be uninstalled
  cleanly with `MarkgoSetup.exe --uninstall`.
- **`Markgo.exe`** — portable single-file executable. Double-click it; Python,
  Qt and every other dependency are bundled, so there is nothing to install.

> Windows SmartScreen may warn about an unsigned application the first time.
> Choose **More info → Run anyway**.

## Features

- Custom title bar (logo, app name, current document), a framed drop target and
  a File / Pages / Status queue table
- Add up to **10 PDFs per import** by picker, drag & drop or the Add PDFs button
- Queue rows have a **⋯ menu**: Remove (red), Open in folder, Select. Selecting
  enables the header **select-all checkbox** and **delete-all** control
- Collapsible sidebar via the divider toggle; the toggle keeps a hover glow
- Before/after comparison slider with a draggable divider, "Before"/"After"
  chips, continuous scrolling, wheel/pinch zoom (starts at 50 %) and a page
  caption under every page (simple number or n/total, switchable in Settings)
- Settings menu with everything secondary: output folder, removal categories
  (headers and footers are separate), optional OCR text layer, preview mode
  and zoom
- **Appearance: Dark, Light or System (auto)** - auto follows the OS scheme and
  is the default
- **Check for updates**: a quiet release check at startup turns the menu
  entry green as "Update available: vX" when a newer release exists; clicking
  it opens a small popup with the release info and an Update button. There is
  also an **About** popup linking the repository and the creator's GitHub
  profile
- Batch processing with per-file status; one failure never stops the batch.
  When it finishes, the button becomes a green **Download PDFs** shortcut to the
  output folder
- Markdown + CSV processing report written next to the cleaned files
- Cleaned files land in **Documents/Markgo pdf** by default and are named
  `<original> Markgo.pdf`; a folder you pick yourself is remembered across
  launches until you change it
- Encrypted PDFs are detected and skipped with a clear message
- Fully offline: no cloud APIs, no subscriptions (the only network call is
  the release-version check for updates)

## Detected watermark types and processing methods

| Type | Detection | Method |
| --- | --- | --- |
| Tagged watermark layer | `/Artifact << /Subtype /Watermark >>` marked-content blocks | strip the block from the content stream |
| Decorative margin image | wide banner image drawn in the top/bottom margin, outside real content, confirmed with OpenCV pixel statistics | drop the image draw |
| Watermark annotation | `/Subtype /Watermark` annotation | delete the annotation |
| Full-page stamp | `/Stamp` annotation covering ≥ 25 % of the page | delete the annotation |
| Optional-content layer | OCG named like a watermark (`Watermark`, `DRAFT`, …) | strip the `/OC` marked-content block |
| Repeated text | same rotated / very large / light text on most pages | remove the text block that draws it |
| Page header | repeated text line in the top band of most pages | remove the header line's text blocks |
| Page footer | repeated text line in the bottom band of most pages (page numbers, …) | remove the footer line's text blocks |
| Hyperlink annotation | `/Link` annotation | delete the annotation (off by default) |
| Connected link text | text drawn inside a small hyperlink area | remove the text block (off by default) |
| Full-page background image | image covering the page, repeated | **reported only** - needs manual review |
| Copyright / ownership notice | text containing ©, "copyright", "all rights reserved" | **never removed** |

Unsupported watermark types are reported rather than faked.

## Integrity guarantees

- The source file is opened read-only; the engine refuses to write to it.
- Only complete watermark objects are removed - never by painting white
  rectangles over them.
- After each file the output is verified: same page count and page sizes, and
  the extracted text must be an ordered subset of the original text (nothing
  added, nothing reordered).
- Metadata (producer, dates, …) is preserved.
- Large files are processed page by page with streaming libraries, so memory
  stays bounded.

## Run from source

```powershell
pip install -r requirements.txt
python app.py
```

Tests:

```powershell
pytest tests
```

## Web version (optional)

The website can offer a browser version backed by the same engine. The API
lives in `web/server.py` and the guided page in `docs/web.html` (upload →
progress → before/after preview → download). It is a small FastAPI service you
host yourself - see `web/README.md` for the one-command local run and the
deployment steps. Without a deployed API the page stays in its "API not
reachable" state.

## Build the standalone executable

Fast start-up (folder build):

```powershell
pyinstaller pdf_cleaner.spec
```

Portable single file for releases:

```powershell
pyinstaller markgo_release.spec --distpath release_dist
```

The result is `release_dist/Markgo.exe` - one file that runs on any Windows
machine without Python installed.

## Design

The interface follows Vercel's Geist design language: a monochrome palette,
Geist Sans and Geist Mono typography, restrained radii, 1 px hairlines and
ample whitespace, with `#EB5B00` used sparingly as the accent. The dark theme
uses an Apple-style dark palette; both themes come from the same token set in
`pdfcleaner/gui/theme.py`. The two 3D buttons (Add PDFs, Clean PDFs) are the
expressive exceptions.

## Project layout

```
app.py                     entry point
pdfcleaner/
  core/
    stream.py              content-stream parsing helpers
    analysis.py            structural detection -> per-page plans
    engine.py              executes plans, saves and verifies
    imageutil.py           OpenCV banner heuristics
    preview.py             page rendering for the GUI
    ocr.py                 optional OCRmyPDF wrapper
    batch.py               queue processing + report
    models.py              shared data classes
  gui/
    main_window.py         window, workers, title bar and settings menu
    widgets.py             drop zone, queue table, preview, 3D buttons
    theme.py               design tokens, palettes and stylesheet
assets/
  fonts/                   Geist Sans / Geist Mono (SIL Open Font License)
  icons/                   app logo, window controls, check and trash icons
tests/test_engine.py       engine tests on real and synthetic PDFs
web/server.py              optional FastAPI service for the web version
web/README.md              how to run and deploy the web API
pdf_cleaner.spec           PyInstaller folder build
markgo_release.spec        PyInstaller single-file release build
```

## Limitations

- Scanned PDFs whose only content is a page image are not touched (removing the
  image would remove the document).
- Copyright and ownership markings are intentionally preserved.
- OCR needs OCRmyPDF, Tesseract and Ghostscript installed separately.
