<#
.SYNOPSIS
    Installer for the Markdown converters (tomd / pdf2md / html2md).
    Установщик комплекта конвертеров в Markdown (tomd / pdf2md / html2md).

.DESCRIPTION
    The installer does the following:
      1) finds Python (or tells you where to download it);
      2) installs this copy of md-converters and its dependencies
         (MarkItDown for PDF, Word, Excel, etc.);
      3) adds the tomd / pdf2md / html2md commands to your PowerShell profile,
         pointing to the folder this script is run FROM;
      4) OPTIONALLY (after your explicit consent or with the -Menu flag)
         adds a "Convert to Markdown" item to:
         - the File Explorer Send to menu;
         - the "Open with" submenu in Win11 22H2+;
         - "Show more options" in Win11 / the context menu in Win10.
         All entries go to HKCU, no admin rights needed.
      5) Runs a smoke test on a sample file.

    The script is idempotent: you can run it again, and old entries
    are replaced cleanly.

    Установщик делает следующее:
      1) находит Python (или подсказывает, где скачать);
      2) ставит текущий комплект md-converters и его зависимости
         (MarkItDown для PDF, Word, Excel и др.);
      3) прописывает команды tomd / pdf2md / html2md в профиль PowerShell,
         указывая на ту папку, ИЗ КОТОРОЙ запущен этот скрипт;
      4) ОПЦИОНАЛЬНО (после явного согласия пользователя или флага -Menu)
         добавляет пункт «Конвертировать в Markdown» в:
         - Send to Проводника;
         - подменю "Open with" в Win11 22H2+;
         - "Show more options" в Win11 / прямое меню в Win10.
         Все записи — в HKCU, без админ-прав.
      5) Прогоняет смоук-тест на примере.

    Скрипт идемпотентен: можно запускать повторно, старые записи
    корректно перетираются.

.PARAMETER Menu
    Add the File Explorer context menu items without asking.
    Useful for scripts/CI where the choice is already made.

    Добавить пункты в контекстное меню Проводника без интерактивного
    вопроса. Полезно для скриптов/CI, где пользователь уже решил.

.PARAMETER NoMenu
    Do NOT add context menu items and do NOT ask; items added by an
    earlier install are removed.
    Useful for CI and minimal installs.

    НЕ добавлять пункты в контекстное меню и НЕ задавать вопрос;
    пункты, добавленные прежней установкой, снимаются.
    Полезно для CI и минимальной установки.

.PARAMETER Lang
    Language of messages and menu items: en (default) or ru.
    Without -Lang, the MD_CONVERTERS_LANG environment variable is used
    if it is set.

    Язык сообщений и пунктов меню: en (по умолчанию) или ru.
    Без -Lang берётся переменная окружения MD_CONVERTERS_LANG, если
    она задана.

.EXAMPLE
    pwsh -ExecutionPolicy Bypass -File .\install.ps1
    # Interactive mode: asks about the context menu after installing.
    # Интерактивный режим: после установки спросит про контекстное меню.

.EXAMPLE
    pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Menu
    # Install and add the context menu items right away.
    # Установить + сразу добавить пункты в контекстное меню.

.EXAMPLE
    pwsh -ExecutionPolicy Bypass -File .\install.ps1 -NoMenu
    # Install the commands only; remove previously added menu items
    # and do not create new ones.
    # Установить только команды; удалить ранее добавленные пункты
    # и не создавать новые.

.EXAMPLE
    pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Lang ru
    # The same installation with Russian messages and menu items.
    # То же по-русски: сообщения и пункты меню.
#>

[CmdletBinding(PositionalBinding = $false)]
param(
    [switch]$Menu,
    [switch]$NoMenu,
    [string]$Lang
)

$ErrorActionPreference = 'Stop'

# Без этого в Windows-консоли PowerShell-сообщения на кириллице идут
# в OEM-кодировке и превращаются в «кракозябры». Ставим UTF-8 для текущего
# процесса, чтобы Write-Host ниже читался нормально.
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $PSDefaultParameterValues['Out-File:Encoding'] = 'utf8'
} catch {}

# --- 0) Язык сообщений ----------------------------------------------------
# Английский по умолчанию, русский – -Lang ru или MD_CONVERTERS_LANG=ru,
# как у tomd и окна (md_i18n.py); -Lang выше окружения. Тесты исполняют
# этот блок отдельно.
#
# Windows PowerShell 5.1 должен разобрать весь файл и выполнить код до
# проверки версии, чтобы показать подсказку про pwsh. Поэтому файл в
# UTF-8 с BOM (без BOM 5.1 читает кириллицу как ANSI и падает на разборе)
# и без синтаксиса только для 7.x.
function ConvertTo-MdLang([string]$Value) {
    # 'RU', 'ru-RU', 'ru_RU.UTF-8' -> 'ru', как md_i18n.normalize().
    $head = ($Value.Trim().ToLowerInvariant().Replace('_', '-') -split '[-.]')[0]
    if ($head -in @('en', 'ru')) { return $head }
    return $null
}
function Select-Lang([string]$En, [string]$Ru) {
    if ($script:uiLang -eq 'ru') { return $Ru }
    return $En
}
# Не $lang: имена переменных в PowerShell без учёта регистра, $lang и
# параметр $Lang – одна переменная.
$uiLang = ConvertTo-MdLang $env:MD_CONVERTERS_LANG
if (-not $uiLang) { $uiLang = 'en' }
if ($PSBoundParameters.ContainsKey('Lang')) {
    # Явный -Lang – целиком en или ru (регистр не важен), как --lang у
    # tomd. Разбор локалей вида ru_RU.UTF-8 – только для переменной
    # окружения: иначе «-Lang ru.pdf» тихо включал русский. Проверка
    # по факту передачи, а не по значению: явно пустой -Lang '' – тоже
    # ошибка, а не язык окружения.
    $chosen = $Lang.Trim().ToLowerInvariant()
    if ($chosen -notin @('en', 'ru')) {
        Write-Host (Select-Lang "-Lang requires en or ru." "Параметру -Lang нужно значение en или ru.") -ForegroundColor Red
        exit 1
    }
    $uiLang = $chosen
}

# Скрипту нужен PowerShell 7.2+: -Encoding utf8BOM/utf8NoBOM и поведение
# stderr нативных команд в 5.1 другие, а профиль 5.1 — вообще другой файл.
# Подсказка с командой повторяет -Lang ru: иначе повторный запуск шёл бы
# по-английски.
if ($PSVersionTable.PSVersion -lt [version]'7.2') {
    Write-Host (Select-Lang "PowerShell 7.2+ (pwsh) is required. Run:" "Нужен PowerShell 7.2+ (pwsh). Запустите так:") -ForegroundColor Red
    Write-Host ("  pwsh -ExecutionPolicy Bypass -File .\install.ps1" + (Select-Lang '' ' -Lang ru'))
    Write-Host (Select-Lang "If pwsh is not installed: winget install Microsoft.PowerShell" "Если pwsh не установлен: winget install Microsoft.PowerShell")
    exit 1
}

# -Menu и -NoMenu несовместимы — это явная ошибка пользователя, а не молча.
if ($Menu -and $NoMenu) {
    Write-Host (Select-Lang "-Menu and -NoMenu cannot be used together. Choose one." "Флаги -Menu и -NoMenu несовместимы. Выберите один.") -ForegroundColor Red
    exit 1
}

# Папка комплекта = там, где лежит этот скрипт (работает после переноса).
$kit = $PSScriptRoot
Write-Host (Select-Lang "=== Installing the Markdown converters ===" "=== Установка конвертеров в Markdown ===") -ForegroundColor Cyan
Write-Host (Select-Lang "md-converters folder: $kit`n" "Папка комплекта: $kit`n")

# --- Проверяем, что рядом лежит основной скрипт ---------------------------
if (-not (Test-Path (Join-Path $kit 'convert_to_md.py'))) {
    Write-Host (Select-Lang "convert_to_md.py not found next to install.ps1. Copy the whole folder." "Не найден convert_to_md.py рядом с install.ps1. Скопируйте всю папку.") -ForegroundColor Red
    exit 1
}

# --- 1) Ищем Python -------------------------------------------------------
function Test-Python314([string]$exe) {
    # Проект только под Python 3.14: requires-python ">=3.14,<3.15".
    & $exe -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 14) else 1)" 2>$null
    return ($LASTEXITCODE -eq 0)
}

function Find-Python {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        try {
            $path = & py -3.14 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $path) { return $path.Trim() }
        } catch {}
    }
    foreach ($name in @('python3.14', 'python', 'python3')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        # Пропускаем заглушку из Microsoft Store и чужие версии Python.
        if ($cmd -and $cmd.Source -and $cmd.Source -notmatch 'WindowsApps' -and
            (Test-Python314 $cmd.Source)) {
            return $cmd.Source
        }
    }
    return $null
}

$python = Find-Python
if (-not $python) {
    Write-Host (Select-Lang "Python 3.14 not found." "Python 3.14 не найден.") -ForegroundColor Red
    Write-Host (Select-Lang "Download Python 3.14 from https://www.python.org/downloads/" "Скачайте Python 3.14 с https://www.python.org/downloads/")
    Write-Host (Select-Lang "During setup, be sure to check 'Add python.exe to PATH'," "При установке обязательно поставьте галочку 'Add python.exe to PATH',")
    Write-Host (Select-Lang "then run install.ps1 again." "затем запустите install.ps1 ещё раз.")
    exit 1
}
Write-Host (Select-Lang "Found Python: $python" "Python найден: $python") -ForegroundColor Green
& $python --version

# --- 2) Ставим комплект и зависимости -------------------------------------
# Диапазон MarkItDown закреплен в pyproject.toml; ставим именно локальный
# пакет, чтобы на машине была та же версия md-converters, что и в репозитории.
Write-Host (Select-Lang "`nInstalling md-converters from this folder..." "`nУстанавливаю md-converters из текущей папки...") -ForegroundColor Cyan
& $python -m pip install --upgrade pip
# Код pip проверяем ОТДЕЛЬНО от импорта: импорт ранее стоявших модулей
# проходил и затирал $LASTEXITCODE, так что после упавшей установки
# печаталось «Комплект установлен.» — со старой версией пакета.
& $python -m pip install --upgrade $kit
$installed = ($LASTEXITCODE -eq 0)
if ($installed) {
    & $python -c "import convert_to_md, markitdown" 2>$null
    $installed = ($LASTEXITCODE -eq 0)
}
if (-not $installed) {
    # Системный Python без прав на site-packages — пробуем профиль.
    Write-Host (Select-Lang "Could not install to site-packages, retrying with --user..." "Не вышло в site-packages, пробую установку с --user...") -ForegroundColor Yellow
    & $python -m pip install --user --upgrade $kit
    $installed = ($LASTEXITCODE -eq 0)
    if ($installed) {
        & $python -c "import convert_to_md, markitdown" 2>$null
        $installed = ($LASTEXITCODE -eq 0)
    }
}
if (-not $installed) {
    Write-Host (Select-Lang "Could not install or import md-converters." "Не удалось установить/импортировать md-converters.") -ForegroundColor Red
    Write-Host (Select-Lang "Check your internet connection and try manually:" "Проверьте интернет и попробуйте вручную:") -ForegroundColor Red
    Write-Host "  `"$python`" -m pip install --upgrade `"$kit`""
    exit 1
}
Write-Host (Select-Lang "md-converters installed." "Комплект установлен.") -ForegroundColor Green

# --- 3) Прописываем команды в профиль PowerShell --------------------------
$profilePath = $PROFILE
$profileDir  = Split-Path $profilePath
if (-not (Test-Path $profileDir))  { New-Item -ItemType Directory -Force $profileDir | Out-Null }
if (-not (Test-Path $profilePath)) { New-Item -ItemType File -Force $profilePath | Out-Null }

# Убираем прежний блок и любые ранее прописанные строки наших команд.
$old   = @(Get-Content $profilePath -ErrorAction SilentlyContinue)
$clean = New-Object System.Collections.Generic.List[string]
$inBlock = $false
foreach ($line in $old) {
    if ($line -match '#\s*>>> md-converters >>>') { $inBlock = $true;  continue }
    if ($line -match '#\s*<<< md-converters <<<') { $inBlock = $false; continue }
    if ($inBlock) { continue }
    if ($line -match '^\s*function\s+(tomd|pdf2md|html2md)\b') { continue }
    if ($line -match '^\s*Set-Alias\s+(htmltomd|pdftomd)\b') { continue }
    if ($line -match '^\s*#\s*Конвертер(ы)? .*Markdown') { continue }
    $clean.Add($line)
}

# Пути в профиль — литералами в одинарных кавычках. В двойных PowerShell
# при каждом запуске профиля заново раскрывал бы `$имя` из пути
# («C:\папка $null» превращалась в «C:\папка »). Escape-функция удваивает
# и ', и типографские ‘ ’ — PowerShell их тоже считает кавычками.
$q = [System.Management.Automation.Language.CodeGeneration]
$pyLit  = "'" + $q::EscapeSingleQuotedStringContent($python) + "'"
$cliLit = "'" + $q::EscapeSingleQuotedStringContent("$kit\convert_to_md.py") + "'"
$note = Select-Lang "# Markdown converters (md-converters). Added by install.ps1, do not edit." "# Конвертеры в Markdown (md-converters). Прописано install.ps1 — не редактируйте."
$block = @"
# >>> md-converters >>>
$note
function tomd    { & $pyLit $cliLit @args }
function pdf2md  { & $pyLit $cliLit --only pdf @args }
function html2md { & $pyLit $cliLit --only html,htm @args }
Set-Alias pdftomd  pdf2md
Set-Alias htmltomd html2md
# <<< md-converters <<<
"@

$body = ($clean -join "`r`n").TrimEnd()
$content = if ($body) { "$body`r`n`r`n$block`r`n" } else { "$block`r`n" }
Set-Content -Path $profilePath -Value $content -Encoding utf8BOM

Write-Host (Select-Lang "`nAdded the tomd / pdf2md / html2md commands to your profile:" "`nКоманды tomd / pdf2md / html2md прописаны в профиль:") -ForegroundColor Green
Write-Host "  $profilePath"

# --- 4) Контекстное меню Проводника — по решению пользователя -------------
# В Windows 11 22H2+ сокращённое меню рендерит в верхней части только
# нативные shell extensions. Простая запись в HKCU\...\shell\... на Win11 24H2
# видна только в "Show more options". Чтобы пункт попал в видимую часть
# (а именно — в подменю "Open with", как у WinRAR/VS Code/Notepad++),
# регистрируем .cmd как "приложение" в HKCU\Software\Classes\Applications\
# и вешаем на него shell-команду. Плюс оставляем запись в \* для случая
# Win10 и для тех, кто пользуется "Show more options" в Win11.
#
# ВАЖНО: пункт в Send to + реестр — это изменение системного состояния.
# Без явного согласия пользователя установщик их НЕ создаёт. Режимы:
#   -Menu    — добавить, без вопроса.
#   -NoMenu  — не добавлять (прежние снимаются), без вопроса.
#   (без флагов) — спросить интерактивно.

# Пункты меню – на языке установки. Имя ярлыка Send to и есть текст
# пункта в «Отправить», поэтому прежний ярлык ищем и снимаем под обоими
# именами: иначе после переустановки на другом языке (и даже с -NoMenu)
# остался бы второй пункт. До -Lang ярлык был только русским.
$menuTitles = [ordered]@{ en = 'Convert to Markdown'; ru = 'Конвертировать в Markdown' }
$menuTitle  = $menuTitles[$uiLang]
$sendToLnks = @($menuTitles.Values | ForEach-Object {
    Join-Path $env:APPDATA "Microsoft\Windows\SendTo\$_.lnk"
})

# Разыскиваем уже существующие записи — используется для самопроверки
# (на пустой машине их быть не должно).
$existingMenuItems = @(
    $sendToLnks | ForEach-Object { Test-Path -LiteralPath $_ }
    (Test-Path -LiteralPath 'Registry::HKEY_CURRENT_USER\Software\Classes\*\shell\ConvertToMarkdown')
    (Test-Path -LiteralPath 'Registry::HKEY_CURRENT_USER\Software\Classes\Applications\sendto-convert.cmd')
)
$anyExisting = $existingMenuItems -contains $true

$installMenu = $false
if ($Menu) {
    $installMenu = $true
} elseif ($NoMenu) {
    $installMenu = $false
} else {
    # Интерактивный вопрос.
    Write-Host ""
    Write-Host (Select-Lang "Add items to the File Explorer context menu?" "Хотите добавить пункты в контекстное меню Проводника?") -ForegroundColor Cyan
    Write-Host (Select-Lang "  This will create:" "  Будет создано:")
    Write-Host (Select-Lang "    - Send to shortcut:  Convert to Markdown" "    - Ярлык в Send to:  Конвертировать в Markdown")
    Write-Host (Select-Lang "    - Open with submenu:  Convert to Markdown (Win11 22H2+)" "    - Подменю Open with:  Конвертировать в Markdown (Win11 22H2+)")
    Write-Host (Select-Lang "    - Show more options:  Convert to Markdown (Win11) /" "    - Show more options:  Конвертировать в Markdown (Win11) /")
    Write-Host (Select-Lang "      context menu (Win10)" "      прямое меню (Win10)")
    Write-Host (Select-Lang "  All entries go to HKCU, no admin rights needed. To remove them later," "  Все записи — в HKCU, без админ-прав. Позже можно удалить,")
    Write-Host (Select-Lang "  reinstall with -NoMenu." "  переустановив с -NoMenu.")
    if ($anyExisting) {
        Write-Host (Select-Lang "  Existing entries found; they will be recreated." "  Найдены существующие записи — будут пересозданы.") -ForegroundColor Yellow
    }
    $answer = Read-Host (Select-Lang "  Add them? [Y/n]" "  Добавить? [Y/n]")
    # Пустой ответ = Y (по умолчанию добавляем). 'n' / 'N' / 'no' / 'нет' = не добавлять.
    if ([string]::IsNullOrWhiteSpace($answer)) {
        $installMenu = $true
    } else {
        $installMenu = $answer -in @('y', 'Y', 'yes', 'Yes', 'YES', 'д', 'Д', 'да', 'Да', 'ДА')
    }
    Write-Host ""
}

# --- 4-pre) Подготовительная фаза: снять все наши записи, если были ----
# Это выполняется ВСЕГДА, независимо от того, добавляем мы сейчас или
# снимаем — идемпотентность: повторная установка с любым режимом должна
# оставить систему в согласованном состоянии.
$shellKey = 'Registry::HKEY_CURRENT_USER\Software\Classes\*\shell\ConvertToMarkdown'
$appBase  = 'Registry::HKEY_CURRENT_USER\Software\Classes\Applications\sendto-convert.cmd'
$finalLnk = Join-Path $env:APPDATA "Microsoft\Windows\SendTo\$menuTitle.lnk"
# Пункты для ПАПОК (правый клик по папке и по фону папки) — рекурсивно.
$dirKey = 'Registry::HKEY_CURRENT_USER\Software\Classes\Directory\shell\ConvertToMarkdown'
$bgKey  = 'Registry::HKEY_CURRENT_USER\Software\Classes\Directory\Background\shell\ConvertToMarkdown'
if (Test-Path -LiteralPath $shellKey) { Remove-Item -LiteralPath $shellKey -Recurse -Force }
if (Test-Path -LiteralPath $appBase)  { Remove-Item -LiteralPath $appBase  -Recurse -Force }
foreach ($oldLnk in $sendToLnks) {
    if (Test-Path -LiteralPath $oldLnk) { Remove-Item -LiteralPath $oldLnk -Force }
}
if (Test-Path -LiteralPath $dirKey)   { Remove-Item -LiteralPath $dirKey   -Recurse -Force }
if (Test-Path -LiteralPath $bgKey)    { Remove-Item -LiteralPath $bgKey    -Recurse -Force }

if ($installMenu) {
    $cmdPath = Join-Path $kit 'sendto-convert.cmd'
    # Своя иконка convert.ico (лежит рядом с install.ps1). Используем её
    # во всех трёх местах — Send to, \* \shell, Applications\... — чтобы
    # везде был один и тот же значок. До генерации собственного .ico
    # использовался $python,0, но он тянул за собой жёлтую иконку
    # Python и не подходил по смыслу.
    # Реестр Windows и .lnk IconLocation ожидают "path,index";
    # для .ico индекс = 0.
    $iconFile  = Join-Path $kit 'convert.ico'
    $iconValue = "$iconFile,0"
    if (-not (Test-Path -LiteralPath $iconFile)) {
        Write-Host (Select-Lang "convert.ico not found, using the Python icon." "Не найден convert.ico, использую иконку Python.") -ForegroundColor Yellow
        $iconValue = "$python,0"
    }
    $cmdLine = '"' + $cmdPath + '" "%1"'
    # Пункты меню конвертируют на языке установки. Русский .cmd задаёт
    # MD_CONVERTERS_LANG=ru, только если переменной нет: заданная
    # пользователем главнее. Английский .cmd прежний.
    $cmdLang = ''
    if ($uiLang -eq 'ru') {
        $cmdLang = 'if not defined MD_CONVERTERS_LANG set "MD_CONVERTERS_LANG=ru"' + "`r`n"
    }
    $cmdText = @"
@echo off
chcp 65001 >nul
${cmdLang}"$python" "$kit\convert_to_md.py" %*
echo.
pause
"@
    try {
        Set-Content -Path $cmdPath -Value $cmdText -Encoding utf8NoBOM
    } catch {
        Write-Host (Select-Lang "Could not create $cmdPath (non-critical): $_" "Не удалось создать $cmdPath (не критично): $_") -ForegroundColor Yellow
    }

    # --- 4-1) Send to -----------------------------------------------------
    try {
        # WScript.Shell теряет кириллицу в ИМЕНИ .lnk (downconvert в ANSI),
        # поэтому создаём по латинскому пути, затем переименовываем (Unicode).
        $sendTo = Join-Path $env:APPDATA 'Microsoft\Windows\SendTo'
        if (-not (Test-Path -LiteralPath $sendTo)) {
            New-Item -ItemType Directory -Force -Path $sendTo | Out-Null
        }
        $tmpLnk = Join-Path $sendTo '_md_convert_tmp.lnk'
        if (Test-Path -LiteralPath $tmpLnk) {
            Remove-Item -LiteralPath $tmpLnk -Force
        }
        $ws  = New-Object -ComObject WScript.Shell
        $lnk = $ws.CreateShortcut($tmpLnk)
        $lnk.TargetPath       = $cmdPath
        $lnk.WorkingDirectory = $kit
        # Для Send to Explorer читает именно .lnk, а не DefaultIcon
        # из Applications\..., поэтому IconLocation задаём явно.
        $lnk.IconLocation     = $iconValue
        $lnk.Save()
        $check = $ws.CreateShortcut($tmpLnk)
        $badFields = @()
        if ($check.TargetPath -ine $cmdPath) { $badFields += 'TargetPath' }
        if ($check.IconLocation -ine $iconValue) { $badFields += 'IconLocation' }
        if ($badFields.Count -gt 0) {
            throw (Select-Lang "shortcut was created incorrectly: $($badFields -join ', ')" "ярлык создан некорректно: $($badFields -join ', ')")
        }
        Move-Item -LiteralPath $tmpLnk -Destination $finalLnk -Force
        Write-Host (Select-Lang "Added 'Send to > Convert to Markdown'." "Пункт «Отправить → Конвертировать в Markdown» добавлен.") -ForegroundColor Green
    } catch {
        Write-Host (Select-Lang "Could not add the Send to item (non-critical): $_" "Не удалось добавить пункт в Send to (не критично): $_") -ForegroundColor Yellow
    }

    # --- 4-2) \* \shell — для Win10 и "Show more options" в Win11 -------
    $shellCmd  = "$shellKey\command"
    try {
        New-Item -Path $shellKey -Force | Out-Null
        Set-ItemProperty -LiteralPath $shellKey -Name '(default)' -Value $menuTitle
        Set-ItemProperty -LiteralPath $shellKey -Name 'Icon'      -Value $iconValue
        Set-ItemProperty -LiteralPath $shellKey -Name 'Position'  -Value 'Middle'
        New-Item -Path $shellCmd -Force | Out-Null
        Set-ItemProperty -LiteralPath $shellCmd -Name '(default)' -Value $cmdLine
        Write-Host (Select-Lang "Added 'Convert to Markdown' to 'Show more options'." "Пункт «Конвертировать в Markdown» добавлен в 'Show more options'.") -ForegroundColor Green
    } catch {
        Write-Host (Select-Lang "Could not add the item to 'Show more options' (non-critical): $_" "Не удалось добавить пункт в 'Show more options' (не критично): $_") -ForegroundColor Yellow
    }

    # --- 4-2b) Directory — правый клик по ПАПКЕ: конвертировать всё ------
    # рекурсивно, .md рядом с каждым исходником (то, что неудобно делать
    # через браузерный GUI: тот не знает реальных путей файлов).
    $folderTitle = Select-Lang 'Convert folder to Markdown' 'Конвертировать папку в Markdown'
    $dirCmd = '"' + $cmdPath + '" -r "%1"'   # %1 — выбранная папка
    $bgCmd  = '"' + $cmdPath + '" -r "%V"'   # %V — текущая папка (фон)
    try {
        foreach ($pair in @(@($dirKey, $dirCmd), @($bgKey, $bgCmd))) {
            $key = $pair[0]; $cmd = $pair[1]
            New-Item -Path $key -Force | Out-Null
            Set-ItemProperty -LiteralPath $key -Name '(default)' -Value $folderTitle
            Set-ItemProperty -LiteralPath $key -Name 'Icon'      -Value $iconValue
            New-Item -Path "$key\command" -Force | Out-Null
            Set-ItemProperty -LiteralPath "$key\command" -Name '(default)' -Value $cmd
        }
        Write-Host (Select-Lang "Added 'Convert folder to Markdown' (right-click a folder)." "Пункт «Конвертировать папку в Markdown» добавлен (ПКМ по папке).") -ForegroundColor Green
    } catch {
        Write-Host (Select-Lang "Could not add the folder item (non-critical): $_" "Не удалось добавить пункт для папок (не критично): $_") -ForegroundColor Yellow
    }

    # --- 4-3) Applications\... — для подменю "Open with" в Win11 ---------
    $appName  = "$appBase\shell\ConvertToMarkdown"
    $appCmd   = "$appName\command"
    $appInfo  = "$appBase\DefaultIcon"
    $appTypes = "$appBase\SupportedTypes"
    try {
        New-Item -Path $appBase -Force | Out-Null
        # FriendlyAppName — это то, что увидит пользователь в подменю "Open with".
        Set-ItemProperty -LiteralPath $appBase -Name 'FriendlyAppName' -Value $menuTitle
        # ApplicationCompany — на случай, если Explorer его показывает.
        Set-ItemProperty -LiteralPath $appBase -Name 'ApplicationCompany' -Value 'md-converters'
        # Иконка приложения.
        New-Item -Path $appInfo -Force | Out-Null
        Set-ItemProperty -LiteralPath $appInfo -Name '(default)' -Value $iconValue
        # SupportedTypes — маски расширений, на которые "Open with" предложит
        # наш пункт. Регистрируем все, что умеет утилита.
        New-Item -Path $appTypes -Force | Out-Null
        '.pdf','.html','.htm','.docx','.xlsx','.pptx','.csv','.json','.xml','.epub','.msg','.ipynb','.rss' |
            ForEach-Object { Set-ItemProperty -LiteralPath $appTypes -Name $_ -Value '' }
        # Сама команда.
        New-Item -Path $appName -Force | Out-Null
        Set-ItemProperty -LiteralPath $appName -Name '(default)' -Value $menuTitle
        Set-ItemProperty -LiteralPath $appName -Name 'Icon'      -Value $iconValue
        New-Item -Path $appCmd -Force | Out-Null
        Set-ItemProperty -LiteralPath $appCmd -Name '(default)' -Value $cmdLine
        Write-Host (Select-Lang "Added 'Convert to Markdown' to the 'Open with' submenu." "Пункт «Конвертировать в Markdown» добавлен в подменю 'Open with'.") -ForegroundColor Green
    } catch {
        Write-Host (Select-Lang "Could not add the item to 'Open with' (non-critical): $_" "Не удалось добавить пункт в 'Open with' (не критично): $_") -ForegroundColor Yellow
    }
} else {
    Write-Host (Select-Lang "Context menu items were not added (as requested). To add them:" "Пункты в контекстное меню не добавлены (по запросу). Для добавления:") -ForegroundColor Yellow
    Write-Host ("  pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Menu" + (Select-Lang '' ' -Lang ru')) -ForegroundColor Yellow
}

# --- 5) Смоук-тест --------------------------------------------------------
$sample = Join-Path $kit 'examples\sample-report.html'
if (Test-Path $sample) {
    Write-Host (Select-Lang "`nRunning a test conversion of the sample file..." "`nПроверочная конвертация примера...") -ForegroundColor Cyan
    # Без Out-Host: иначе PowerShell забирает stdout Python в свой pipeline
    # и кириллица идёт через его кодировку. С reconfigure() в convert_to_md.py
    # прямой вывод идёт как UTF-8.
    # Язык конвертации – язык установки. Переменную возвращаем: запуск
    # .\install.ps1 из открытой сессии идёт в её процессе.
    $prevLang = $env:MD_CONVERTERS_LANG
    $env:MD_CONVERTERS_LANG = $uiLang
    try {
        & $python (Join-Path $kit 'convert_to_md.py') $sample --force
    } finally {
        $env:MD_CONVERTERS_LANG = $prevLang
    }
}

# --- 6) Ярлык Web-GUI (если установлен fastapi) --------------------------
$hasGui = & $python -c "import fastapi; print('ok')" 2>$null
if ($LASTEXITCODE -eq 0 -and $hasGui -eq 'ok') {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $guiLnk = Join-Path $desktop 'MD Converter.lnk'
    try {
        $ws2 = New-Object -ComObject WScript.Shell
        $sc2 = $ws2.CreateShortcut($guiLnk)
        # pythonw.exe — без чёрного консольного окна (python.exe его
        # всегда рисует и пугает пользователей). gui_server.main()
        # переживает отсутствие stdout под pythonw.
        $pythonw = $python -replace 'python\.exe$', 'pythonw.exe'
        if (-not (Test-Path -LiteralPath $pythonw)) { $pythonw = $python }
        $sc2.TargetPath       = $pythonw
        # Окно с ярлыка – на языке установки. Флаг главнее переменной
        # MD_CONVERTERS_LANG, заданной позже, а выбор кнопкой RU/EN в
        # окне главнее флага (docs/gui-contract.md, п. 9).
        $sc2.Arguments        = '-m gui_server' + (Select-Lang '' ' --lang ru')
        $sc2.WorkingDirectory = $kit
        $sc2.IconLocation     = $iconValue
        $sc2.Save()
        Write-Host (Select-Lang "`nCreated the 'MD Converter' shortcut on the desktop." "`nЯрлык «MD Converter» создан на рабочем столе.") -ForegroundColor Green
    } catch {
        Write-Host (Select-Lang "Could not create the GUI shortcut (non-critical): $_" "Не удалось создать ярлык GUI (не критично): $_") -ForegroundColor Yellow
    }
} else {
    Write-Host (Select-Lang "`nWeb GUI (fastapi) is not installed; shortcut not created." "`nWeb-GUI (fastapi) не установлен — ярлык не создан.") -ForegroundColor Yellow
    Write-Host (Select-Lang "To install the GUI:  pip install `".[gui]`"" "Установка GUI:  pip install `".[gui]`"") -ForegroundColor Cyan
}

Write-Host (Select-Lang "`n=== Done! ===" "`n=== Готово! ===") -ForegroundColor Green
Write-Host (Select-Lang "Open a NEW PowerShell window (or run:  . `$PROFILE )" "Откройте НОВОЕ окно PowerShell (или выполните:  . `$PROFILE )")
Write-Host (Select-Lang "Commands:  tomd  (any format),  pdf2md,  html2md" "Команды:  tomd  (любой формат),  pdf2md,  html2md")
if ($installMenu) {
    Write-Host (Select-Lang "In File Explorer:" "В Проводнике:")
    Write-Host (Select-Lang "  - Send to: 'Convert to Markdown'" "  - Send to: «Конвертировать в Markdown»")
    Write-Host (Select-Lang "  - Open with (Win11 22H2+): 'Convert to Markdown'" "  - Open with (Win11 22H2+): «Конвертировать в Markdown»")
    Write-Host (Select-Lang "  - Show more options (Win11) / context menu (Win10):" "  - Show more options (Win11) / прямое меню (Win10):")
    Write-Host (Select-Lang "    'Convert to Markdown'" "    «Конвертировать в Markdown»")
    Write-Host (Select-Lang "  - Right-click a FOLDER (or empty space inside it):" "  - ПКМ по ПАПКЕ (или по фону внутри неё):")
    Write-Host (Select-Lang "    'Convert folder to Markdown': recursive, .md next to each file" "    «Конвертировать папку в Markdown» — рекурсивно, .md рядом")
}
# Команда подсказки повторяет язык установки, как -Lang ru выше:
# иначе справка пришла бы по-английски.
Write-Host (Select-Lang "Help:  tomd --help" "Справка:  tomd --help --lang ru")
