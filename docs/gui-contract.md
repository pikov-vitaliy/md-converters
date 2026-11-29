# Функциональный контракт Web-GUI (для дизайнера)

Этот файл — «эталон» для редизайна `gui_static/index.html`. Визуал
можно менять как угодно, но **всё перечисленное ниже должно остаться**,
иначе сломается JS-логика. Бренд-стиль — по иконке: градиент
зелёный `#46E0A0` → индиго `#2E2A6E`, мотив «документ + стрелка вниз»
(см. `gui_static/logo.svg`).

## 1. Подключения (НЕ менять, строго same-origin)
```html
<script src="/static/marked.min.js"></script>
<script src="/static/purify.min.js"></script>
```
Никаких внешних CDN/шрифтов: приложение работает офлайн.

## 2. Инлайн `<script>` — оставить БЕЗ изменений
Весь блок логики сохранить как есть (можно переместить в конец body,
но не править). Функции, на которые он опирается:
`loadSettings, save, getFlags, checkSize, addResult, makeBtn, copyPath,
renderRow, convertFiles, convertURL, convertPicked, convertFolderZip,
downloadZip, readStream, flagsToForm, handleSSE, splitFrontMatter,
esc, showPreview, download`.

Исключение с 2.1.0 – языковой слой (п. 9): тексты, которые выводит
скрипт, идут на языке страницы, а запросы к `/api/` – через
`apiFetch`, который добавляет заголовок `X-Lang`. Словарь и функции
перевода (`I18N`, `currentLang`, `t`, `applyI18n`, `setLang`,
`apiFetch`) живут в отдельном `<script id="i18n">` перед библиотеками,
выбор языка до отрисовки – в `<script id="langBoot">` в `<head>`.
Функции из списка выше остаются функциями верхнего уровня:
`tests/test_gui_frontend.py` вырезает `getFlags` и `flagsToForm` из
страницы по тексту, начиная с `function имя(`.

## 3. id элементов — сохранить ВСЕ (JS обращается по id)
| id | что это |
|----|---------|
| `ver` | `<span>` для версии в шапке |
| `dropZone` | зона drag-and-drop (клик → открывает `fileInput`) |
| `fileInput` | `<input type=file multiple>` (скрытый) |
| `force`, `frontmatter`, `keepImages`, `pdfTables`, `insecureSsl` | чекбоксы настроек |
| `only` | `<select>` форматов |
| `outDir` | `<input type=text>` папки вывода |
| `urlInput` | `<input type=text>` для URL |
| `dirInput` | `<input type=file webkitdirectory multiple>` (скрытый) |
| `results` | контейнер строк-результатов |
| `previewSection` | блок превью (показывается/скрывается) |
| `previewTitle` | заголовок превью |
| `preview` | контейнер, куда рендерится Markdown |
| `themeToggle` | кнопка ☾/☀ светлой и тёмной темы (17.11.2026) |
| `langToggle` | кнопка языка рядом с `themeToggle`: `RU` в английском окне, `EN` в русском (2.1.0, п. 9) |

## 4. Обработчики-атрибуты — сохранить
- `onchange="save()"` — на 5 чекбоксах, `#only`, `#outDir`.
- `onclick="convertURL()"` — кнопка URL; `onkeydown` (Enter) на `#urlInput`.
- `onclick="convertPicked('files')"` и `onclick="convertPicked('folder')"`.
- кнопка «Папка → ZIP»: `onclick="document.getElementById('dirInput').click()"`.
- `#dropZone`: слушатели click/dragover/dragleave/drop (в JS) — сохранить
  структуру (клик по зоне = `fileInput.click()`, drop = `convertFiles`).
- атрибуты `multiple`, `webkitdirectory` у инпутов — сохранить.
- `title="…"` (подсказки) — текст можно улучшить, пункты не удалять.
  С 2.1.0 текст подсказок и подписей правится в словаре `I18N` (`en` и
  `ru`): скрипт перезаписывает им разметку при загрузке (п. 9).

## 5. CSS-классы, которые JS создаёт ДИНАМИЧЕСКИ — обязательно стилизовать
Строки результатов строит `renderRow()`/`addResult()`; без стилей они
будут «голые»:
`result-item`, `cell-name`, `cell-name .status`, `cell-name .name`,
`cell-actions`, `cell-meta`, `cell-path`, `result-note`, `btn`, `btn-sm`.
Превью (`#preview`) — marked рендерит туда Markdown; стилизовать
вложенные: `h1/h2/h3, p, table/th/td, code, pre, blockquote, a, img,
details/summary`.

## 6. Контракт SSE-событий (renderRow/handleSSE это потребляют)
`handleSSE(data)` получает JSON с полем `event` ∈
`start | done | error | zip | cancelled | complete`. Поля:
- `file` — имя/URL (показывается в строке);
- `status` — `ok | skip | fail | pending` (иконка);
- `preview` — текст Markdown для кнопки «Превью»;
- `download_id` — id для кнопки ↓ (`/api/download?dl_id=`);
- `output` — путь сохранённого `.md` (показать «→ путь», клик копирует);
- `error`, `log` — текст ошибки/лога;
- `note` — короткое пояснение для НЕ-ошибок (сейчас: почему файл
  пропущен при `status: skip`); показывается отдельной строкой под
  кнопками, лог в карточку не выводится;
- `zip_id`, `count`, `truncated` — для события `zip` (кнопка «Скачать всё»).

Тексты `error`, `note` и `log` приходят на языке запроса (п. 9).
Значения `event` и `status` – протокол, они не переводятся.

## 7. Данные настроек
`getFlags()` читает id из п.3 и шлёт во `FormData` (`flagsToForm`).
`save()`/`loadSettings()` хранят настройки в `localStorage` под ключом
`md-conv-settings`. Имена полей флагов: `force, frontmatter, keep_images,
pdf_tables, insecure_ssl, only, out_dir`. Булевы флаги уходят всегда,
и `false` тоже: без поля сервер подставляет свой default, а у
`frontmatter` он `True` — снятая галочка иначе не отключала бы шапку.
Не шлются только пустые `only`/`out_dir` (`null`).

## 8. Бренд
- Палитра: зелёный `#46E0A0` → синий `#3E5FB0` → индиго `#2E2A6E`
  (диагональ). Тёмный фон `#14152a`/`#1a1a2e`. Кнопки — фиолетовые
  (`#7f7fff`-семейство), зелёный — вторичный/успех.
- Логотип-мотив: `gui_static/logo.svg` (документ + стрелка вниз).
- Шрифт — системный (`-apple-system, system-ui, sans-serif`).
- Темы (17.11.2026, просьба автора): тёмная — прежняя палитра, светлая —
  набор токенов в `:root[data-theme="light"]` (и `prefers-color-scheme`
  без JS). Тема ставится скриптом в `<head>` до отрисовки: 20:00–07:00 —
  тёмная, днём — светлая; выбор кнопкой `themeToggle` хранится в
  `localStorage["mdc-theme"]` до ближайшей смены дня и ночи. Цвета — только
  через токены; текст на цветной кнопке — парным токеном
  (`--success-ink`), не литералом.
- Подвал `footer.app-footer`: © и автор (Vitaly Pikov – латиницей на
  обоих языках), лицензия MIT, ссылки на pikov.expert и GitHub.
  С 2.1.0 тексты подвала – из словаря `I18N` (п. 9).
- Логика темы — отдельная функция в конце инлайн-скрипта; функции из
  раздела 2 она не трогает.

## 9. Язык (с 2.1.0)
По умолчанию окно на английском, русский включается кнопкой
`#langToggle` рядом с кнопкой темы `#themeToggle`. Подпись кнопки –
язык, на который она переключит: `RU` в английском окне, `EN` в
русском.

- **Страница.** Выбор пользователя хранится в `localStorage["mdc-lang"]`
  (`en` или `ru`; чтение и запись – в `try/catch`). Без сохранённого
  выбора действует язык сервера: отдавая `index.html`, сервер заменяет
  атрибут `data-default-lang="en"` на корневом `<html>` своим языком.
  Туда попадает только `en` или `ru` из настроек сервера, значения из
  запроса – никогда. Нет и этого – `en`. Язык выбирается скриптом в
  `<head>` до отрисовки, вместе с ним меняется атрибут `<html lang>`.
- **Тексты.** Разметка написана по-английски, русский текст скрипт
  подставляет по ключам словаря `I18N` (в нём `en` и `ru`). Ключи
  стоят в атрибутах `data-i18n` (текст элемента), `data-i18n-html`
  (разметка внутри элемента), `data-i18n-title`, `data-i18n-aria-label`,
  `data-i18n-placeholder` и `data-i18n-empty` (пишет `data-empty` у
  `#results`). При редизайне эти атрибуты сохранить; новый текст –
  новый ключ, сразу в `en` и в `ru`. Значения подстановок строки,
  которую строит скрипт (число файлов архива), лежат в
  `data-i18n-vars` (JSON), чтобы смена языка переписала строку с
  ними же. Пока русский текст не подставлен, `<html>` несёт класс
  `i18n-pending` (страница скрыта, без мелькания английского).
  Превью вызывает `DOMPurify.sanitize(..., {ALLOW_DATA_ATTR:
  false})`: атрибуты `data-*` чужого документа иначе приняла бы за
  свои ключи смена языка и переписала бы его текст. Словарь и
  разметку сверяет `tools/i18n_check.py`.
- **Запросы.** Каждый `fetch` к `/api/` шлёт заголовок `X-Lang` с
  текущим языком страницы. Адреса, которые открываются без `fetch`
  (скачивание через `window.open`), несут язык параметром `lang`.
- **Сервер.** Язык запроса – заголовок `X-Lang` (`en` или `ru`), иначе
  параметр запроса `lang`, иначе язык сервера по умолчанию: флаг
  `--lang en|ru` при запуске окна (`tomd-gui --lang ru`), иначе
  переменная окружения `MD_CONVERTERS_LANG`, иначе `en`. Чужое значение
  (`de`) считается отсутствующим. Язык выставляется в одном месте:
  ASGI-middleware `_LangMiddleware`, внешняя для всех остальных,
  оборачивает в `md_i18n.use_lang(...)` весь запрос, включая потоковый
  ответ SSE и отказы 403 и 413.
- **Работник.** Дочерний процесс конвертации
  (`_convert_file_subprocess` / `_worker_convert` в `convert_to_md.py`)
  получает язык явно – полем `lang` в `_worker_payload` – и работает
  под `md_i18n.use_lang(...)`. Поэтому `log` и тексты, которые ядро
  вставляет в сам `.md` (заглушки картинок, `### Images from page N`),
  идут на языке запроса.
