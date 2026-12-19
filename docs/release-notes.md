# Cold Steel II Save Editor v1.0.6

## Что изменилось

- Редактор проверяет временный файл перед записью сохранения и ищет последние слоты в стандартной папке Steam, если прежняя папка недоступна.
- Загрузку обновления можно отменить. Исправлена обработка ошибок GitHub и тайм-аутов.
- Диалоги обновления и просмотра правок подстраиваются под доступную область экрана. Исправлены обрезанные подписи кнопок и заголовки таблиц.
- Ускорена сортировка выделенных предметов. Кэш восстанавливает недостающие игровые изображения, а импорт английского каталога включает справочные предметы.

## What's new

- Save writes verify the staged file first. Latest Save falls back to the standard Steam directory when the remembered folder is inaccessible.
- Update downloads can be canceled. GitHub errors and timeouts are handled more reliably.
- Update and change review dialogs fit smaller work areas. Button labels and quantity headers are easier to read.
- Sorting selected items is faster. Artwork caches repair missing files, and English catalog imports include read-only entries.

## Installation

In v1.0.5, use **Tools → Settings → Check for updates**. For a manual installation, extract and run `Cold_Steel_II_Save_Editor.exe`. The ZIP contains one standalone executable built with Python 3.14.11 and Qt 6.11.3. [Latest release](https://github.com/Sqzzzzzzz/Cold-Steel-II-Save-Editor/releases/latest)

## Requirements

- Windows 10 version 1809 or later, or Windows 11, on x64.
- The Steam PC edition of *Trails of Cold Steel II*, including `data/text/dat_us/t_item.tbl`.

## Important Notes

Close the game before overwriting a slot. The editor creates and verifies a backup before replacement and writes only the active inventory block. The package is unsigned.

## Downloads

- `Cold-Steel-II-Save-Editor-v1.0.6-Windows.zip` contains only `Cold_Steel_II_Save_Editor.exe`.
- `SHA256SUMS.txt` is a separate release download with the SHA-256 checksum for the ZIP.

The executable uses Qt and Qt for Python under LGPLv3 and FFmpeg under LGPLv2.1 or later. [Third-party notices, sources and rebuild instructions](https://github.com/Sqzzzzzzz/Cold-Steel-II-Save-Editor/blob/v1.0.6/third_party/README.md)

## Known Limitations

- Verified against Steam PC 1.4.1, build 3518949, version-8 saves. Other editions are unverified.
- Exporting a `.dat` does not register it in the game's slot list. Protected quest and equipment entries have editing restrictions. Restoring a DLC item absent from the current slot requires opening and exporting the original backup as a separate file.
- Game artwork loads from the full Steam installation. The logo depends on Steam's local cache.
