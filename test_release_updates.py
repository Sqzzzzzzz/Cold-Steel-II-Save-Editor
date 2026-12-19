import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from shutil import copyfileobj
from struct import pack_into
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from urllib.request import Request
from zipfile import ZipFile, ZipInfo

from release_updates import (
    CHECKSUM_NAME, EXECUTABLE_NAME, LATEST_API_URL, ReleaseRedirects, ReleaseUpdate, UpdateError,
    _transfer, check_for_update, download_update,
)


UPDATE = ReleaseUpdate("1.10.0", "## Changes\n- Fixed a crash")


def release_information(update=UPDATE):
    return {
        "tag_name": "v" + update.version,
        "body": update.notes,
        "draft": False,
        "prerelease": False,
        "assets": [
            {"name": name, "browser_download_url": update.asset_url(name), "state": "uploaded"}
            for name in (update.archive_name, CHECKSUM_NAME)
        ],
    }


def pe_fixture(*, machine=0x8664, subsystem=2):
    binary = bytearray(256)
    binary[:2] = b"MZ"
    pack_into("<I", binary, 60, 64)
    binary[64:68] = b"PE\0\0"
    pack_into("<H", binary, 68, machine)
    pack_into("<HHH", binary, 84, 112, 2, 0x20B)
    pack_into("<H", binary, 156, subsystem)
    return bytes(binary)


def archived(*members):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, data in members:
            archive.writestr(name, data)
    return buffer.getvalue()


class FixtureResponse(BytesIO):
    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data) if length is None else length)}


class ReleaseUpdateTests(TestCase):
    def check_fixture(self, release, version="1.9.9"):
        with patch("release_updates._download_bytes", return_value=json.dumps(release).encode()):
            return check_for_update(version)

    def test_check_compares_versions_numerically_and_provides_release_notes(self):
        self.assertEqual(self.check_fixture(release_information()), UPDATE)
        for installed in ("1.10.0", "1.11.0", "2.0.0"):
            with self.subTest(installed=installed):
                self.assertIsNone(self.check_fixture(release_information(), installed))

    def test_check_ignores_drafts_prereleases_and_nonrelease_tags(self):
        for change in ({"draft": True}, {"prerelease": True}, {"tag_name": "v2.0.0-beta.1"}):
            with self.subTest(change=change):
                self.assertIsNone(self.check_fixture(release_information() | change))

    def test_check_rejects_missing_or_malformed_release_metadata(self):
        for release in ({}, release_information() | {"tag_name": None},
                        release_information() | {"draft": "false"}):
            with self.subTest(release=release), self.assertRaisesRegex(UpdateError, "invalid release"):
                self.check_fixture(release)

    def test_check_requires_assets_from_the_expected_release(self):
        release = release_information()
        archive, checksum = release["assets"]
        for assets in (
            [archive],
            [archive, checksum, checksum],
            [archive, checksum | {"browser_download_url": "https://example.org/SHA256SUMS.txt"}],
            [archive, checksum | {"browser_download_url": UPDATE.asset_url(CHECKSUM_NAME).replace("v1.10.0", "v2.0.0")}],
        ):
            with self.subTest(assets=assets), self.assertRaisesRegex(UpdateError, "valid SHA256SUMS.txt"):
                self.check_fixture(release | {"assets": assets})

    def test_redirect_allows_github_cdn_only_for_asset_downloads(self):
        request = Request(UPDATE.asset_url(CHECKSUM_NAME))
        cdn = "https://release-assets.githubusercontent.com/path?token=value"
        assets = ReleaseRedirects(asset=True)
        self.assertEqual(assets.redirect_request(request, None, 302, "", {}, cdn).full_url, cdn)
        for url in (
            "http://release-assets.githubusercontent.com/path",
            "https://release-assets.githubusercontent.com.evil.example/path",
            "https://other.example@release-assets.githubusercontent.com/path",
        ):
            with self.subTest(url=url), self.assertRaisesRegex(UpdateError, "unexpected address"):
                assets.redirect_request(request, None, 302, "", {}, url)
        with self.assertRaisesRegex(UpdateError, "unexpected address"):
            ReleaseRedirects(asset=False).redirect_request(Request(LATEST_API_URL), None, 302, "", {}, cdn)

    def test_transfer_rejects_oversize_and_incomplete_body(self):
        for data, length, message in ((b"x", 10, "size limit"), (b"x", 2, "incomplete"), (b"1234", 2, "size or time")):
            with self.subTest(length=length, message=message), patch("release_updates.build_opener") as opener:
                opener.return_value.open.return_value = FixtureResponse(data, length)
                with self.assertRaisesRegex(UpdateError, message):
                    _transfer(LATEST_API_URL, BytesIO(), 3)

    def test_transfer_checks_the_deadline_when_the_body_finishes(self):
        with patch("release_updates.build_opener") as opener, patch(
                "release_updates.monotonic", side_effect=[0, 1, 21]):
            opener.return_value.open.return_value = FixtureResponse(b"x")
            with self.assertRaisesRegex(UpdateError, "time limit"):
                _transfer(LATEST_API_URL, BytesIO(), 3)

    def test_cancelled_transfer_stops_before_writing_the_next_chunk(self):
        cancelled = Event()
        response = FixtureResponse(b"data")
        read = response.read1

        def cancel_during_read(size):
            cancelled.set()
            return read(size)

        output = BytesIO()
        with patch("release_updates.build_opener") as opener, patch.object(
                response, "read1", side_effect=cancel_during_read):
            opener.return_value.open.return_value = response
            with self.assertRaisesRegex(UpdateError, "cancelled"):
                _transfer(LATEST_API_URL, output, 10, cancel=cancelled)
        self.assertEqual(output.getvalue(), b"")

    def stage_fixture(self, archive, destination, *, manifest=None, cancel=None):
        if manifest is None:
            manifest = f"{sha256(archive).hexdigest()}  {UPDATE.archive_name}\r\n".encode()
        downloads = {UPDATE.asset_url(CHECKSUM_NAME): manifest, UPDATE.asset_url(UPDATE.archive_name): archive}
        with patch("release_updates.build_opener") as opener:
            opener.return_value.open.side_effect = lambda request, timeout: FixtureResponse(downloads[request.full_url])
            return download_update(UPDATE, destination, cancel=cancel)

    def test_stage_returns_executable_digest_and_preserves_existing_destination(self):
        image = pe_fixture()
        archive = archived((EXECUTABLE_NAME, image))
        with TemporaryDirectory() as work:
            destination = Path(work) / EXECUTABLE_NAME
            self.assertEqual(self.stage_fixture(archive, destination), sha256(image).hexdigest())
            self.assertEqual(destination.read_bytes(), image)
            with self.assertRaises(UpdateError):
                self.stage_fixture(archive, destination)
            self.assertEqual(destination.read_bytes(), image)

    def test_stage_removes_an_executable_written_just_before_cancellation(self):
        cancelled = Event()
        archive = archived((EXECUTABLE_NAME, pe_fixture()))

        def finish_then_cancel(source, target, chunk_size):
            copyfileobj(source, target, chunk_size)
            cancelled.set()

        with TemporaryDirectory() as work, patch("release_updates.copyfileobj", side_effect=finish_then_cancel):
            destination = Path(work) / EXECUTABLE_NAME
            with self.assertRaisesRegex(UpdateError, "cancelled"):
                self.stage_fixture(archive, destination, cancel=cancelled)
            self.assertFalse(destination.exists())

    def test_stage_rejects_wrong_checksum_or_filename(self):
        archive = archived((EXECUTABLE_NAME, pe_fixture()))
        with TemporaryDirectory() as work:
            destination = Path(work) / EXECUTABLE_NAME
            for manifest, message in (
                (f"{'0' * 64}  {UPDATE.archive_name}\n".encode(), "SHA-256"),
                (f"{sha256(archive).hexdigest()}  other.zip\n".encode(), "filename"),
            ):
                with self.subTest(message=message), self.assertRaisesRegex(UpdateError, message):
                    self.stage_fixture(archive, destination, manifest=manifest)
                self.assertFalse(destination.exists())

    def test_stage_rejects_unexpected_zip_entries_and_invalid_executables(self):
        image = pe_fixture()
        link = ZipInfo(EXECUTABLE_NAME)
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        with TemporaryDirectory() as work:
            destination = Path(work) / EXECUTABLE_NAME
            for archive, message in (
                (archived(("../" + EXECUTABLE_NAME, image)), "unexpected file"),
                (archived((EXECUTABLE_NAME, image), ("extra.txt", b"extra")), "exactly one"),
                (archived((link, b"target")), "unexpected file"),
                (archived((EXECUTABLE_NAME, b"MZ")), "64-bit Windows GUI"),
                (archived((EXECUTABLE_NAME, pe_fixture(machine=0x14C))), "64-bit Windows GUI"),
                (archived((EXECUTABLE_NAME, pe_fixture(subsystem=3))), "64-bit Windows GUI"),
            ):
                with self.subTest(message=message), self.assertRaisesRegex(UpdateError, message):
                    self.stage_fixture(archive, destination)
                self.assertFalse(destination.exists())
