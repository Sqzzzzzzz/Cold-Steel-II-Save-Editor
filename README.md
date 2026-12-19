# Cold Steel II Save Editor

[![Windows build](https://github.com/Sqzzzzzzz/Cold-Steel-II-Save-Editor/actions/workflows/windows.yml/badge.svg)](https://github.com/Sqzzzzzzz/Cold-Steel-II-Save-Editor/actions/workflows/windows.yml)
[![Windows x64](https://img.shields.io/badge/Windows-x64-2768a9)](#requirements)
[![License: MIT](https://img.shields.io/badge/license-MIT-2b8256)](LICENSE)

An offline inventory editor for **The Legend of Heroes: Trails of Cold Steel II** on Steam. It reads item data from the installed game and changes only the active inventory in a verified PC save.

![Cold Steel II Save Editor showing the English catalog with the Thors crest in the header and sidebar](docs/editor.jpg)

## Features

- Browse the catalog and inventory by category, item name, ID, description, ownership, and DLC source.
- Add, remove, or change quantities for individual items or selections. Review, undo, or reset edits before saving.
- View equipment stats, master quartz abilities, and read-only fishing and DLC references.
- Compare inventories, export a CSV, save a separate `.dat`, or overwrite a slot with a verified backup.
- Switch the interface between English and Russian. The optional Russian dictionary also translates item names, descriptions, and master quartz effects.

## Requirements

- 64-bit Windows 10 version 1809 or later, or Windows 11. The Windows package includes Python and Qt.
- The Steam PC installation with `data/text/dat_us/t_item.tbl`. The editor was verified against PC 1.4.1, Steam build `3518949`, and 493,976-byte version-8 saves.

## Download Latest Release

Download the Windows ZIP and its separate `SHA256SUMS.txt`. [GitHub Releases](https://github.com/Sqzzzzzzz/Cold-Steel-II-Save-Editor/releases/latest)

Use this same release page when sharing the editor. It follows the latest published stable version.

## Installation

1. Compare the archive's SHA-256 with `SHA256SUMS.txt`. On Windows, run `Get-FileHash -Algorithm SHA256 -LiteralPath '<archive.zip>'`.
2. Extract `Cold_Steel_II_Save_Editor.exe` from the ZIP and run it. The executable includes Python and Qt.
3. If Steam detection misses the installation, choose **Tools → Scan game folder** and select the folder containing `data`. The Courageous background and original inventory icons are loaded from your installed game when the catalog is scanned.

## Updates

Install version 1.0.5 or later from the release page once to get in-app updates. The standalone Windows EXE checks GitHub Releases in the background on startup. In **Tools → Settings**, use **Check for updates** to check manually or turn off **Check for updates at startup**.

The editor shows the release notes before downloading. If you confirm installation, it downloads the Windows ZIP, verifies its SHA-256 against `SHA256SUMS.txt`, and restarts with the updated executable. The published ZIP determines which optional resources the new executable includes.

## How to Use

1. Open a compatible slot with **Latest Save** (F5) or **Open Manually** (Ctrl+O).
2. Select a catalog or inventory row, enter the quantity, and choose **Apply Quantity**. A quantity of zero removes the item. Ctrl and Shift select multiple rows. Apply a typed quantity before leaving the item.
3. Review the changes. Use **Save a Copy** (Ctrl+S) for a separate `.dat`, or **Save with Backup** to update the opened slot. Ctrl+Z undoes the last edit.
4. Use the category list, column headers, and **Filters** to narrow the catalog. In the catalog, batch actions can apply a quantity to selected rows. In the inventory, select rows to remove them together. **Tools → Compare saves** summarizes differences with another compatible slot.

## Save File Detection

The game stores its Steam PC saves in the Windows Saved Games folder under `Falcom\ed8_2` (normally `%USERPROFILE%\Saved Games\Falcom\ed8_2`). The editor first checks the last folder opened manually, then falls back to that location. Automatic selection considers manual slots `save000.dat` through `save199.dat` and autosaves. Open clear-data slots and `.bak` files manually. Steam libraries are searched separately for the game installation and item tables.

## Backup & Safety

Close the game before overwriting a slot. The editor verifies the original snapshot, writes a timestamped `.bak`, replaces the slot, and checks the resulting bytes. It preserves progression, equipped items, secondary inventory blocks, slot metadata, and thumbnails. The tested format has no separate inventory checksum.

To undo a write, open the edited slot and choose **Tools → Restore Backup**. Restore checks the slot's unchanged data and validates the inventory differences against the installed catalog. The editor backs up the current slot before restoring it. If a backup contains a DLC item absent from the current slot, open the original `.bak` and export it as a separate `.dat` to recover that snapshot.

## Troubleshooting

| Issue | What to check |
| --- | --- |
| Game or catalog missing | Choose the Steam installation that contains `data/text/dat_us/t_item.tbl`. |
| No compatible save found | Use Ctrl+O with the actual `.dat` slot. `sdslot.dat`, settings, thumbnails, and autosave sidecars are separate files. |
| Slot changed since opening | Reopen the slot or save a separate copy. Close the game before overwriting. |
| No item artwork | Scan the folder containing the full Steam game installation. The item icons require the game's original texture packages, and the background requires the intro movie. |

## Known Limitations

- Only the tested Steam PC format is supported. A separate export does not register a new slot in the game.
- Service records are hidden. Quest items, recipes, Black Records, and equipped master quartz or ARCUS covers are protected. Editing DLC items requires their presence in the original slot.
- The optional Russian dictionary covers all 1,205 catalog names and descriptions verified against Steam build 3518949. English uses the original game text.
- The Windows EXE is unsigned. The themed build was tested in-game by loading an isolated copy and confirming **Tear Balm ×73** in the inventory and in game-generated autosaves.

## Build & Test

Use 64-bit Python 3.14.11 to match CI. With the Python Install Manager, run `py install --update 3.14.11` before creating the virtual environment.

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install pip==26.3.1
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.venv\Scripts\python.exe -m unittest discover -v
.venv\Scripts\python.exe build_preview.py --without-assets
.venv\Scripts\python.exe package_release.py --portable
```

CI sets `QT_QPA_PLATFORM=offscreen` for the `unittest` step. The integration tests use the editor's Steam library discovery and copy genuine saves before writing.

The commands above build the standard CI package, which includes the editor's airship icon and both interface languages. It reads catalog text from the Steam installation. The local standalone build can embed the original game icon, the Russian item dictionary, and an optional color crest. [Local build options](docs/asset-provenance.md)

The packaging script extracts the EXE from the ZIP and checks startup in both languages before writing the checksum. For a real-slot startup check, pass `--save <path>` to test a temporary copy. This check uses the Steam installation found by the editor's automatic game discovery.

For each release, publish the versioned Windows ZIP and its matching `SHA256SUMS.txt` on the same GitHub release. The editor displays the release description as the update notes. In-app installation requires the standalone Windows EXE.

## Credits & Disclaimer

Maintained by **Sqzzzzzzz**. The interface derives from the Cold Steel I Inventory Editor. This is an unofficial project and is unaffiliated with Nihon Falcom. *Trails of Cold Steel II* and its artwork belong to their respective rights holders. [MIT license](LICENSE) · [Third-party notices](third_party/README.md) · [Artwork provenance](docs/asset-provenance.md)
