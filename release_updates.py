"""Discover and verify updates from the editor's public GitHub Releases."""

from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPException
from io import BytesIO
import json
from pathlib import Path
import re
from shutil import copyfileobj
from stat import S_IFMT, S_IFREG
from struct import unpack_from
from tempfile import TemporaryFile
from threading import Event
from time import monotonic
from typing import BinaryIO
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as ZlibError


REPOSITORY = "Sqzzzzzzz/Cold-Steel-II-Save-Editor"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases/latest"
LATEST_API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
EXECUTABLE_NAME = "Cold_Steel_II_Save_Editor.exe"
CHECKSUM_NAME = "SHA256SUMS.txt"
RELEASE_CDN = frozenset({
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
})
VERSION_PATTERN = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
CHUNK_SIZE = 256 * 1024
MAX_METADATA = 1024 * 1024
MAX_CHECKSUM = 16 * 1024
MAX_ARCHIVE = 256 * 1024 * 1024


class UpdateError(Exception):
    """An update could not be discovered, downloaded, or verified."""


@dataclass(frozen=True)
class ReleaseUpdate:
    version: str
    notes: str

    @property
    def archive_name(self) -> str:
        return f"Cold-Steel-II-Save-Editor-v{self.version}-Windows.zip"

    def asset_url(self, name: str) -> str:
        return f"https://github.com/{REPOSITORY}/releases/download/v{self.version}/{name}"


class ReleaseRedirects(HTTPRedirectHandler):
    max_redirections = 3
    max_repeats = 1

    def __init__(self, *, asset: bool):
        self.asset = asset

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if not (self.asset and url.scheme == "https" and url.netloc in RELEASE_CDN):
            raise UpdateError("GitHub redirected the update request to an unexpected address.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_cancelled(cancel: Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise UpdateError("The update download was cancelled.")


def _transfer(url: str, output: BinaryIO, limit: int, *, asset: bool = False,
              cancel: Event | None = None) -> str:
    _check_cancelled(cancel)
    opener = build_opener(ReleaseRedirects(asset=asset))
    headers = {
        "User-Agent": "ColdSteelIISaveEditor",
        "Accept": "application/octet-stream" if asset else "application/vnd.github+json",
    }
    digest = sha256()
    received = 0
    deadline = monotonic() + (300 if limit == MAX_ARCHIVE else 20)
    with opener.open(Request(url, headers=headers), timeout=10) as response:
        length = response.headers.get("Content-Length")
        if length is not None:
            if not length.isascii() or not length.isdecimal() or len(length) > 10:
                raise UpdateError("GitHub returned an invalid update size.")
            if int(length) > limit:
                raise UpdateError("The update download exceeds its size limit.")
        while True:
            _check_cancelled(cancel)
            chunk = response.read1(CHUNK_SIZE)
            _check_cancelled(cancel)
            received += len(chunk)
            if received > limit or monotonic() > deadline:
                raise UpdateError("The update download exceeded its size or time limit.")
            if not chunk:
                break
            output.write(chunk)
            digest.update(chunk)
        if length is not None and received != int(length):
            raise UpdateError("The update download was incomplete.")
    return digest.hexdigest()


def _download_bytes(url: str, limit: int, *, asset: bool = False, cancel: Event | None = None) -> bytes:
    buffer = BytesIO()
    _transfer(url, buffer, limit, asset=asset, cancel=cancel)
    return buffer.getvalue()


def check_for_update(current_version: str) -> ReleaseUpdate | None:
    """Return the latest newer stable release with both required assets."""
    current = VERSION_PATTERN.fullmatch(current_version)
    if current is None:
        raise UpdateError("The installed editor has an unsupported version number.")
    try:
        latest = json.loads(_download_bytes(LATEST_API_URL, MAX_METADATA))
    except (OSError, HTTPException, ValueError, RecursionError) as exc:
        raise UpdateError("Could not read the latest release from GitHub.") from exc
    if not isinstance(latest, dict):
        raise UpdateError("GitHub returned invalid release information.")
    tag = latest.get("tag_name")
    draft, prerelease = latest.get("draft"), latest.get("prerelease")
    if not isinstance(tag, str) or not tag.strip() or not isinstance(draft, bool) or not isinstance(prerelease, bool):
        raise UpdateError("GitHub returned invalid release information.")
    candidate = VERSION_PATTERN.fullmatch(tag[1:]) if tag.startswith("v") else None
    if candidate is None or draft or prerelease:
        return None
    if tuple(map(int, candidate.groups())) <= tuple(map(int, current.groups())):
        return None
    notes = latest.get("body")
    update = ReleaseUpdate(candidate[0], notes if isinstance(notes, str) else "")
    assets = latest.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("GitHub returned an invalid update asset list.")
    for name in (update.archive_name, CHECKSUM_NAME):
        matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == name]
        if (len(matches) != 1 or matches[0].get("browser_download_url") != update.asset_url(name)
                or matches[0].get("state", "uploaded") != "uploaded"):
            raise UpdateError(f"The release is missing a valid {name} download.")
    return update


def _archive_checksum(update: ReleaseUpdate, cancel: Event | None = None) -> str:
    manifest = _download_bytes(update.asset_url(CHECKSUM_NAME), MAX_CHECKSUM, asset=True, cancel=cancel).decode("ascii")
    entry = re.fullmatch(r"([a-fA-F0-9]{64}) [ *]([^\r\n]+)\r?\n?", manifest)
    if entry is None or entry[2] != update.archive_name:
        raise UpdateError("The release checksum does not match the update filename.")
    return entry[1].lower()


def _extract_executable(archive: BinaryIO, executable: BinaryIO, cancel: Event | None = None) -> str:
    archive.seek(0)
    digest = sha256()
    with ZipFile(archive) as release:
        entries = release.infolist()
        if len(entries) != 1:
            raise UpdateError("The update ZIP must contain exactly one executable.")
        entry = entries[0]
        if (entry.orig_filename != EXECUTABLE_NAME or entry.external_attr & 0x10
                or S_IFMT(entry.external_attr >> 16) not in (0, S_IFREG) or entry.flag_bits & 1
                or not 0 < entry.file_size <= MAX_ARCHIVE or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
            raise UpdateError("The update ZIP contains an unexpected file.")
        with release.open(entry) as source:
            while chunk := source.read(CHUNK_SIZE):
                _check_cancelled(cancel)
                executable.write(chunk)
                digest.update(chunk)
    return digest.hexdigest()


def _verify_executable(executable: BinaryIO) -> None:
    size = executable.tell()
    executable.seek(0)
    dos = executable.read(64)
    if len(dos) == 64 and dos.startswith(b"MZ"):
        offset = unpack_from("<I", dos, 60)[0]
        if 64 <= offset <= size - 94:
            executable.seek(offset)
            pe = executable.read(94)
            machine = unpack_from("<H", pe, 4)[0]
            optional_size, flags = unpack_from("<HH", pe, 20)
            magic = unpack_from("<H", pe, 24)[0]
            subsystem = unpack_from("<H", pe, 92)[0]
            if (pe.startswith(b"PE\0\0") and machine == 0x8664 and magic == 0x20B and subsystem == 2
                    and 70 <= optional_size <= size - offset - 24 and flags & 2 and not flags & 0x2000):
                executable.seek(0)
                return
    raise UpdateError("The update does not contain a 64-bit Windows GUI executable.")


def download_update(update: ReleaseUpdate, destination: Path, *, cancel: Event | None = None) -> str:
    """Stage a verified executable and return its SHA-256 for the installer."""
    if VERSION_PATTERN.fullmatch(update.version) is None:
        raise UpdateError("The update has an unsupported version number.")
    created = False
    try:
        expected = _archive_checksum(update, cancel)
        with TemporaryFile() as archive, TemporaryFile() as executable:
            actual = _transfer(update.asset_url(update.archive_name), archive, MAX_ARCHIVE, asset=True, cancel=cancel)
            if actual != expected:
                raise UpdateError("The update ZIP failed SHA-256 verification.")
            digest = _extract_executable(archive, executable, cancel)
            _verify_executable(executable)
            _check_cancelled(cancel)
            with destination.open("xb") as target:
                created = True
                copyfileobj(executable, target, CHUNK_SIZE)
                _check_cancelled(cancel)
        return digest
    except (UpdateError, OSError, HTTPException, BadZipFile, ValueError, EOFError, ZlibError) as exc:
        if created:
            try:
                destination.unlink(missing_ok=True)
            except OSError as cleanup_error:
                raise UpdateError("Could not remove the incomplete staged update.") from cleanup_error
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError("Could not download, verify, or stage the Windows update.") from exc
