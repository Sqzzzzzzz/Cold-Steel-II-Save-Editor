"""Stage and replace the standalone Windows executable after shutdown."""

from base64 import b64encode
import ctypes
from dataclasses import dataclass
from hashlib import file_digest, sha256
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import mkdtemp
from threading import Event

from release_updates import ReleaseUpdate, UpdateError, download_update


_STAGE_PREFIX = ".cs2-update-"
_PAYLOAD_NAME = "update.exe"
_BACKUP_NAME = "previous.exe.bak"

# Use an encoded, fixed script and pass paths as data through the environment.
_INSTALLER = r"""
$ErrorActionPreference = 'Stop'
$directory = $env:CS2_UPDATE_DIRECTORY
$target = $env:CS2_UPDATE_TARGET
$payload = [IO.Path]::Combine($directory, 'update.exe')
$backup = [IO.Path]::Combine($directory, 'previous.exe.bak')
$log = [IO.Path]::Combine($directory, 'update.log')
$safeDirectory = $false
$mutex = $null
$ownsMutex = $false

function Assert-RegularPath($path) {
    if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) {
        throw "The update path is a link: $path"
    }
}

function Restore-PreviousExecutable {
    if ([IO.File]::Exists($backup)) {
        if ([IO.File]::Exists($target)) {
            # .NET Framework PowerShell converts null string arguments to empty strings.
            [IO.File]::Replace($backup, $target, [IO.Path]::Combine($directory, 'failed.exe'))
        } else {
            [IO.File]::Move($backup, $target)
        }
    }
}

function Get-ExecutableDigest($path) {
    $stream = [IO.File]::OpenRead($path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '')
    } finally {
        $sha.Dispose()
        $stream.Dispose()
    }
}

try {
    Assert-RegularPath $directory
    $safeDirectory = $true
    try {
        $parent = [Diagnostics.Process]::GetProcessById([int]$env:CS2_UPDATE_PARENT)
    } catch [ArgumentException] {
        # The editor may have exited before PowerShell started.
        $parent = $null
    }
    if ($parent) {
        if (!$parent.WaitForExit(30000)) {
            throw 'The editor is still running. Close it and retry the update.'
        }
        $parent.Dispose()
    }
    $mutex = [Threading.Mutex]::new($false, $env:CS2_UPDATE_MUTEX)
    try {
        $ownsMutex = $mutex.WaitOne(20000)
    } catch [Threading.AbandonedMutexException] {
        $ownsMutex = $true
    }
    if (!$ownsMutex) { throw 'Another update is still running.' }

    $safeDirectory = $false
    Assert-RegularPath $directory
    $safeDirectory = $true
    Assert-RegularPath $payload
    if ((Get-ExecutableDigest $payload) -ne $env:CS2_UPDATE_NEW_HASH) {
        throw 'The downloaded executable failed checksum verification.'
    }
    # The one-file PyInstaller bootloader may still have the EXE open after
    # the editor process exits. Retry sharing violations for a bounded time.
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        try {
            Assert-RegularPath $target
            if ((Get-ExecutableDigest $target) -ne $env:CS2_UPDATE_OLD_HASH) {
                throw 'The editor executable changed during the update. Please check again.'
            }
            [IO.File]::Replace($payload, $target, $backup)
            break
        } catch {
            $code = $_.Exception.GetBaseException().HResult -band 0xffff
            if ([IO.File]::Exists($backup) -or $code -notin (32, 33) -or $timer.ElapsedMilliseconds -ge 12000) {
                throw
            }
            [Threading.Thread]::Sleep(250)
        }
    }

    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $target
    $start.WorkingDirectory = [IO.Path]::GetDirectoryName($target)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.EnvironmentVariables['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    $editor = [Diagnostics.Process]::Start($start)
    if ($editor.WaitForExit(3500) -and $editor.ExitCode -ne 0) {
        throw 'The updated editor stopped during startup.'
    }
    $editor.Dispose()
} catch {
    $details = $_.Exception.Message
    $needsRecovery = $false
    try {
        if ($safeDirectory -and $ownsMutex) { Restore-PreviousExecutable }
    } catch {
        $details += [Environment]::NewLine + $_.Exception.Message
        $needsRecovery = $true
    }
    if ($safeDirectory) {
        try { [IO.File]::WriteAllText($log, $details) } catch {}
        if (!$needsRecovery) {
            try {
                [IO.File]::Delete($payload)
                [IO.File]::Delete([IO.Path]::Combine($directory, 'failed.exe'))
            } catch {}
        }
    }
    if ($env:CS2_UPDATE_SHOW_ERRORS -eq '1') {
        try {
            [void][Reflection.Assembly]::Load('System.Windows.Forms, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089')
            if ($env:CS2_UPDATE_LANGUAGE -eq 'ru') {
                $message = 'Не удалось установить обновление.'
                if ($needsRecovery) { $message += " Предыдущая версия сохранена в файле $backup." }
            } else {
                $message = 'The update could not be installed.'
                if ($needsRecovery) { $message += " The previous executable is available at $backup." }
            }
            $message += [Environment]::NewLine + [Environment]::NewLine + $details
            [void][Windows.Forms.MessageBox]::Show($message, 'Cold Steel II Save Editor')
        } catch {}
    }
    exit 1
} finally {
    if ($ownsMutex) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
}

try {
    [IO.File]::Delete($backup)
    [IO.Directory]::Delete($directory)
} catch {
    # The new instance is already running. Cleanup errors do not roll it back.
}
"""


@dataclass(frozen=True)
class StagedUpdate:
    executable: Path
    directory: Path
    current_digest: str
    digest: str

    @property
    def payload(self) -> Path:
        return self.directory / _PAYLOAD_NAME

    def cleanup(self) -> None:
        try:
            if _is_staging_directory(self.executable, self.directory):
                _delete_staged_payload(self.directory)
        except OSError:
            pass


def _is_staging_directory(executable: Path, directory: Path) -> bool:
    return (
        directory.parent == executable.parent
        and directory.name.startswith(_STAGE_PREFIX)
        and directory.is_dir()
        and not getattr(directory.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _delete_staged_payload(directory: Path) -> None:
    # Preserve the backup if a detached installer already owns this directory.
    try:
        if not (directory / _BACKUP_NAME).exists():
            (directory / _PAYLOAD_NAME).unlink(missing_ok=True)
            directory.rmdir()
    except OSError:
        pass


def stage_update(update: ReleaseUpdate, executable: Path, *, cancel: Event | None = None) -> StagedUpdate:
    if os.name != "nt":
        raise UpdateError("Automatic installation is available for the Windows executable.")
    directory = None
    try:
        target = executable.resolve(strict=True)
        if not target.is_file() or target.suffix.lower() != ".exe":
            raise UpdateError("The installed editor executable was not found.")
        with target.open("rb") as stream:
            current_digest = file_digest(stream, "sha256").hexdigest()
        directory = Path(mkdtemp(prefix=_STAGE_PREFIX, dir=target.parent))
        digest = download_update(update, directory / _PAYLOAD_NAME, cancel=cancel)
        return StagedUpdate(target, directory, current_digest, digest)
    except BaseException as exc:
        if directory is not None:
            _delete_staged_payload(directory)
        if isinstance(exc, OSError):
            raise UpdateError(f"Unable to prepare the update beside the installed editor: {exc}") from exc
        raise


def _installer_command() -> list[str]:
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise UpdateError("The Windows PowerShell installation could not be located.")
    powershell = Path(buffer.value) / "WindowsPowerShell/v1.0/powershell.exe"
    if not powershell.is_file():
        raise UpdateError("Windows PowerShell is required to restart the updated editor.")
    command = b64encode(_INSTALLER.encode("utf-16le")).decode("ascii")
    return [str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", command]


def _installer_environment(
    staged: StagedUpdate, parent_pid: int, language: str, *, show_errors: bool = True
) -> dict[str, str]:
    target_hash = sha256(os.path.normcase(str(staged.executable)).encode("utf-8")).hexdigest()
    return os.environ | {
        "CS2_UPDATE_DIRECTORY": str(staged.directory),
        "CS2_UPDATE_TARGET": str(staged.executable),
        "CS2_UPDATE_NEW_HASH": staged.digest,
        "CS2_UPDATE_OLD_HASH": staged.current_digest,
        "CS2_UPDATE_PARENT": str(parent_pid),
        "CS2_UPDATE_MUTEX": f"Local\\ColdSteelIISaveEditor.Update.{target_hash}",
        "CS2_UPDATE_LANGUAGE": language,
        "CS2_UPDATE_SHOW_ERRORS": str(int(show_errors)),
    }


def launch_installer(staged: StagedUpdate, *, language: str = "en") -> None:
    """Hand off staging to a detached helper, then let the editor exit."""
    if os.name != "nt":
        raise UpdateError("Automatic installation is available for the Windows executable.")
    try:
        if (
            not _is_staging_directory(staged.executable, staged.directory)
            or staged.payload.is_symlink()
            or not staged.payload.is_file()
            or not re.fullmatch(r"[a-fA-F0-9]{64}", staged.digest)
            or not re.fullmatch(r"[a-fA-F0-9]{64}", staged.current_digest)
        ):
            raise UpdateError("The downloaded update is incomplete.")
        command = _installer_command()
        environment = _installer_environment(staged, os.getpid(), language)
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            environment["PATH"] = os.pathsep.join(
                path for path in environment.get("PATH", "").split(os.pathsep)
                if path and not Path(path.strip('"')).is_relative_to(bundle)
            )
            # PyInstaller's DLL directory is inherited by external programs.
            if not ctypes.windll.kernel32.SetDllDirectoryW(None):
                raise UpdateError("Unable to reset the DLL search path for Windows PowerShell.")
        try:
            subprocess.Popen(
                command,
                env=environment,
                cwd=Path(command[0]).parents[2],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        finally:
            if bundle:
                ctypes.windll.kernel32.SetDllDirectoryW(bundle)
    except OSError as exc:
        raise UpdateError(f"Unable to start the update installer: {exc}") from exc
