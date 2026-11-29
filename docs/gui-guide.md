# Web GUI: interface guide

**English** · [Русский](#русский)

## English

This page explains every button, checkbox and field in the Web GUI
(`tomd-gui`), so you don't have to guess. If something in the interface
is unclear, hover over it to see a short tooltip.

## How to start

- **Double-click the "MD Converter" shortcut** on your desktop (it is
  created by `install.ps1`). Your browser opens `http://127.0.0.1:8765/`,
  and no black terminal window appears. Close the tab, and the server
  shuts itself down in about a minute.
- Or run `tomd-gui` or `python -m gui_server` from a terminal in the
  project folder (this needs the GUI dependencies:
  `pip install ".[gui]"`).

The server listens only on `127.0.0.1` (local access) and checks the
`Host` and `Origin` headers, so a third-party website cannot control it.

**Language.** The window is in English by default. The RU button
next to the theme button (☾/☀) in the top right corner switches it
to Russian; in the Russian window the same button reads EN and
switches back. The browser remembers the choice. Until you choose,
the window opens in the server's language. To get Russian, start the
server with `md-converters --lang ru` or `tomd-gui --lang ru`, or set
the `MD_CONVERTERS_LANG=ru` environment variable.

## What you can convert (5 ways)

| Method | What it does | Where the result goes |
|--------|--------------|-----------------------|
| **Drag and drop / "click to browse"** in the drop zone | Uploads the files through the browser and converts each one to `.md` | Download (the ↓ button next to the file). The browser doesn't know the source file's path, so "in place" conversion isn't possible this way; for that, see "From disk" |
| **Drag and drop / choose an archive** (`.zip`, `.7z`, `.tar`/`.tar.gz`) | The archive is unpacked on the server, and every file inside is converted to `.md` | A single `.zip` with only the `.md` files (the "Download all (.zip)" button), or a copy in the "Output folder". Files are also listed one by one, and each can be downloaded separately |
| **URL field + "Convert"** | Fetches the web page at the link and converts it to `.md` | Download / "Output folder" |
| **"From disk (in place)" → "Choose files" / "Choose folder"** | Opens the native OS dialog and takes the path from it | The `.md` is written next to the source file (a folder is processed recursively). You don't have to type anything |
| **"Folder → ZIP"** | Choose a whole folder in the browser | A single `.zip` with the `.md` files (the subfolder structure is kept; very large folders are only partly included, see the note below) |

> Supported file formats: PDF, HTML/HTM, DOCX, XLSX, PPTX, CSV,
> JSON, XML, EPUB, MSG (Outlook), IPYNB (Jupyter), RSS. Also
> `.zip`, `.7z`, `.tar`/`.tar.gz`/`.tar.bz2`/`.tar.xz` archives
> with any of these inside. **RAR is not supported** (it needs an
> external proprietary unpacker).
>
> **An archive is unpacked only when you submit the archive itself**:
> by drag and drop, by clicking the drop zone, or as a single file in
> "From disk". When a folder is scanned (the "Choose folder" button,
> "Folder → ZIP", and the CLI `tomd -r`), archives inside it are
> skipped, because the folder is scanned against the list of supported
> document formats, and archive extensions are not on that list.
> In "Folder → ZIP", a skipped archive shows up as an error row with
> the archive's name. If you need an archive from a folder, submit it
> separately.
>
> Inside an archive, files in supported formats are converted;
> everything else (`.txt`, images) and nested archives are skipped
> silently. Files whose names differ only in case (`Report.csv` and
> `report.csv` are the same name on Windows) are both kept, and the
> second one gets the suffix ` (2)`.
> A very large folder or archive (over 2000 files or 300 MB of
> resulting `.md`) is only partly included in the combined `.zip`.
> The names that were left out are listed in a warning, and you need
> to convert them separately.
>
> The upload limit is **100 MB per file**. The browser warns you in
> advance; the server cuts off the upload of a file over the limit
> right away, without reading the rest of it, and returns an error
> with the reason.

## Settings (checkboxes and fields)

- **Overwrite existing**: replaces an existing `.md`. When it is
  unchecked and a `.md` already exists next to the source, the file is
  skipped so that the `.md` is not overwritten.
- **Front matter (metadata)** *(on by default)*: adds YAML front
  matter to the top of the `.md` with the source, the conversion date,
  the converter used, the number of extracted PDF tables, and so on.
  Turn it off to get a clean `.md`. Without front matter, the tool can
  recognize its own `.md` only by name, so an existing `.md` without
  front matter is skipped unless "Overwrite existing" is checked, and
  overwritten if it is.
- **Keep images** *(off by default)*: embeds images in the `.md` as
  `base64`. **For PDF**, it extracts embedded raster images (page by
  page, in "Images from page N" sections); previously, images were not
  extracted from PDFs at all. **For HTML/DOCX**, it keeps the images
  that are already embedded. The file becomes self-contained (the
  images show up in a viewer), but it grows a lot (one image adds
  hundreds of KB to megabytes of text). When it is off, there are no
  images, just the `![...]()` placeholder.
- **PDF tables** *(on by default)*: extracts tables from PDFs by their
  geometry (with pdfplumber) as clean GFM tables. Turn it off to use
  the plain MarkItDown text path, where tables may come out misaligned.
- **Skip SSL verification** *(off by default)*: turns off HTTPS
  certificate verification when converting a URL. You need this for
  internal hosts with a self-signed certificate. It removes protection
  against MITM attacks, so turn it on only for trusted addresses.
- **Formats**: which file types to convert when you choose a folder
  (all / only PDF / HTML / DOCX / XLSX). It has no effect on single
  files.
- **Output folder**: where to put the `.md` files. For files or
  archives uploaded through the browser and for URLs, the `.md` files
  are written to the path you enter; if the field is empty, the result
  is only downloaded (with the button on each file or as a combined
  `.zip`). In "From disk (in place)" mode this field is **ignored**:
  the `.md` is always written next to the source file (a folder is
  processed recursively), even if "Output folder" is filled in.

## Results

Each result row shows the file name across the full width at the top,
with the buttons and the path under it (long file names are not
truncated).

- **Preview**: renders the Markdown (tables, headings, code). The YAML
  front matter is collapsed into a "metadata (front matter)" block.
  The output is sanitized against XSS (DOMPurify).
- **↓**: download the finished `.md`.
- **→ path**: where the file was saved (in the "in place" and "Output
  folder" modes). Click the path to copy it to the clipboard.
- **Download all (.zip)**: a combined archive with all the `.md` files
  (in "Folder → ZIP" mode and for `.zip` uploads when no "Output
  folder" is set).
- If a file fails to convert, its row shows ❌ and the error message.
  The same mark appears for a file from an archive that couldn't be
  saved to the "Output folder" (a file already occupies the path, or
  the path leads outside the folder through a junction or symlink).
  The row shows the reason, and the `.md` itself is still available
  with the ↓ button.

## FAQ

- **I want to convert a whole folder "in place".** Use "Choose folder"
  (under "From disk"), right-click the folder in File Explorer →
  "Convert folder to Markdown", or run `tomd "C:\folder" -r` in a
  terminal.
- **I want a Markdown archive from an archive of PDFs.** Drop the
  `.zip` onto the drop zone, then click "Download all (.zip)" (it
  contains only `.md` files).
- **There are no images in the `.md`.** Turn on "Keep images" (but the
  file will get large).

---

## Русский

[English](#english) · **Русский**

Эта страница объясняет **каждую кнопку, галочку и поле** Web-GUI
(`tomd-gui`), чтобы не приходилось гадать. Если что-то непонятно прямо
в интерфейсе — наведите курсор на пункт: всплывёт короткая подсказка.

## Как запустить

- **Двойной клик по ярлыку «MD Converter»** на рабочем столе (создаёт
  `install.ps1`). Откроется браузер на `http://127.0.0.1:8765/`,
  чёрного окна терминала нет. Закрыли вкладку — сервер сам выключится
  примерно через минуту.
- Или из консоли в папке проекта: `tomd-gui` либо
  `python -m gui_server` (нужны GUI-зависимости: `pip install ".[gui]"`).

Сервер слушает только `127.0.0.1` (локально), проверяет заголовки
`Host` и `Origin` — сторонний сайт не может им управлять.

**Язык.** По умолчанию окно на английском. Кнопка RU рядом с кнопкой
темы (☾/☀) в правом верхнем углу переключает его на русский; в русском
окне та же кнопка называется EN и возвращает английский. Браузер
запоминает выбор. Пока выбора нет, окно открывается на языке сервера:
русский дают `md-converters --lang ru`, `tomd-gui --lang ru` или
переменная окружения `MD_CONVERTERS_LANG=ru`.

## Что можно подать на вход (5 способов)

| Способ | Что делает | Куда результат |
|--------|------------|----------------|
| **Перетащить / «Выбрать»** файлы в зону | Загрузка файлов в браузер, каждый → `.md` | Скачивание (кнопка ↓ у файла). Браузер не знает путь исходника, поэтому «на месте» так нельзя — для этого см. «С диска» |
| **Перетащить / выбрать архив** (`.zip`, `.7z`, `.tar`/`.tar.gz`) | Архив распаковывается на сервере, **каждый файл внутри** конвертируется в `.md` | Один `.zip` только с `.md` (кнопка «Скачать всё»), либо копия в «Папку вывода». Файлы видны по одному, каждый качается отдельно |
| **Поле URL + «Конвертировать»** | Тянет веб-страницу по ссылке → `.md` | Скачивание / «Папка вывода» |
| **«С диска (на месте)» → «Выбрать файлы…/папку…»** | Родной диалог ОС; путь берётся из него | `.md` пишется **рядом с исходником** (папка — рекурсивно). Ничего вводить вручную не надо |
| **«Папка → ZIP»** | Выбрать папку целиком в браузере | Один `.zip` с `.md` (структура подпапок сохраняется; очень большие папки входят частично — см. врезку ниже) |

> Поддерживаемые форматы файлов: PDF, HTML/HTM, DOCX, XLSX, PPTX, CSV,
> JSON, XML, EPUB, MSG (Outlook), IPYNB (Jupyter), RSS. Плюс архивы
> `.zip`, `.7z`, `.tar`/`.tar.gz`/`.tar.bz2`/`.tar.xz` с любыми из них
> внутри. **RAR не поддерживается** (нужен внешний проприетарный
> распаковщик).
>
> **Архив разворачивается, только если подан сам** — перетаскиванием,
> кнопкой «Выбрать» или как одиночный файл в «С диска». При обходе
> ПАПКИ (кнопка «Выбрать папку…», «Папка → ZIP», а также CLI
> `tomd -r`) архивы внутри пропускаются: папка сканируется по списку
> поддерживаемых форматов документов, архивных расширений там нет.
> В «Папка → ZIP» пропуск виден строкой-ошибкой у имени архива.
> Нужен архив из папки — подайте его отдельно.
>
> Внутри архива конвертируются файлы **поддерживаемых форматов**;
> прочее (`.txt`, картинки) и вложенные архивы пропускаются молча.
> Файлы, чьи имена различаются только регистром (`Report.csv` и
> `report.csv` — для Windows это одно имя), сохраняются оба: второй
> получает суффикс ` (2)`.
> Очень большая папка или архив (свыше 2000 файлов либо 300 МБ
> итоговых `.md`) войдёт в общий `.zip` частично — не вошедшие имена
> перечисляются в предупреждении, их надо конвертировать отдельно.
>
> Лимит загрузки — **100 МБ на файл**. Браузер предупреждает заранее;
> сервер обрывает загрузку файла больше лимита сразу, не дочитывая
> его, и отвечает ошибкой с причиной.

## Настройки (галочки и поля)

- **Перезаписать существующие** — перезаписывать существующий `.md`. Без
  галочки: если рядом уже лежит `.md`, файл **пропускается** (skip),
  чтобы не затереть.
- **Front-matter (метаданные)** *(по умолчанию вкл.)* — добавлять в начало
  `.md` служебную YAML-шапку: источник, дата конвертации, чем
  сконвертировано, число извлечённых PDF-таблиц и т.п. Выключите —
  получите чистый `.md` без шапки. Без шапки свой `.md` узнаётся только
  по имени: уже лежащий `.md` без шапки без «Перезаписать» пропускается,
  с ней — перезаписывается.
- **Сохранять изображения** *(по умолчанию выкл.)* — встраивать картинки
  в `.md` как `base64`. **Для PDF** извлекает встроенные растровые
  картинки (по страницам, секции «Картинки страницы N») — раньше
  PDF-картинки вообще не доставались. **Для HTML/DOCX** сохраняет уже
  встроенные. Файл становится **самодостаточным** (картинки видно во
  вьюере), **но размер сильно растёт** (одна картинка — сотни КБ —
  МБ текста). Выключено: картинок нет, плейсхолдер `![...]()`.
- **Таблицы в PDF** *(по умолчанию вкл.)* — извлекать таблицы из PDF по
  геометрии (через pdfplumber) — аккуратные GFM-таблицы. Выключите —
  обычный текстовый путь MarkItDown: таблицы могут «разъезжаться».
- **Без проверки SSL** *(по умолчанию выкл.)* — снять проверку
  HTTPS-сертификата при конвертации URL. Нужно для внутренних хостов с
  самоподписанным сертом. ⚠️ Снимает защиту от MITM — включайте только
  для доверенных адресов.
- **Форматы** — какие типы файлов конвертировать при выборе **папки**
  (все / только PDF / HTML / DOCX / XLSX). Для одиночных файлов не
  влияет.
- **Папка вывода** — куда класть `.md`. При **загрузке файлов/архива
  через браузер** и по **URL**: если указать путь — `.md` запишутся
  туда; если пусто — результат только скачивается (кнопкой по файлу или
  общим `.zip`). ⚠️ В режиме **«С диска (на месте)»** это поле
  **игнорируется** — там `.md` всегда пишется рядом с исходником (папка —
  рекурсивно), даже если «Папка вывода» заполнена.

## Результаты

Каждая строка результата: **имя файла** на всю ширину сверху, под ним —
**кнопки** и **путь** (имя длинного файла не обрезается).

- **Превью** — рендер Markdown (таблицы, заголовки, код). YAML-шапка
  свёрнута в блок «метаданные». Очистка от XSS (DOMPurify).
- **↓** — скачать готовый `.md`.
- **→ путь** — куда сохранён файл (для режимов «на месте» / «Папка
  вывода»). Клик по пути — копирует его в буфер обмена.
- **Скачать всё (.zip)** — общий архив со всеми `.md` (для режимов
  «Папка → ZIP» и загрузки `.zip`, когда «Папка вывода» не задана).
- Если файл не сконвертировался — строка с ❌ и текстом ошибки. Так же
  отмечается файл из архива, который не удалось сохранить в «Папку
  вывода» (путь занят файлом или уводит за её пределы через junction
  либо симлинк): причина в строке, сам `.md` доступен кнопкой ↓.

## Частые вопросы

- **Хочу сконвертировать целую папку «на месте»** → «Выбрать папку…»
  (на диске) или правый клик по папке в Проводнике → «Convert folder
  to Markdown» (после установки с `-Lang ru` – «Конвертировать папку в
  Markdown»), или в консоли `tomd "C:\папка" -r`.
- **Из архива PDF получить архив Markdown** → бросьте `.zip` в зону
  загрузки → «Скачать всё (.zip)» (внутри только `.md`).
- **Картинок нет в `.md`** → включите «Сохранять изображения» (но файл
  станет большим).
