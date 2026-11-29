# md-converters – documents to Markdown

**English** · [Русский](#русский)

[![npm](https://img.shields.io/npm/v/md-converters.svg)](https://www.npmjs.com/package/md-converters)
[![CI](https://github.com/pikov-vitaliy/md-converters/actions/workflows/ci.yml/badge.svg)](https://github.com/pikov-vitaliy/md-converters/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## English

A local converter from documents to Markdown: PDF, Word, Excel, PowerPoint,
HTML and web pages, CSV, JSON, XML, EPUB, Outlook emails, Jupyter notebooks,
and archives containing them. Conversion runs on your computer. Markdown is
easy to hand to language models, keep in a knowledge base (Obsidian, LightRAG
and other RAG systems) and store in git.

You can drag files into a browser window or run a command in the terminal.

![md-converters: window in the light theme](docs/screenshots/gui-light.png)

## Install in two commands

All you need is [Node.js](https://nodejs.org/) 18 or later. You don't have to
install Python. On first run, the package sets up Python 3.14 and the
libraries on its own.

On Windows, Node.js installs with one PowerShell command:

```powershell
winget install OpenJS.NodeJS.LTS
```

If Windows asks for permission to make changes, answer Yes. After the
installation, close the terminal window and open a new one, or the `node` and
`npm` commands won't be found. To check, run `node -v`. If winget is disabled
on your computer, download the LTS installer from
[nodejs.org](https://nodejs.org/) and run it with the default settings.

```powershell
npm install -g md-converters
md-converters
```

Without arguments, `md-converters` opens a window in the browser. Drag in your
documents, look at the result and download the `.md`. To run it without
installing, use `npx md-converters`.

With files as arguments, the program works like the `tomd` command:

```powershell
md-converters report.pdf
md-converters documents\*.docx -o output
md-converters --help
```

The result is shown right away, with tables and formatting:

![Conversion result preview](docs/screenshots/gui-result.png)

The ☾ button in the top right corner turns on the dark theme. By default, the
window is dark in the evening and at night (from 20:00 to 07:00) and light
during the day.

![md-converters: window in the dark theme](docs/screenshots/gui-dark.png)

**Language.** The window and the command messages are in English by
default, and Russian is available everywhere. In the window, click RU
next to the theme button (EN switches back); the browser remembers
the choice. For the commands, add `--lang ru` (`--lang en` switches
back). For example, `tomd report.pdf --lang ru` prints messages in
Russian, and `md-converters --lang ru` opens the window in Russian
unless a language was already picked with the RU/EN button (the saved
choice wins). To make Russian the default for the commands, the window
and the installer, set the `MD_CONVERTERS_LANG=ru` environment variable
(in PowerShell: `setx MD_CONVERTERS_LANG ru`, then open a new terminal
window). The installer also takes `-Lang ru`, which switches its
messages and the File Explorer menu items to Russian:
`pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Lang ru`. The menu
items then convert with Russian messages (an `MD_CONVERTERS_LANG` you
set yourself still decides), and the desktop shortcut starts the window
with `--lang ru`.

## What it does

| Type | Formats |
|-----|---------|
| Documents | PDF, Word `.docx`, Excel `.xlsx`, PowerPoint `.pptx` |
| Web and data | HTML, web page by URL, CSV, JSON, XML, RSS, EPUB |
| Other | Outlook `.msg`, Jupyter `.ipynb`, images (EXIF metadata, if [ExifTool](https://exiftool.org/) is installed; its path can be set with the `EXIFTOOL_PATH` variable) |
| Archives | in the browser window: `.zip`, `.7z`, `.tar`. Without an output folder, you get a `.zip` with all the `.md` files; with one, the `.md` files go into it. On the command line, a `.zip` becomes a single `.md` |

- **PDF.**
  - Tables are extracted from the ruling lines on the page.
  - Headers, footers and page numbers are removed.
  - Broken Cyrillic is repaired, whether the cause is a damaged font table
    (fixed using the glyph outlines of the embedded font, if that font is
    installed on the system) or a typical encoding shift.
  - For scans without a text layer, the program tells you that text
    recognition (OCR) is needed.
- **Word, Excel, PowerPoint** go through
  [MarkItDown](https://github.com/microsoft/markitdown) from Microsoft;
  Excel text cells ("00123", "NA") stay text.
- **Security.** Links to internal network addresses are not fetched by
  default; dangerous HTML in the result is neutralized, and code samples are
  kept.
- **Metadata.** Every `.md` starts with the source, the date and the tool; on
  a repeat run, files that are already converted are skipped.

## Author

Vitaly Pikov – [pikov.expert](https://pikov.expert).
Source code – [github.com/pikov-vitaliy/md-converters](https://github.com/pikov-vitaliy/md-converters).

© 2026 Vitaly Pikov. Released under the [MIT License](LICENSE).

---

## npm installation in detail

The first run takes a few minutes while the package prepares its environment
(about 300 MB) in `%LOCALAPPDATA%\md-converters` (Linux and macOS:
`~/.local/share/md-converters`). If [uv](https://docs.astral.sh/uv/) or
Python 3.14 is already on the system, the package uses it. Otherwise it
installs uv into the same folder with the official installer, leaves PATH
unchanged, and uv downloads Python 3.14. Libraries are installed with the
exact versions and hashes from `uv.lock`. On a corporate network with a
proxy, set `HTTPS_PROXY`.

- `md-converters --where` shows where the environment is;
- `md-converters --reinstall` rebuilds the environment;
- to remove everything, run `npm uninstall -g md-converters` and delete the
  folder that `--where` shows.

Installing without npm (the `tomd`, `pdf2md` and `html2md` commands and the
File Explorer menu items) is covered below. `pdf2md` and `html2md` are `tomd`
with a format filter. By default, the result is saved next to the source
under the same name with the `.md` extension (or in a separate folder with
the `-o` flag). If names clash (`report.docx` and `report.pdf` side by side),
a `(2)` suffix is added.

---

## Folder contents

```
md-converters\
├─ convert_to_md.py        – main script (all the logic)
├─ install.ps1             – installer (dependencies + commands + Send To)
├─ pyproject.toml          – for installing with pip (cross-platform)
├─ uv.lock                 – dependency lockfile for development/CI
├─ convert.ico             – icon for the context menu items
├─ icon-source.png         – icon source for tools\make_icon.py
├─ tools\                  – supporting SCA/license checks
├─ README.md              – this guide
├─ LICENSE                – MIT
├─ .github\workflows\     – CI (GitHub Actions, smoke test)
└─ examples\
   ├─ sample-report.html  – sample input report
   └─ sample-report.md    – what it looks like after conversion
```

---

## Quick start (Windows)

1. Open **PowerShell** in this folder (in File Explorer: right-click an empty
   spot inside the folder → "Open in Terminal").
2. Run the installer:

   ```powershell
   pwsh -ExecutionPolicy Bypass -File .\install.ps1
   ```

3. Open a new PowerShell window (so the commands are picked up).
4. Check it:

   ```powershell
   tomd .\examples\sample-report.html
   ```

That's it: `sample-report.md` appears next to the source file.

---

## Usage

| Command | What it does |
|---------|------------|
| `tomd` | asks for a file, folder, glob or URL |
| `tomd report.docx` | one file (the extension can be omitted) |
| `tomd a.pdf b.xlsx c.html` | several files of any format |
| `tomd *` | all supported documents in the current folder |
| `tomd C:\reports` | all documents in the given folder |
| `tomd C:\reports -r` | the same, plus all subfolders |
| `tomd *.pdf -f` | overwrite existing `.md` files |
| `tomd C:\reports -r -o C:\vault` | put the results into one folder (a knowledge base) |
| `tomd C:\reports -r -o C:\vault --mirror` | keep the subfolder structure in `C:\vault` |
| `tomd https://site/page` | convert a web page by URL |
| `tomd https://site/page --url-timeout 10 --max-url-mb 20` | URL with limits |
| `tomd http://127.0.0.1:8000 --allow-private-url` | allow a local URL explicitly |
| `tomd folder --only docx,xlsx` | take only Word and Excel files |
| `tomd report.pdf --pdf-tables off` | no table extraction from PDF |
| `tomd report.docx --keep-images` | keep images as base64 |
| `tomd report.html --unsafe-raw-markdown` | don't sanitize dangerous links/HTML |
| `tomd report.pdf --max-input-mb 200 --conversion-timeout 300` | file limits |
| `tomd report.pdf --no-sandbox` | no separate worker process |
| `tomd report.html --no-frontmatter` | no YAML header |
| `tomd --version` | show the tool version |
| `tomd --help` | full help |

```text
PS C:\reports> tomd *
Converting vulnerability-report.html ...
Done: C:\reports\vulnerability-report.md
Converting assessment.docx ...
Done: C:\reports\assessment.md
Converting register.xlsx ...
Done: C:\reports\register.md
Total: converted 3 of 3.
```

`pdf2md` and `html2md` work the same way, but with a glob or a folder they
take only their own format: `pdf2md *` converts all PDFs in the folder,
`html2md C:\site -r` only HTML.

### Right-click in File Explorer (no terminal)

By default, the `install.ps1` installer asks after installation whether to
add context menu items. Adding them changes system state, so we don't create
them without your explicit consent. If you answer "Y", File Explorer gets
these items:

- **Send to → "Convert to Markdown"** (right-click → Send to).
- **Open with → "Convert to Markdown"** (right-click → Open with); in
  Windows 11 22H2+ it sits next to WinRAR / VS Code / Notepad++.
- **Show more options → "Convert to Markdown"** in Windows 11; in Windows 10
  the item shows up right away in the context menu.

All entries go to `HKCU\Software\Classes\...`, need no admin rights and apply
only to the current user. Reinstalling is idempotent: with `-NoMenu` it
removes the entries, and with `-Menu` it restores them.

#### Install modes

```powershell
# Default (no flags): asks interactively after installation.
pwsh -ExecutionPolicy Bypass -File .\install.ps1

# Add the context menu items right away (no prompt):
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Menu

# Install only the commands, remove previously added context menu items and
# do not create new ones (CI / minimal):
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -NoMenu
```

---

## Web GUI (optional)

If you prefer a graphical interface to the console, there is a local web GUI
built on FastAPI, with a drag-and-drop area, settings, and a Markdown preview
with highlighted tables and code.

### Installation

```bash
pip install ".[gui]"
```

Or use `install.ps1`, which creates an "MD Converter" shortcut on the desktop
automatically if fastapi is already installed.

### Launch

```bash
tomd-gui          # starts the server and opens the browser
```

Double-click the "MD Converter" shortcut to open the interface in the browser
(no console window). When you close the tab, the server shuts down on its own
after about a minute.

A full guide to every button and checkbox is in
[`docs/gui-guide.md`](docs/gui-guide.md). In the interface itself, hover over
any item to see a tooltip.

### Features

- **Drag and drop** files or enter a URL
- **From disk (in place)**: the "Choose files" / "Choose folder" buttons
  open the native OS dialog and write the `.md` next to the source (a folder
  is processed recursively). This way you can convert a folder in place from
  the GUI itself, without typing paths by hand.
- **Folder → ZIP**: pick a whole folder in the browser and get a single
  archive of `.md` files with the subfolder structure kept.
- **Archives**: an uploaded archive (`.zip`, `.7z`, `.tar`/`.tar.gz`/
  `.tar.bz2`/`.tar.xz`) is unpacked, and each file inside is converted
  separately. You get one `.zip` of `.md` files (with the structure kept)
  instead of all the contents merged into one file. RAR is not supported (it
  needs an external proprietary unpacker).
- Settings: front matter, overwrite, images, PDF tables, formats; a
  **"Skip SSL verification"** checkbox (off by default; meant for internal
  HTTPS sites with a self-signed certificate; it removes MITM protection, so
  turn it on only for trusted hosts).
- Markdown **preview** (marked.js + DOMPurify for XSS protection); the YAML
  header goes into a collapsible block.
- Results are shown as cards: the file name spans the full width, with the
  buttons and the path under it (a long name is not cut off); click the path
  to copy it. Download files one by one or everything as an archive.
- Settings are kept between runs (localStorage)
- The server listens only on `127.0.0.1` and checks Host and Origin (CSRF)

> You can also batch-convert a folder in place without the GUI:
> right-click the folder in File Explorer → "Convert folder to
> Markdown" (after `install.ps1`), or run `tomd "C:\folder" -r` in the console.

---

## What you get (sample output for `examples\sample-report.html`)

The sample report is in Russian, so the output is in Russian too.

```markdown
---
title: "Пример отчёта об уязвимостях — demo-project"
source: "sample-report.html"
source_name: "sample-report.html"
source_path: "examples\\sample-report.html"
source_id: "path:..."
converted: 2026-06-10
generator: tomd 2.1.0 (MarkItDown)
---

# Отчёт об уязвимостях — demo-project

## Находки

| Пакет | Уровень | Описание | Исправление |
| --- | --- | --- | --- |
| left-pad | критический | Удалённое выполнение кода | обновить до 1.3.0 |
```

---

## Built-in safeguards and conveniences

### 1. Overwrite protection

If a source already has a `.md` next to it, the tool skips the source instead
of silently overwriting the `.md`:

```text
[skip] report.md already exists (use -f / --force to overwrite)
Total: converted 0 of 2, skipped 2.
```

This way, edits you made to the `.md` by hand are not lost. To overwrite, use
`-f` / `--force`. In interactive mode, the tool asks once for the whole batch:

```text
2 file(s) already have a .md. Overwrite? (y = yes / Enter = skip):
```

### 2. Skipping build and tool folders with `-r`

With recursion (`-r`), the tool skips folders that usually hold hundreds of
unneeded files: `node_modules`, `.git`, `.next`, `dist`, `build`, `venv`,
`.venv`, `__pycache__`, `.idea` and so on.

### 3. Output folder `-o`

`-o C:\vault` puts all `.md` files into one folder instead of next to their
sources. This makes it easy to convert a tree of reports straight into a
knowledge base or an Obsidian vault.

When result names clash, a `(2)`, `(3)` suffix is added. This also works
without `-o`: `report.docx` and `report.pdf` in the same folder give
`report.md` and `report (2).md` instead of overwriting each other.

If the original folder structure matters, add `--mirror` (or
`--preserve-tree`):

```powershell
tomd C:\students -r -o C:\vault --mirror
```

Then `C:\students\ivanov\coursework.docx` goes to
`C:\vault\ivanov\coursework.md`, and `C:\students\petrov\coursework.docx` to
`C:\vault\petrov\coursework.md`. This works better for batches of reports,
coursework and project folders where documents with the same name sit in
different folders.

### 4. Encoding auto-detection (HTML)

If a tool produced HTML in `windows-1251` without a correct `<meta charset>`,
the encoding is detected automatically, so Cyrillic text does not turn into
mojibake:

```text
Done: C:\reports\gost-report.md (re-encoded from cp1251)
```

For HTML fetched by URL, the encoding from the `Content-Type` header
(`charset=windows-1251`) is taken into account too. Under the HTML standard,
it takes precedence over `<meta>` but yields to a BOM.

### 5. Collapsing embedded images

Word and HTML often embed images right in the document as huge base64 strings.
By default they are replaced with a compact `![...]()` placeholder so the `.md`
stays readable. Images are not extracted from PowerPoint at all. Instead,
MarkItDown writes a link to a file that doesn't exist (`![](Picture5.jpg)`),
and viewers show an `EntryNotFound` / `ENOENT` error in its place. Such stub
links are collapsed into the placeholder too. To keep things as they were,
use `--keep-images`.

Invisible control characters are removed from the text along the way. For
example, a line break inside a PowerPoint paragraph (vertical tab), which
would show up as a little box in the `.md`, is replaced with a regular space.

### 6. YAML front matter

Each `.md` starts with a block giving the source and the date, which is handy
in a knowledge base or Obsidian:

```yaml
---
title: "Document title"
source: "source-file-name.docx"
source_name: "source-file-name.docx"
source_path: "path\\to\\source-file-name.docx"
source_id: "path:short-source-hash"
converted: 2026-06-10
generator: tomd 2.1.0 (MarkItDown)
---
```

`title` comes from the document title (if there is one), `source_id` helps
match same-named files from different folders on later runs with `-o`, and
`generator` shows which command produced the file. To turn the block off, use
`--no-frontmatter`. Without the header, there is nothing to match on. An
existing `.md` without a header is treated as the result for the source with
the same name, so a repeat run skips it and `-f` overwrites it (a `.md` whose
header names a different source is still left alone).

### 7. Safe Markdown cleanup

By default, the tool neutralizes dangerous links and raw HTML that may have
made it from the source HTML or document into the Markdown: `javascript:`,
`vbscript:`, `file:`, dangerous `data:` links, inline handlers such as
`onclick`/`onerror`, and `script`/`iframe`/`object`/`embed`/`style` tags.
These tags are escaped, not cut out, so a `<script>` example on a slide or in
a report stays visible as text but does not run. Code (```` ``` ```` and
`~~~` fences with or without a language, inline `` `code` ``) is left alone,
and JSON and XML are output in a code fence with a language, as data.

This protects against accidentally opening harmful Markdown in Obsidian,
VS Code preview, a static site or an LMS. It reduces the risk but does not
replace a manual check before you publish materials externally.

If the source is fully trusted and you need to keep the raw Markdown as is,
use `--unsafe-raw-markdown`.

### 8. Safe URL mode

URLs are fetched with these protections by default:

- only `http` and `https` are allowed;
- `localhost`, `127.0.0.0/8`, `::1`, private/link-local/multicast and other
  non-public addresses are blocked;
- every redirect is checked again;
- the default network timeout is 20 seconds;
- the default maximum response size is 50 MB;
- proxy environment variables are not used for these downloads.

If you deliberately need a local address, for example to convert a local
report page at `http://127.0.0.1:8000`, use the `--allow-private-url` flag.

To change the limits, use the `--url-timeout SEC` and `--max-url-mb MB` flags.

### 9. Local file limits

By default, local documents are converted in a separate worker process. This
helps contain a parser that hangs or gets too heavy on one file and lets the
batch carry on with the next documents.

Default protections:

- maximum local file size: 100 MB;
- timeout for converting one file: 120 seconds;
- if a limit is exceeded, the file is marked as an error, and the other files
  keep being processed.

To change the limits, use the `--max-input-mb MB` and `--conversion-timeout SEC`
flags. The `--no-sandbox` flag, kept for trusted scenarios and debugging,
converts a local file in the main process.

### 10. Tidy output and summary

The Markdown is tidied up (trailing spaces, extra blank lines, whitespace at
the start and end). For a batch, a summary is printed, and everything that
failed is listed separately:

```text
Total: converted 2 of 3, failed 1.
Failed to process:
  - C:\reports\broken-file.pdf
```

---

## Security model

`md-converters` is meant to be run locally by a trusted user, but input
documents, HTML and URLs are treated as potentially untrusted. This matters
for materials from students, contractors, external LMSs, scanner reports and
exports from unknown systems.

Default protection model:

- local files are checked for size before they are passed to a third-party
  parser;
- a local file is converted in a separate worker process with a timeout;
- URLs are allowed only over `http`/`https`, private/loopback/link-local
  addresses are blocked, and redirects are checked again;
- network responses are read with a timeout and a size limit;
- the output Markdown is cleaned of dangerous link schemes and raw HTML;
- existing `.md` files are not overwritten without `--force`.

Limitations:

- the worker process is not a full OS sandbox with a separate user,
  seccomp/AppContainer or a container;
- the tool reduces the risk of active content in Markdown but does not replace
  an editorial review before publishing to an LMS, a static site or a
  knowledge base;
- use `--allow-private-url`, `--unsafe-raw-markdown` and `--no-sandbox` only
  for trusted local scenarios.

For especially untrusted files, use a separate virtual machine or container
with no access to sensitive folders and internal networks. This follows the
least privilege and defense-in-depth principles (NIST SSDF PW.4/PW.8, OWASP
SSRF Prevention, CWE-400/CWE-918).

---

## Format notes

- **Tables.** HTML, Word (`.docx`) and Excel (`.xlsx`) store real table
  structure, so they become clean Markdown tables. Word has one small quirk:
  the top header row may come out empty, with the headers themselves placed
  as the first body row (all the data is still there). Excel text cells are
  output as is: `00123` and `NA` don't turn into `123` and `NaN`, and an empty
  cell stays empty.
- **PDF: tables via pdfplumber (by geometry).** In PDFs, tables are extracted
  from the page geometry (ruling lines and the edges of shaded areas) with the
  `pdfplumber` library, not from word coordinates as the standard MarkItDown
  path does. This reliably turns ruled and borderless tables into clean
  Markdown tables, separated from the prose (text and tables follow reading
  order, with no duplication). The tool joins tables that continue onto the
  next page (by the repeated header row) and drops false-positive tables
  found in prose. The number of extracted tables is written to the front
  matter: `pdf_tables: N`. To turn this off and go back to the standard
  MarkItDown text, use `--pdf-tables off`. The method has limits. Tables with
  no lines or shading at all, and scans (no geometry), are still best-effort;
  only an OCR/ML extractor helps with those. A table row split across pages
  in the middle of a cell is also not fully restored.
- **Paragraphs and lists from PDF.** PDF text is split into lines by the
  layout width, and each such line used to become a separate paragraph in
  Markdown, so continuous text fell apart into scraps of a few words with a
  blank line between them. Now the lines of one paragraph are joined, and
  tables act as boundaries. List items ("и) …", "1) …", "– …") don't run
  together. Each item starts on a new line, and a line break inside an item
  stays soft. The text itself does not change; only the structure is fixed.
- **Headers, footers and page numbers in PDF.** In multi-page PDFs (three
  pages or more), the tool removes running headers and footers (document
  number, version) and page numbers, which would otherwise end up in the
  `.md` as separate lines in the middle of paragraphs. The decision is based
  on position on the page. A line counts as a header or footer if it sits at
  the top or bottom of the page (in the first or last three lines) on at
  least half of the pages and on no fewer than five; being frequent is not
  enough. A page number is a number in the same place that increases with
  each page. This way, lines that repeat in the text ("ANSWER: B" in a quiz,
  section subheadings), table row numbers, footnote markers and the year on
  the title page are not lost.
- **Box-drawing tables (`│┌┬┐├┼┤└┴┘─`) to Markdown.** Tables drawn with
  box-drawing characters right in the text (generators and AI tools often
  insert them) are detected and converted into proper Markdown tables
  (otherwise they fall apart in a Markdown viewer). This works for any format
  and does not affect plain text or ready-made tables with ASCII `|`.
- **Code, commands and configs from PDF to code blocks (` ``` `).** Lines with
  commands (`sudo …`, `lsblk -f`), SQL (`CREATE …`), configs
  (`wal_level = logical`), paths and output are wrapped in code blocks.
  Otherwise a viewer swallows `<…>` placeholders as HTML tags, turns `#`
  comments into headings, and renders output lines (`|-vda2 …`) as broken
  tables. Detection works line by line (Russian prose is left alone); real
  tables are not wrapped.
- **PDF without a text layer (scans).** If a PDF consists of scanned pages
  without OCR, MarkItDown extracts empty or garbage Markdown. The tool checks
  the PDF itself through pypdfium2, not only the Markdown output. This avoids
  a false `absent` on Russian PDFs, where pdfminer/MarkItDown may extract
  little text or garbage. If PDFium extracted full text but MarkItDown gave an
  almost empty result, the tool uses the PDFium text as a fallback. It also
  recognizes a systematically broken font map, where Russian letters come out
  as digits and Latin letters (`о1еспеGении` → `обеспечении`, `инDормаFии` →
  `информации`). The repair turns on only when there are many such words
  across the whole document. The map is chosen for each line separately,
  because footnotes in such documents are set in a second font shifted by
  four letters (`<ECB?P;B64A<я` → `использования`), and the shared map garbled
  them instead of decoding them. Trailing `:` and `;` count as punctuation,
  not as the letters `к`/`л` (`доверия;`, not `довериял`); but if the letter
  completes a word that appears whole elsewhere in the document, the repair
  keeps it. There are two passes. Words restored in the first pass serve as
  evidence for the second, so a word with no surviving Russian letter
  (`<>4C;59`) gets fixed if the same word was fixed somewhere in the document
  thanks to a surviving letter. In the second font, the capitals `Р`..`Я` map
  to printable punctuation (`Р` is a space, `С` is `!`), so they are restored
  only with evidence: the capitalized word has to occur in the document more
  often than without the capital (`« азработка` → `«Разработка`), and an
  abbreviation has to be found whole (`Ф!"ЭК` → `ФСТЭК`). Without evidence,
  the character stays punctuation, so that real spaces and `С/С++` are not
  damaged. When the layer is missing, a yellow warning
  `[warning] file.pdf: PDF without a text layer ...` is printed to stderr, and
  the result is marked in the front matter as `pdf_text_layer: absent`. The
  `.md` file is still created so that batch processing is not blocked. To get
  the text recognized, open the PDF in ABBYY FineReader or run
  `ocrmypdf file.pdf file-ocr.pdf` (Tesseract must be installed) and convert
  `file-ocr.pdf` again; then you get `pdf_text_layer: present`.
- **Images.** Embedded images (base64) are collapsed into a `![...]()`
  placeholder by default so the `.md` stays readable. The image files
  themselves are not extracted from PowerPoint (`.pptx`); broken stub links
  are replaced with the placeholder as well. The `--keep-images` flag keeps
  embedded images (HTML/DOCX) as they are, and for PDF it also extracts
  raster images page by page (through `pypdfium2`) and appends them to the
  end of the `.md` in "Images from page N" sections;
  without the flag, PDF images are left alone. With images, the `.md` is
  self-contained but noticeably heavier.

---

## Moving to another computer

1. **Copy the whole `md-converters` folder** wherever you like. Any path
   works, because the installer points the commands to the place where you
   put it.

2. **Install Python 3.14** if you don't have it yet. Download it from
   <https://www.python.org/downloads/> and check
   **"Add python.exe to PATH"** during installation. To check, run
   `python --version`.

3. **Run the installer** from the package folder:

   ```powershell
   pwsh -ExecutionPolicy Bypass -File .\install.ps1
   ```

   It does the rest by itself: finds Python, installs the current
   `md-converters` package from this folder together with its dependencies,
   registers the `tomd` / `pdf2md` / `html2md` commands, asks whether to add
   the File Explorer context menu items (Send to, Open with, Show more
   options), and runs a check on the sample.

4. **Open a new PowerShell window** and start using it.

You can run the installer again. It removes the old lines and writes new ones.

### Installing with pip (any OS: Windows / macOS / Linux)

```bash
pip install .
tomd path/to/file.docx
```

The `tomd`, `pdf2md` and `html2md` commands appear as regular console tools
(the Send To item is Windows-only and comes from `install.ps1`).

---

## Development, SBOM and SCA

Development uses `uv.lock`, which pins the transitive dependencies for
Python 3.14 on Windows and Linux. This is needed for reproducible releases,
SCA and license control.

Basic checks:

```powershell
python -m pip install "uv>=0.11,<0.12"
uv sync --frozen
uv run --frozen tomd --version
uv run --frozen python -m py_compile convert_to_md.py gui_server.py md_i18n.py tools/supply_chain_report.py tools/i18n_check.py
uv run --frozen ruff check convert_to_md.py md_i18n.py tests tools
uv run --frozen pytest -q
```

Checking the release contents:

```powershell
uv lock --check
uv --quiet export --format requirements.txt --no-dev --no-emit-project --locked --output-file requirements-runtime-audit.txt
uv --quiet export --format requirements.txt --all-groups --no-emit-project --locked --output-file requirements-dev-audit.txt
uv --quiet export --format cyclonedx1.5 --no-dev --locked --output-file cyclonedx-runtime-sbom.json
uv --quiet export --format cyclonedx1.5 --all-groups --locked --output-file cyclonedx-dev-sbom.json
uv sync --frozen --no-dev
uv run --frozen --no-dev python tools/supply_chain_report.py --output supply-chain-licenses.json --fail-on-forbidden
uv run --frozen pip-audit --progress-spinner off -r requirements-runtime-audit.txt
uv run --frozen pip-audit --progress-spinner off -r requirements-dev-audit.txt
```

What you get:

- `cyclonedx-runtime-sbom.json`: CycloneDX SBOM of the runtime dependencies;
- `cyclonedx-dev-sbom.json`: CycloneDX SBOM of the development environment
  (runtime + dev tools);
- `requirements-runtime-audit.txt`: lock export of the runtime graph for
  `pip-audit`;
- `requirements-dev-audit.txt`: lock export of the development graph for
  `pip-audit`;
- `supply-chain-licenses.json`: license inventory from the metadata of the
  installed runtime packages.

In CI, these files are published as artifacts of the `supply-chain` job.
Local one-off SBOMs and reports can be regenerated before handing over the
package or before an audit; the sources of the checks (`uv.lock`, `tools/`,
the workflow) are kept in the repository.

Files generated in the repository root (`cyclonedx-*.json`,
`requirements-*-audit.txt`, `supply-chain-licenses.json`) are listed in
`.gitignore`, so a stray local SCA run won't end up in a commit outside the
agreed process. The paper trail of official release audits is kept in one
place, `docs/vibe-audit/evidence/<YYYY-MM-DD>/`, with one subfolder per date.

Ideas that did not make it into the current version (OCR for scans, a preset
"for checking student work", dropping `.msg` from the dependencies) are
collected in `docs/vibe-audit/future-ideas.md`. These are notes for the
future, not a plan.

By default, the license policy blocks strong copyleft and licenses with
unwanted restrictions: AGPL/GPL/LGPL, SSPL, Commons Clause, Sleepycat.
For now, `UNKNOWN` is treated as a note for manual review, not as an
automatic build failure.

Dependabot is set up to open weekly PRs for Python dependencies and GitHub
Actions. Updates have to go through the same CI: lockfile, tests, SBOM,
`pip-audit` and the license check.

---

## Troubleshooting

**`install.ps1 cannot be loaded because running scripts is disabled...`**
Run it with the policy bypassed for this file only:
```powershell
pwsh -ExecutionPolicy Bypass -File .\install.ps1
```

**`Python 3.14 not found`**: install Python with the "Add to PATH" box checked and
run the installer again. The installer ignores the Microsoft Store stub.

**Commands are not found**: open a new PowerShell window or run
`. $PROFILE`.

**You moved the folder or updated Python**: run `install.ps1` again from the
new folder.

**Send to shows a gear instead of the icon**: recreate the menu items:
```powershell
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Menu
```
The installer explicitly writes `convert.ico` to the shortcut's
`IconLocation`. If File Explorer keeps an old cache, restart `explorer.exe` or
sign out of Windows and sign back in.

**Excel/Word files don't convert**: you need the dependencies installed with
the format extras (the installer does this):
`python -m pip install "markitdown[pdf,docx,pptx,xlsx,xls,outlook]>=0.1.0,<1.0.0"`.

---

## Uninstalling

1. Open your profile with `notepad $PROFILE` and delete the block between
   `# >>> md-converters >>>` and `# <<< md-converters <<<`.
2. Delete the "Convert to Markdown" shortcut ("Конвертировать в Markdown"
   after a Russian installation with `-Lang ru`) from the
   `shell:sendto` folder (Win+R → `shell:sendto`).
3. Optionally, run `python -m pip uninstall markitdown` and delete the package
   folder.

---

## Requirements (summary)

- **Python 3.14** (on Windows, with "Add to PATH" checked). Python 3.15 is not
  supported yet because MarkItDown doesn't support it.
- The **`markitdown[pdf,docx,pptx,xlsx,xls,outlook]`** package (0.1.x), which
  the installer adds automatically. `[all]` is not used because it pulls in
  Azure cloud clients and speech recognition, which aren't needed here.
- For the commands and the Send To item on Windows: **PowerShell 7.2+**
  (`pwsh`; install it with `winget install Microsoft.PowerShell`).

---

## Русский

[English](#english) · **Русский**

Локальный конвертер документов в Markdown: PDF, Word, Excel, PowerPoint,
HTML и веб-страницы, CSV, JSON, XML, EPUB, письма Outlook, Jupyter и архивы
с ними. Конвертация идёт на вашем компьютере. Markdown удобно отдавать
языковым моделям, складывать в базу знаний (Obsidian, LightRAG и другие
RAG-системы) и хранить в git.

Можно перетащить файлы в окно браузера, а можно работать командой в
терминале.

![md-converters: окно в светлой теме](docs/screenshots/gui-light-ru.png)

## Установка за две команды

Нужен только [Node.js](https://nodejs.org/) 18 или новее. Python ставить не
нужно: при первом запуске пакет сам подготовит Python 3.14 и библиотеки.

Node.js на Windows ставится одной командой в PowerShell:

```powershell
winget install OpenJS.NodeJS.LTS
```

Если Windows спросит разрешение на изменения, ответьте «Да». После установки
закройте окно терминала и откройте новое, иначе команды `node` и `npm` не
найдутся. Проверка: `node -v`. Если winget на компьютере отключён, скачайте
установщик LTS с [nodejs.org](https://nodejs.org/) и пройдите его с настройками
по умолчанию.

```powershell
npm install -g md-converters
md-converters
```

`md-converters` без аргументов открывает окно в браузере. Перетащите
документы, посмотрите результат и скачайте `.md`. Без установки:
`npx md-converters`.

С файлами программа работает как команда `tomd`:

```powershell
md-converters отчёт.pdf
md-converters документы\*.docx -o результат
md-converters --help
```

Результат показывается сразу, с таблицами и разметкой:

![Превью результата конвертации](docs/screenshots/gui-result-ru.png)

Тёмная тема включается кнопкой ☾ в правом верхнем углу. По умолчанию
вечером и ночью (с 20:00 до 07:00) окно тёмное, днём – светлое.

![md-converters: окно в тёмной теме](docs/screenshots/gui-dark-ru.png)

**Язык.** Окно и сообщения команд по умолчанию на английском, русский
доступен везде. В окне нажмите RU рядом с кнопкой темы (обратно – EN),
браузер запоминает выбор. У команды – флаг `--lang ru` (обратно –
`--lang en`): `tomd отчёт.pdf --lang ru` пишет сообщения по-русски,
примеры вывода в блоках ниже – с этим флагом. `md-converters --lang ru`
открывает окно на русском, если язык ещё не выбирали кнопкой RU/EN:
сохранённый выбор сильнее флага. Чтобы русский был по умолчанию у команд,
окна и установщика, задайте переменную окружения `MD_CONVERTERS_LANG=ru`
(в PowerShell: `setx MD_CONVERTERS_LANG ru`, затем откройте новое окно
терминала). Установщику язык задаёт и флаг `-Lang ru` – по-русски будут
его сообщения и пункты меню Проводника:
`pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Lang ru`. Тогда и
конвертация из пунктов меню пишет сообщения по-русски (если вы задали
`MD_CONVERTERS_LANG`, решает она), а ярлык на рабочем столе запускает
окно с `--lang ru`.

## Что умеет

| Что | Форматы |
|-----|---------|
| Документы | PDF, Word `.docx`, Excel `.xlsx`, PowerPoint `.pptx` |
| Веб и данные | HTML, веб-страница по ссылке, CSV, JSON, XML, RSS, EPUB |
| Прочее | Outlook `.msg`, Jupyter `.ipynb`, изображения – метаданные EXIF, если установлен [ExifTool](https://exiftool.org/) (путь можно задать переменной `EXIFTOOL_PATH`) |
| Архивы | в окне браузера: `.zip`, `.7z`, `.tar` – без папки вывода на выходе `.zip` со всеми `.md`, с папкой вывода `.md` кладутся в неё; в командной строке `.zip` превращается в один `.md` |

- **PDF.**
  - Таблицы извлекаются по линиям разметки страницы.
  - Колонтитулы и номера страниц убираются.
  - Сломанная кириллица восстанавливается: и испорченная таблица шрифта
    (по контурам букв встроенного шрифта, если такой шрифт установлен в
    системе), и типовые сдвиги кодировки.
  - Для сканов без текстового слоя программа говорит, что нужно
    распознавание (OCR).
- **Word, Excel, PowerPoint** – через
  [MarkItDown](https://github.com/microsoft/markitdown) от Microsoft;
  текстовые ячейки Excel («00123», «NA») остаются текстом.
- **Безопасность.** Ссылки на внутренние адреса сети по умолчанию не
  загружаются; опасный HTML в результате обезвреживается, примеры кода
  сохраняются.
- **Метаданные.** В начале каждого `.md` указаны источник, дата и
  инструмент; при повторном запуске уже готовые файлы пропускаются.

## Автор

Виталий Пиков (Vitaly Pikov) – [pikov.expert](https://pikov.expert).
Исходники – [github.com/pikov-vitaliy/md-converters](https://github.com/pikov-vitaliy/md-converters).

© 2026 Vitaly Pikov. Released under the [MIT License](LICENSE).

---

## Подробно: установка через npm

Первый запуск занимает несколько минут: пакет готовит своё окружение
(около 300 МБ) в `%LOCALAPPDATA%\md-converters` (Linux и macOS:
`~/.local/share/md-converters`). Если в системе есть
[uv](https://docs.astral.sh/uv/) или Python 3.14, используются они; иначе
пакет ставит uv официальным установщиком в ту же папку, PATH не меняет,
а uv скачивает Python 3.14. Библиотеки ставятся строго по версиям и хешам
из `uv.lock`. В корпоративной сети с прокси задайте `HTTPS_PROXY`.

- `md-converters --where` – где лежит окружение;
- `md-converters --reinstall` – пересобрать окружение;
- удалить всё: `npm uninstall -g md-converters` и папку из `--where`.

Команды для установки без npm (`tomd`, `pdf2md`, `html2md`, пункты меню
Проводника) – ниже. `pdf2md` и `html2md` – тот же `tomd` с фильтром формата.
Результат по умолчанию кладётся рядом с исходником: то же имя, расширение
`.md` (или в отдельную папку – флаг `-o`). При совпадении имён
(`report.docx` и `report.pdf` рядом) добавляется суффикс `(2)`.

---

## Содержимое папки

```
md-converters\
├─ convert_to_md.py        — основной скрипт (вся логика)
├─ install.ps1             — установщик (зависимости + команды + Send To)
├─ pyproject.toml          — для установки через pip (кроссплатформенно)
├─ uv.lock                 — lockfile зависимостей для разработки/CI
├─ convert.ico             — иконка пунктов контекстного меню
├─ icon-source.png         — исходник иконки для tools\make_icon.py
├─ tools\                  — служебные проверки SCA/лицензий
├─ README.md              — эта инструкция
├─ LICENSE                — MIT
├─ .github\workflows\     — CI (GitHub Actions, смоук-тест)
└─ examples\
   ├─ sample-report.html  — пример входного отчёта
   └─ sample-report.md    — как он выглядит после конвертации
```

---

## Быстрый старт (Windows)

1. Откройте **PowerShell** в этой папке (в Проводнике: правый клик по пустому
   месту внутри папки → «Открыть в терминале»).
2. Выполните установщик:

   ```powershell
   pwsh -ExecutionPolicy Bypass -File .\install.ps1
   ```

3. Откройте **новое** окно PowerShell (чтобы команды подхватились).
4. Проверьте:

   ```powershell
   tomd .\examples\sample-report.html
   ```

Готово — рядом появится `sample-report.md`.

---

## Как пользоваться

| Команда | Что делает |
|---------|------------|
| `tomd` | спросит файл, папку, маску или URL |
| `tomd отчёт.docx` | один файл (расширение можно не писать) |
| `tomd a.pdf b.xlsx c.html` | несколько файлов любых форматов |
| `tomd *` | все поддерживаемые документы в текущей папке |
| `tomd C:\reports` | все документы в указанной папке |
| `tomd C:\reports -r` | то же, плюс все вложенные папки |
| `tomd *.pdf -f` | перезаписать уже существующие `.md` |
| `tomd C:\reports -r -o C:\vault` | результат сложить в одну папку (база знаний) |
| `tomd C:\reports -r -o C:\vault --mirror` | сохранить структуру подпапок в `C:\vault` |
| `tomd https://site/page` | конвертировать веб-страницу по URL |
| `tomd https://site/page --url-timeout 10 --max-url-mb 20` | URL с лимитами |
| `tomd http://127.0.0.1:8000 --allow-private-url` | локальный URL явно |
| `tomd папка --only docx,xlsx` | брать только Word и Excel |
| `tomd отчёт.pdf --pdf-tables off` | без извлечения таблиц из PDF |
| `tomd отчёт.docx --keep-images` | оставить картинки как base64 |
| `tomd отчёт.html --unsafe-raw-markdown` | не очищать опасные ссылки/HTML |
| `tomd отчёт.pdf --max-input-mb 200 --conversion-timeout 300` | лимиты файла |
| `tomd отчёт.pdf --no-sandbox` | без отдельного worker-процесса |
| `tomd отчёт.html --no-frontmatter` | без YAML-шапки |
| `tomd --version` | показать версию утилиты |
| `tomd --help` | полная справка |

```text
PS C:\reports> tomd *
Конвертирую vulnerability-report.html ...
Готово: C:\reports\vulnerability-report.md
Конвертирую асессмент.docx ...
Готово: C:\reports\асессмент.md
Конвертирую реестр.xlsx ...
Готово: C:\reports\реестр.md
Итого: сконвертировано 3 из 3.
```

`pdf2md` и `html2md` работают так же, но при маске/папке берут только свой
формат: `pdf2md *` — все PDF в папке, `html2md C:\site -r` — только HTML.

### Правый клик в Проводнике (без терминала)

По умолчанию установщик `install.ps1` **спрашивает** после установки,
добавлять ли пункты в контекстное меню — это изменение системного
состояния, и без явного согласия мы их не создаём. Если отвечаете «Y»,
после установки в Проводнике появятся пункты «Convert to Markdown»
(с `-Lang ru` – «Конвертировать в Markdown»):

- **Send to → «Convert to Markdown»** (правый клик → Отправить).
- **Open with → «Convert to Markdown»** (правый клик → Открыть
  с помощью) — Win11 22H2+ рядом с WinRAR / VS Code / Notepad++.
- **Show more options → «Convert to Markdown»** — в Win11; в Win10
  пункт виден сразу в коротком меню.

Все записи — в `HKCU\Software\Classes\...`, без админ-прав, только для
текущего пользователя. Идемпотентно: переустановка с `-NoMenu` снимает
записи, переустановка с `-Menu` восстанавливает.

#### Режимы установки

```powershell
# По умолчанию (без флагов) — интерактивный вопрос после установки.
pwsh -ExecutionPolicy Bypass -File .\install.ps1

# Сразу добавить пункты в контекстное меню (без вопроса):
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Menu

# Установить только команды, удалить ранее добавленные пункты контекстного
# меню и не создавать новые (CI / минимальная):
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -NoMenu
```

---

## Web-GUI (опционально)

Для тех, кто предпочитает графический интерфейс консоли, есть локальный
веб-GUI на базе FastAPI — drag-and-drop зона, настройки, превью Markdown
с подсветкой таблиц и кода.

### Установка

```bash
pip install ".[gui]"
```

Или через `install.ps1` — если fastapi уже установлен, ярлык «MD Converter»
создаётся на рабочем столе автоматически.

### Запуск

```bash
tomd-gui          # старт сервера + авто-открытие браузера
```

Двойной клик по ярлыку «MD Converter» — браузер открывается с
интерфейсом (без окна консоли). Закрыли вкладку — сервер выключается
автоматически (примерно через минуту).

📖 **Полная справка по каждой кнопке и галочке** —
[`docs/gui-guide.md`](docs/gui-guide.md#русский). А в самом интерфейсе наведите
курсор на любой пункт — всплывёт подсказка.

### Возможности

- **Drag-and-drop** файлов или ввод URL
- **С диска (на месте)** — кнопки «Выбрать файлы…/папку…» открывают
  родной диалог ОС и пишут `.md` **рядом с исходником** (папка —
  рекурсивно). Прямой путь «папку → `.md` на месте» из самого GUI,
  без ручного ввода путей.
- **Папка → ZIP** — выбрать папку целиком через браузер и получить
  один архив `.md` с сохранением структуры подпапок.
- **Архивы** — загруженный архив (`.zip`, `.7z`, `.tar`/`.tar.gz`/
  `.tar.bz2`/`.tar.xz`) распаковывается: каждый файл внутри
  конвертируется отдельно, на выходе — один `.zip` с `.md` (структура
  сохранена), а не склейка содержимого в один файл. RAR не
  поддерживается (нужен внешний проприетарный распаковщик).
- Настройки: front-matter, перезапись, картинки, PDF-таблицы,
  форматы; чекбокс **«Без проверки SSL»** (по умолчанию ВЫКЛ —
  для внутренних HTTPS с самоподписанным сертом; снимает защиту от
  MITM, включать только для доверенных хостов).
- **Превью** Markdown (marked.js + DOMPurify — защита от XSS);
  YAML-шапка прячется в сворачиваемый блок.
- Результаты — карточками: имя файла на всю ширину, под ним кнопки и
  путь (длинное имя не обрезается); путь по клику копируется.
  Скачивание по файлу или всё архивом.
- Настройки сохраняются между запусками (localStorage)
- Сервер слушает только `127.0.0.1`, проверяет Host и Origin (CSRF)

> Для пакетной конвертации папки «на месте» есть и не-GUI пути:
> правый клик по папке в Проводнике → «Convert folder to Markdown»
> (после `install.ps1`; с `-Lang ru` – «Конвертировать папку в
> Markdown»), либо в консоли `tomd "C:\папка" -r`.

---

## Что получится (пример вывода для `examples\sample-report.html`)

```markdown
---
title: "Пример отчёта об уязвимостях — demo-project"
source: "sample-report.html"
source_name: "sample-report.html"
source_path: "examples\\sample-report.html"
source_id: "path:..."
converted: 2026-06-10
generator: tomd 2.1.0 (MarkItDown)
---

# Отчёт об уязвимостях — demo-project

## Находки

| Пакет | Уровень | Описание | Исправление |
| --- | --- | --- | --- |
| left-pad | критический | Удалённое выполнение кода | обновить до 1.3.0 |
```

---

## Встроенные защиты и удобства

### 1. Защита от перезаписи

Если рядом уже есть `.md`, файл **не перезаписывается молча** — он пропускается:

```text
[пропуск] report.md уже есть (-f / --force для перезаписи)
Итого: сконвертировано 0 из 2, пропущено 2.
```

Так не потеряются правки, внесённые в `.md` руками. Перезаписать — флаг `-f` /
`--force`. В интерактивном режиме утилита спросит один раз на всю пачку:

```text
2 файл(ов) уже имеют .md. Перезаписать? (y = да / Enter = пропустить):
```

### 2. Пропуск служебных папок при `-r`

При рекурсии (`-r`) утилита **не заходит** в служебные каталоги, где обычно
лежат сотни ненужных файлов: `node_modules`, `.git`, `.next`, `dist`, `build`,
`venv`, `.venv`, `__pycache__`, `.idea` и т. п.

### 3. Папка вывода `-o`

`-o C:\vault` складывает все `.md` в одну папку вместо «рядом с исходником» —
удобно конвертировать дерево отчётов прямо в базу знаний / Obsidian.

При совпадении имён результата добавляется суффикс `(2)`, `(3)` — это
работает и без `-o`: `report.docx` и `report.pdf` в одной папке дадут
`report.md` и `report (2).md`, а не затрут друг друга.

Если важна исходная структура папок, добавьте `--mirror` (или
`--preserve-tree`):

```powershell
tomd C:\students -r -o C:\vault --mirror
```

Тогда `C:\students\ivanov\курсовая.docx` попадёт в
`C:\vault\ivanov\курсовая.md`, а `C:\students\petrov\курсовая.docx` — в
`C:\vault\petrov\курсовая.md`. Это удобнее для пачек отчётов, курсовых и
проектных папок, где одноимённые документы лежат в разных каталогах.

### 4. Автоопределение кодировки (HTML)

Если инструмент выдал HTML в `windows-1251` без правильного `<meta charset>`,
кириллица **не превратится в «кракозябры»** — кодировка определяется
автоматически:

```text
Готово: C:\reports\gost-report.md (перекодировано из cp1251)
```

Для HTML по URL учитывается и кодировка из заголовка `Content-Type`
(`charset=windows-1251`): по HTML-стандарту она важнее `<meta>`, но
уступает BOM.

### 5. Сворачивание встроенных картинок

Word/HTML часто вставляют картинки прямо в документ как огромные base64-строки.
По умолчанию они заменяются компактным плейсхолдером `![...]()`, чтобы `.md`
оставался читаемым. Из PowerPoint картинки не извлекаются вовсе — MarkItDown
пишет ссылку на несуществующий файл (`![](Picture5.jpg)`), и просмотрщики
рисуют вместо неё ошибку `EntryNotFound` / `ENOENT`; такие ссылки-заглушки
тоже сворачиваются в плейсхолдер. Нужно как было — флаг `--keep-images`.

Заодно из текста убираются невидимые управляющие символы: например,
перенос строки внутри абзаца PowerPoint (vertical tab), который в `.md`
выглядел бы «квадратиком», заменяется обычным пробелом.

### 6. YAML front-matter

В начало каждого `.md` добавляется блок с источником и датой — удобно для базы
знаний / Obsidian:

```yaml
---
title: "Заголовок документа"
source: "имя-исходного-файла.docx"
source_name: "имя-исходного-файла.docx"
source_path: "путь\\к\\имя-исходного-файла.docx"
source_id: "path:короткий-хэш-источника"
converted: 2026-06-10
generator: tomd 2.1.0 (MarkItDown)
---
```

`title` берётся из заголовка документа (если есть), `source_id` помогает
повторно сопоставлять одноимённые файлы из разных папок при выводе через
`-o`, `generator` показывает, какой командой сделан файл. Отключить —
флаг `--no-frontmatter`. Без шапки сопоставлять не по чему: уже лежащий
`.md` без шапки считается результатом того же имени — повтор его
пропускает, `-f` перезаписывает (`.md` с шапкой другого источника
по-прежнему не трогается).

### 7. Безопасная очистка Markdown

По умолчанию утилита нейтрализует опасные ссылки и raw HTML, которые могли
попасть из исходного HTML/документа в Markdown: `javascript:`, `vbscript:`,
`file:`, опасные `data:`-ссылки, inline-обработчики вроде `onclick`/`onerror`
и теги `script`/`iframe`/`object`/`embed`/`style`. Такие теги
экранируются, а не вырезаются: пример `<script>` на слайде или в отчёте
остаётся видимым текстом, но не исполняется. Код (ограды ```` ``` ```` и
`~~~` с языком и без, встроенный `` `код` ``) не трогается, а JSON и XML
выводятся в ограде кода с языком — как данные.

Это защита от случайного открытия вредного Markdown в Obsidian, VS Code
preview, статическом сайте или LMS. Она снижает риск, но не заменяет ручную
проверку перед публикацией материалов наружу.

Если источник полностью доверенный и нужно сохранить сырой Markdown как есть,
используйте `--unsafe-raw-markdown`.

### 8. Безопасный URL-режим

URL загружаются с защитами по умолчанию:

- разрешены только `http` и `https`;
- `localhost`, `127.0.0.0/8`, `::1`, private/link-local/multicast и другие
  непубличные адреса блокируются;
- каждый редирект проверяется заново;
- сетевой timeout по умолчанию — 20 секунд;
- максимум ответа по умолчанию — 50 МБ;
- переменные окружения proxy не используются для этой загрузки.

Для осознанного локального сценария есть флаг `--allow-private-url`, например
при конвертации страницы локального отчёта с `http://127.0.0.1:8000`.

Лимиты меняются флагами `--url-timeout SEC` и `--max-url-mb MB`.

### 9. Лимиты локальных файлов

Локальные документы по умолчанию конвертируются в отдельном worker-процессе.
Это помогает ограничить зависший или слишком тяжёлый парсер одного файла и
продолжить пакетную обработку следующих документов.

Защиты по умолчанию:

- максимум размера локального файла — 100 МБ;
- timeout конвертации одного файла — 120 секунд;
- при превышении лимита файл помечается ошибкой, остальные файлы продолжают
  обрабатываться.

Лимиты меняются флагами `--max-input-mb MB` и `--conversion-timeout SEC`.
Флаг `--no-sandbox` оставлен для доверенных сценариев и отладки: он запускает
конвертацию локального файла в основном процессе.

### 10. Чистка вывода и сводка

Markdown прибирается (хвостовые пробелы, лишние пустые строки, края). На пачке
печатается итог, а всё, что не удалось, перечисляется отдельно:

```text
Итого: сконвертировано 2 из 3, ошибок 1.
Не удалось обработать:
  - C:\reports\битый-файл.pdf
```

---

## Модель безопасности

`md-converters` рассчитан на локальный запуск доверенным пользователем, но
входные документы, HTML и URL считаются потенциально недоверенными. Это важно
для сценариев с материалами от студентов, подрядчиков, внешних LMS, отчётов
сканеров и выгрузок из неизвестных систем.

Защитная модель по умолчанию:

- локальные файлы проверяются по размеру до передачи стороннему парсеру;
- конвертация локального файла идёт в отдельном worker-процессе с timeout;
- URL разрешены только по `http`/`https`, private/loopback/link-local адреса
  блокируются, редиректы проверяются повторно;
- сетевые ответы читаются с timeout и ограничением размера;
- выходной Markdown очищается от опасных схем ссылок и raw HTML;
- существующие `.md` не перезаписываются без `--force`.

Ограничения:

- worker-процесс не является полноценной ОС-песочницей с отдельным
  пользователем, seccomp/AppContainer или контейнером;
- утилита снижает риск активного содержимого в Markdown, но не заменяет
  редакторскую проверку перед публикацией в LMS, статический сайт или базу
  знаний;
- `--allow-private-url`, `--unsafe-raw-markdown`, `--no-sandbox` следует
  использовать только для доверенных локальных сценариев.

Для обработки особо недоверенных файлов используйте отдельную виртуальную
машину или контейнер без доступа к чувствительным каталогам и внутренним
сетям. Это соответствует принципам least privilege и defense-in-depth
(NIST SSDF PW.4/PW.8, OWASP SSRF Prevention, CWE-400/CWE-918).

---

## Особенности форматов

- **Таблицы.** HTML, Word (`.docx`) и Excel (`.xlsx`) хранят настоящую
  структуру таблиц — они переводятся в аккуратные Markdown-таблицы. У Word
  есть мелкий нюанс: верхняя строка-заголовок может выйти пустой, а сами
  заголовки встанут первой строкой тела (данные при этом все на месте).
  Текстовые ячейки Excel выводятся как есть: `00123` и `NA` не
  превращаются в `123` и `NaN`, пустая ячейка остаётся пустой.
- **PDF — таблицы через pdfplumber (по геометрии).** Для PDF таблицы
  извлекаются по геометрии страницы (линии/края заливок) библиотекой
  `pdfplumber`, а не по координатам слов, как делает штатный путь
  MarkItDown. Это надёжно переводит разлинованные и безбордюрные таблицы в
  аккуратные Markdown-таблицы, отделяя их от прозы (текст и таблицы идут по
  порядку чтения, без дублирования). Утилита склеивает таблицы,
  перенесённые на следующую страницу (по повтору строки-заголовка), и
  отбрасывает ложные «таблицы» из прозы. В front-matter пишется число
  извлечённых таблиц: `pdf_tables: N`. Отключить и вернуться к штатному
  тексту MarkItDown — флаг `--pdf-tables off`. Предел метода: полностью
  «голые» таблицы без линий и фона и сканы (нет геометрии) — там результат
  по-прежнему best-effort; для них помогает только OCR/ML-извлекатель.
  Ещё один edge: строка таблицы, разорванная между страницами посреди
  ячейки, восстанавливается не полностью.
- **Абзацы и списки из PDF.** Текст PDF разбит на строки по ширине вёрстки,
  и раньше каждая такая строка становилась в Markdown отдельным абзацем —
  связный текст рассыпался на обрывки по несколько слов с пустой строкой
  между ними. Теперь строки одного абзаца склеиваются, а таблицы остаются
  границами. Пункты перечислений («и) …», «1) …», «– …») при этом не
  слипаются: каждый пункт начинается с новой строки, а перенос внутри
  пункта остаётся мягким. Текст при этом не меняется — правка только
  структурная.
- **Колонтитулы и номера страниц из PDF.** На многостраничных PDF (от трёх
  страниц) утилита убирает из текста сквозные колонтитулы (номер документа,
  версия) и номера страниц, которые иначе висят в `.md` отдельными строками
  посреди абзацев. Решение принимается по положению на странице:
  колонтитул — строка, которая стоит вверху или внизу страницы (в первых
  или последних трёх строках) хотя бы на половине страниц и не меньше
  чем на пяти, а не просто частая строка; номер страницы — число там
  же, которое растёт вместе с номером страницы. Поэтому повторы в тексте («ANSWER: B» в тесте,
  подзаголовки разделов), номера строк таблиц, маркеры сносок и год на
  титульном листе не теряются.
- **Псевдографика таблиц (`│┌┬┐├┼┤└┴┘─`) → Markdown.** Таблицы, нарисованные
  символами рамок прямо в тексте (часто их вставляют генераторы/ИИ),
  распознаются и конвертируются в нормальные Markdown-таблицы (иначе в
  Markdown-вьюере они разъезжаются). Работает для любого формата, на обычный
  текст и на готовые таблицы с ASCII-`|` не влияет.
- **Код, команды и конфиги из PDF → код-блоки (` ``` `).** Строки команд
  (`sudo …`, `lsblk -f`), SQL (`CREATE …`), конфигов (`wal_level = logical`),
  путей и вывода оборачиваются в код-блоки. Иначе плейсхолдеры `<…>`
  съедаются вьюером как HTML-теги, `#`-комментарии становятся заголовками, а
  строки вывода (`|-vda2 …`) ломаются как таблицы. Распознавание построчное
  (русская проза не трогается); настоящие таблицы не оборачиваются.
- **PDF без текстового слоя (сканы).** Если PDF — это отсканированные
  страницы без OCR, MarkItDown извлечёт пустой или мусорный Markdown.
  Утилита проверяет сам PDF через pypdfium2, а не только Markdown-вывод:
  это избегает ложного `absent` на русских PDF, где pdfminer/MarkItDown
  может извлечь мало текста или мусор. Если PDFium извлёк полноценный
  текст, а MarkItDown — практически пустой результат, утилита использует
  PDFium-текст как резервный вариант. Также распознаётся систематически
  сломанная карта шрифта, где русские буквы извлекаются как цифры и
  латиница (`о1еспеGении` → `обеспечении`, `инDормаFии` →
  `информации`). Ремонт включается только при множестве таких слов во
  всём документе. Карта выбирается для каждой строки отдельно: сноски
  таких документов набраны вторым шрифтом со сдвигом на четыре буквы
  (`<ECB?P;B64A<я` → `использования`), и общая карта их не расшифровывала,
  а портила. Концевые `:` и `;` считаются пунктуацией, а не буквами
  `к`/`л` (`доверия;`, а не `довериял`); если же буква достраивает слово,
  встречающееся в документе целым, ремонт её сохраняет. Проходов два:
  слова, восстановленные первым проходом, служат уликами для второго,
  поэтому слово, где не уцелело ни одной русской буквы (`<>4C;59`),
  чинится, если то же слово где-то в документе починилось по уцелевшей
  букве. У второго шрифта прописные `Р`..`Я` попадают в печатную
  пунктуацию (`Р` — это пробел, `С` — `!`), поэтому они возвращаются
  только по улике: слово с заглавной должно встречаться в документе
  чаще, чем без неё (`« азработка` → `«Разработка`), а аббревиатура —
  найтись целой (`Ф!"ЭК` → `ФСТЭК`). Без улики символ остаётся
  пунктуацией, чтобы не пострадали настоящие пробелы и `С/С++`.
  При отсутствии слоя печатается в stderr жёлтое предупреждение
  `[внимание] file.pdf: PDF без текстового слоя ...` (на английском –
  `[warning] file.pdf: PDF without a text layer ...`), а результат
  помечается в front-matter как `pdf_text_layer: absent`. Сам файл `.md`
  при этом создаётся, чтобы не блокировать пакетную обработку. Для
  распознавания откройте PDF в ABBYY FineReader или запустите
  `ocrmypdf file.pdf file-ocr.pdf` (нужен установленный Tesseract) и
  сконвертируйте `file-ocr.pdf` заново — тогда получите
  `pdf_text_layer: present`.
- **Картинки.** Встроенные картинки (base64) по умолчанию сворачиваются в
  плейсхолдер `![...]()`, чтобы `.md` оставался читаемым. Из PowerPoint
  (`.pptx`) сами файлы картинок не извлекаются — битые ссылки-заглушки
  также заменяются плейсхолдером. Флаг `--keep-images` оставляет
  встроенные картинки (HTML/DOCX) как есть, а **для PDF дополнительно
  извлекает растровые картинки постранично** (через `pypdfium2`) и
  дописывает их в конец `.md` секциями «Картинки страницы N»; без флага
  PDF-картинки не трогаются. С картинками `.md` самодостаточен, но
  заметно тяжелеет.

---

## Перенос на другой компьютер

1. **Скопируйте всю папку** `md-converters` куда удобно. Путь любой —
   установщик пропишет команды на то место, куда вы её положили.

2. **Установите Python 3.14** (если ещё нет): скачайте с
   <https://www.python.org/downloads/>, при установке поставьте галочку
   **«Add python.exe to PATH»**. Проверка: `python --version`.

3. **Запустите установщик** из папки комплекта:

   ```powershell
   pwsh -ExecutionPolicy Bypass -File .\install.ps1
   ```

   Он сам: найдёт Python → поставит актуальный комплект `md-converters`
   из текущей папки вместе с зависимостями → пропишет команды
   `tomd` / `pdf2md` / `html2md` → спросит, добавлять ли пункты в
   контекстное меню Проводника (Send to, Open with, Show more options) →
   проверит на примере.

4. **Откройте новое окно PowerShell** и пользуйтесь.

Установщик можно запускать повторно — старые строки он убирает и прописывает
заново.

### Вариант через pip (любая ОС: Windows / macOS / Linux)

```bash
pip install .
tomd path/to/file.docx
```

Команды `tomd`, `pdf2md`, `html2md` появятся как обычные консольные утилиты
(пункт Send To — только для Windows, через `install.ps1`).

---

## Разработка, SBOM и SCA

Для разработки используется `uv.lock`: он фиксирует транзитивные зависимости
для Python 3.14 и платформ Windows/Linux. Это нужно для
воспроизводимости поставки, SCA и лицензионного контроля.

Базовый цикл проверки:

```powershell
python -m pip install "uv>=0.11,<0.12"
uv sync --frozen
uv run --frozen tomd --version
uv run --frozen python -m py_compile convert_to_md.py gui_server.py md_i18n.py tools/supply_chain_report.py tools/i18n_check.py
uv run --frozen ruff check convert_to_md.py md_i18n.py tests tools
uv run --frozen pytest -q
```

Проверка состава поставки:

```powershell
uv lock --check
uv --quiet export --format requirements.txt --no-dev --no-emit-project --locked --output-file requirements-runtime-audit.txt
uv --quiet export --format requirements.txt --all-groups --no-emit-project --locked --output-file requirements-dev-audit.txt
uv --quiet export --format cyclonedx1.5 --no-dev --locked --output-file cyclonedx-runtime-sbom.json
uv --quiet export --format cyclonedx1.5 --all-groups --locked --output-file cyclonedx-dev-sbom.json
uv sync --frozen --no-dev
uv run --frozen --no-dev python tools/supply_chain_report.py --output supply-chain-licenses.json --fail-on-forbidden
uv run --frozen pip-audit --progress-spinner off -r requirements-runtime-audit.txt
uv run --frozen pip-audit --progress-spinner off -r requirements-dev-audit.txt
```

Что получается:

- `cyclonedx-runtime-sbom.json` — CycloneDX SBOM по runtime-зависимостям;
- `cyclonedx-dev-sbom.json` — CycloneDX SBOM для среды разработки
  (runtime + dev tools);
- `requirements-runtime-audit.txt` — lock-экспорт runtime-графа для
  `pip-audit`;
- `requirements-dev-audit.txt` — lock-экспорт development-графа для
  `pip-audit`;
- `supply-chain-licenses.json` — инвентаризация лицензий из metadata
  установленных runtime-пакетов.

В CI эти файлы публикуются как артефакты job `supply-chain`. Локальные
одноразовые SBOM/отчёты можно пересоздавать перед передачей комплекта или
аудитом; исходники проверок (`uv.lock`, `tools/`, workflow) хранятся в
репозитории.

Файлы, сгенерированные в корне репозитория (`cyclonedx-*.json`,
`requirements-*-audit.txt`, `supply-chain-licenses.json`), в `.gitignore`
добавлены в ignore — случайный локальный прогон SCA не осядет коммитом
мимо схемы. «Бумажный след» официальных аудитов релиза хранится
централизованно в `docs/vibe-audit/evidence/<ГГГГ-ММ-ДД>/` — по одной
подпапке на дату.

Идеи развития, которые не вошли в текущую версию (OCR сканов, пресет «для проверки
студенческих работ», выкидывание `.msg` из зависимостей), собраны в
`docs/vibe-audit/future-ideas.md` — заметки на будущее, не план.

Политика лицензий по умолчанию блокирует сильный copyleft и лицензии с
нежелательными ограничениями: AGPL/GPL/LGPL, SSPL, Commons Clause, Sleepycat.
`UNKNOWN` пока считается замечанием для ручной проверки, а не автоматическим
падением сборки.

Dependabot настроен для еженедельных PR по Python-зависимостям и GitHub
Actions. Обновления должны проходить через тот же CI: lockfile, тесты, SBOM,
`pip-audit` и лицензионная проверка.

---

## Если что-то пошло не так

**`install.ps1 нельзя запустить, политика выполнения...`**
Запускайте с обходом политики только для этого файла:
```powershell
pwsh -ExecutionPolicy Bypass -File .\install.ps1
```

**`Python 3.14 не найден`** — установите Python с галочкой «Add to PATH» и запустите
установщик снова. Заглушку из Microsoft Store установщик игнорирует.

**Команды не находятся** — откройте **новое** окно PowerShell или выполните
`. $PROFILE`.

**Изменили расположение папки или обновили Python** — запустите `install.ps1`
ещё раз из новой папки.

**В Send to видна шестерёнка вместо иконки** — пересоздайте пункты меню:
```powershell
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Menu
```
Установщик явно записывает `convert.ico` в `IconLocation` ярлыка. Если
Проводник держит старый кэш, перезапустите `explorer.exe` или выйдите из
Windows и войдите снова.

**Excel/Word не конвертируются** — нужна установка зависимостей с
формат-экстрами (это делает установщик):
`python -m pip install "markitdown[pdf,docx,pptx,xlsx,xls,outlook]>=0.1.0,<1.0.0"`.

---

## Удаление

1. Откройте профиль: `notepad $PROFILE` и удалите блок между
   `# >>> md-converters >>>` и `# <<< md-converters <<<`.
2. Удалите ярлык «Convert to Markdown» (после установки с `-Lang ru` —
   «Конвертировать в Markdown») из папки `shell:sendto` (Win+R →
   `shell:sendto`).
3. При желании: `python -m pip uninstall markitdown` и удалите папку комплекта.

---

## Что нужно для работы (кратко)

- **Python 3.14** (на Windows — с галочкой «Add to PATH»). Python 3.15
  пока не поддерживается: его не поддерживает MarkItDown.
- Пакет **`markitdown[pdf,docx,pptx,xlsx,xls,outlook]`** (0.1.x) — ставится
  установщиком автоматически. Не `[all]`: он тянет облачные клиенты
  Azure и распознавание речи, которые здесь не нужны.
- Для команд и пункта Send To на Windows — **PowerShell 7.2+** (`pwsh`,
  ставится: `winget install Microsoft.PowerShell`).
