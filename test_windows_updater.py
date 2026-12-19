import ctypes
from ctypes import wintypes
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from release_updates import UpdateError
from windows_updater import _installer_command, _installer_environment, stage_update


@skipUnless(os.name == "nt", "Windows executable replacement")
class WindowsUpdaterTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="Cold Steel's update ")
        self.addCleanup(directory.cleanup)
        self.executable = Path(directory.name) / "old editor.exe"
        self.original = b"previous executable"
        self.executable.write_bytes(self.original)

    def stage(self, contents):
        def download(release, destination, *, cancel=None):
            destination.write_bytes(contents)
            return sha256(contents).hexdigest()

        with patch("windows_updater.download_update", side_effect=download):
            staged = stage_update(None, self.executable)
        self.assertEqual(staged.directory.parent, self.executable.parent)
        self.assertEqual(self.executable.read_bytes(), self.original)
        return staged

    def install(self, staged):
        return subprocess.run(
            _installer_command(),
            env=_installer_environment(staged, -1, "en", show_errors=False),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def test_apply_staged_executable_at_original_path(self):
        system = Path(_installer_command()[0]).parents[2]
        contents = (system / "hostname.exe").read_bytes()
        staged = self.stage(contents)
        result = self.install(staged)
        log = staged.directory / "update.log"
        self.assertEqual(result.returncode, 0, log.read_text(encoding="utf-8") if log.is_file() else result.stderr)
        self.assertEqual(self.executable.read_bytes(), contents)
        self.assertFalse(staged.directory.exists())

    def test_failed_restart_restores_original_executable(self):
        staged = self.stage(b"a file that Windows cannot launch")
        result = self.install(staged)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.executable.read_bytes(), self.original)
        self.assertFalse((staged.directory / "previous.exe.bak").exists())
        self.assertTrue((staged.directory / "update.log").is_file())

    def test_early_exit_of_updated_executable_restores_original(self):
        system = Path(_installer_command()[0]).parents[2]
        staged = self.stage((system / "where.exe").read_bytes())
        result = self.install(staged)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.executable.read_bytes(), self.original)
        self.assertIn("stopped during startup", (staged.directory / "update.log").read_text(encoding="utf-8"))

    def test_install_waits_for_executable_sharing_lock(self):
        system = Path(_installer_command()[0]).parents[2]
        contents = (system / "hostname.exe").read_bytes()
        staged = self.stage(contents)
        with self.executable.open("rb"):
            installer = subprocess.Popen(
                _installer_command(),
                env=_installer_environment(staged, -1, "en", show_errors=False),
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.addCleanup(installer.wait, 20)
            with self.assertRaises(subprocess.TimeoutExpired):
                installer.wait(1)
        self.assertEqual(installer.wait(15), 0)
        self.assertEqual(self.executable.read_bytes(), contents)

    def test_install_retries_when_the_current_executable_cannot_be_read(self):
        system = Path(_installer_command()[0]).parents[2]
        contents = (system / "hostname.exe").read_bytes()
        staged = self.stage(contents)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        open_file = kernel.CreateFileW
        open_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                              wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        open_file.restype = wintypes.HANDLE
        close_handle = kernel.CloseHandle
        close_handle.argtypes = (wintypes.HANDLE,)
        close_handle.restype = wintypes.BOOL
        # GENERIC_READ, exclusive sharing, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL.
        lock = open_file(str(self.executable), 0x80000000, 0, None, 3, 0x80, None)
        self.assertNotEqual(lock, ctypes.c_void_p(-1).value)
        try:
            installer = subprocess.Popen(
                _installer_command(),
                env=_installer_environment(staged, -1, "en", show_errors=False),
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.addCleanup(installer.wait, 20)
            with self.assertRaises(subprocess.TimeoutExpired):
                installer.wait(2)
        finally:
            close_handle(lock)
        self.assertEqual(installer.wait(15), 0)
        self.assertEqual(self.executable.read_bytes(), contents)

    def test_changed_payload_is_rejected_before_replacement(self):
        staged = self.stage(b"verified payload")
        staged.payload.write_bytes(b"modified payload")
        result = self.install(staged)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.executable.read_bytes(), self.original)
        self.assertIn("checksum verification", (staged.directory / "update.log").read_text(encoding="utf-8"))

    def test_changed_original_is_not_overwritten(self):
        staged = self.stage(b"verified payload")
        self.executable.write_bytes(b"independently updated")
        result = self.install(staged)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.executable.read_bytes(), b"independently updated")

    def test_cancelled_and_failed_download_remove_staging(self):
        staged = self.stage(b"verified payload")
        staged.cleanup()
        self.assertFalse(staged.directory.exists())

        def fail(release, destination, *, cancel=None):
            destination.write_bytes(b"partial payload")
            raise UpdateError("incomplete download")

        with patch("windows_updater.download_update", side_effect=fail):
            with self.assertRaisesRegex(UpdateError, "incomplete download"):
                stage_update(None, self.executable)
        self.assertEqual(list(self.executable.parent.iterdir()), [self.executable])
