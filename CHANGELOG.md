# Changelog

## 1.0.6

- Verify staged save data before publishing it and keep a successful save marked as successful if Windows still holds the extra backup file open.
- Fall back to the standard Steam save directory when the remembered folder is inaccessible. Improve English catalog imports and handle invalid Steam registry paths.
- Allow canceling an update download and handle invalid release metadata, download timeouts, and failures to start a background check.
- Fit the update and change review dialogs to smaller work areas and improve the readability of buttons and quantity headers.
- Speed up sorting with many selected rows, repair incomplete artwork caches, and write cached background images off the UI thread.
- Build the Windows x64 package with Python 3.14.11.

## 1.0.5

- Check GitHub Releases for Windows updates at startup or from Tools.
- Show the release notes before downloading, verify the ZIP checksum, and install after confirmation.
- Run integration tests against games in additional Steam libraries and load game artwork from temporary test folders.

## 1.0.4

- Display the Thors crest in the title bar and below the sidebar navigation.

## 1.0.3

- Complete Russian catalog descriptions, including fishing entries and DLC packs.
- Translate master quartz effect titles while preserving the original English text.
- Update the README screenshot with a Russian equipment description.

## 1.0.2

- Add a local single-executable build with the original Windows icon and Russian item-name dictionary.
- Verify that both inventory tables switch item names between Russian and English in the local standalone EXE.

## 1.0.1

- Restore the Courageous background, Thors crest, and original item and interface icons by loading them from the local Steam installation.
- Give the standalone Windows EXE a new airship icon.

## 1.0.0

- Added a Windows inventory editor for Trails of Cold Steel II Steam saves with English and Russian controls.
- Added Steam discovery, local game catalog parsing, item search and filters, multi-selection, edit review, undo, CSV export, save copies, and verified backup and restore.
- Reduced repeated DLC table reads and category filtering work. Bounded the table's elided text cache and skipped duplicate layout updates.
- Fixed latest-save discovery when a remembered directory contains no compatible slots, save-copy handling for existing links, and closing during background file work.
- Kept first-launch setup available when a save opens before the catalog. Added scrolling when the available screen area is smaller than the editor layout.
- Applied the same ownership checks to editing and restoring DLC items. A backup with a removed DLC item can be exported separately.
- Added verified Windows packaging, SHA-256 manifests, and a GitHub Actions workflow for the portable build and draft releases.
- The public Windows ZIP contains one standalone EXE. Packaged smoke tests exercise switching between Russian and English, including Qt dialog translations.
