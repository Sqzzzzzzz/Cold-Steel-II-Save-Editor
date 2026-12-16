# Cold Steel II Save Editor v1.0.5

## Overview

An offline Windows inventory editor for the Steam PC version of *The Legend of Heroes: Trails of Cold Steel II*.

## What's new

- The standalone Windows editor checks GitHub Releases for a newer version in the background at startup.
- Review the release notes before downloading, then confirm installation and restart. The editor verifies the downloaded ZIP's SHA-256 before applying the update.
- Use **Tools → Settings** to check manually or turn off startup checks.

## Fixes

- Integration tests now locate the game in additional Steam libraries and import game artwork into temporary test folders.

## Installation

Extract and run `Cold_Steel_II_Save_Editor.exe`. The ZIP contains one standalone executable with Python and Qt included. Keep the Steam PC game installed for access to its item tables.

Install this release manually to add the updater, then use the editor for future updates. The same download page follows the latest stable version. [Latest release](https://github.com/Sqzzzzzzz/Cold-Steel-II-Save-Editor/releases/latest)

## Requirements

- 64-bit Windows 10 or 11.
- The Steam PC edition of *Trails of Cold Steel II*, including `data/text/dat_us/t_item.tbl`.

## Important Notes

Close the game before overwriting a slot. The editor creates and verifies a backup before replacement and writes only the active inventory block. The package is unsigned.

## Downloads

- `Cold-Steel-II-Save-Editor-v1.0.5-Windows.zip` contains only `Cold_Steel_II_Save_Editor.exe`.
- `SHA256SUMS.txt` is a separate release download with the SHA-256 checksum for the ZIP.

The executable uses Qt and Qt for Python under LGPLv3 and FFmpeg under LGPLv2.1 or later. [Third-party notices, sources and rebuild instructions](https://github.com/Sqzzzzzzz/Cold-Steel-II-Save-Editor/blob/v1.0.5/third_party/README.md)

## Known Limitations

- Verified against Steam PC 1.4.1, build 3518949, version-8 saves. Other editions are unverified.
- Exporting a `.dat` does not register it in the game's slot list. Protected quest and equipment entries have editing restrictions. Restoring a DLC item absent from the current slot requires opening and exporting the original backup as a separate file.
- Game artwork loads from the full Steam installation. The logo depends on Steam's local cache.
