"""Release notes and background updates for the Windows editor."""

from concurrent.futures import Future
from functools import partial
import os
from pathlib import Path
import sys
from threading import Event, Thread

from PySide6.QtCore import QObject, QSize, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontMetrics, QTextDocument
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QTextBrowser, QVBoxLayout

from qt_hud_widgets import HudButton, fit_dialog_to_screen
from release_updates import RELEASES_URL, ReleaseUpdate, check_for_update
from version import VERSION
from windows_updater import launch_installer, stage_update


STARTUP_SETTING = "updates/checkAtStartup"


def standalone_executable() -> Path | None:
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return None
    # The one-file bootloader unpacks into an _MEI directory for this run.
    # A directory build needs its original layout for the next launch.
    if not Path(sys._MEIPASS).name.startswith("_MEI"):
        return None
    return Path(sys.executable).resolve()


class ReleaseNotes(QTextBrowser):
    def loadResource(self, resource_type, url):
        # Release notes can contain images and links. Display the text without
        # loading resources from the web or the user's filesystem.
        return None


class UpdateDialog(QDialog):
    cancel_download = Signal()

    def __init__(self, window, update: ReleaseUpdate, can_install: bool):
        super().__init__(window)
        self.update = update
        self.downloading = False
        self.setObjectName("changesDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet(window.styleSheet())
        t = window.msg
        self.setWindowTitle(t("Обновление редактора", "Editor update"))

        layout = QVBoxLayout(self)
        heading = QLabel(t(f"Доступна версия {update.version}", f"Version {update.version} is available"))
        heading.setObjectName("reviewHeading")
        layout.addWidget(heading)
        layout.addWidget(QLabel(t(f"Установлена версия {VERSION}", f"Installed version {VERSION}")))

        self.notes = ReleaseNotes(self)
        self.notes.setAccessibleName(t("Изменения в новой версии", "Release notes"))
        self.notes.setOpenLinks(False)
        features = (QTextDocument.MarkdownFeature.MarkdownDialectGitHub
                    | QTextDocument.MarkdownFeature.MarkdownNoHTML)
        self.notes.document().setMarkdown(
            update.notes.strip() or t("Описание изменений пока отсутствует.", "Release notes are unavailable."),
            features,
        )
        layout.addWidget(self.notes, 1)

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)

        buttons = QHBoxLayout()
        self.github = HudButton("GitHub")
        self.github.setToolTip(t("Страница релиза", "GitHub Releases"))
        self.github.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(RELEASES_URL)))
        self._later_label = t("Позже", "Later")
        self._cancel_label = t("Отмена", "Cancel")
        self.later = HudButton(self._later_label)
        self.later.clicked.connect(self.reject)
        self.install = HudButton(t("Обновить и перезапустить", "Update and restart"))
        self.install.setProperty("role", "primary")
        buttons.addWidget(self.github)
        buttons.addStretch(1)
        buttons.addWidget(self.later)
        buttons.addWidget(self.install)
        layout.addLayout(buttons)
        # Match the font and padding that HudButton uses when painting labels.
        for button, labels in ((self.github, (self.github.text(),)),
                               (self.later, (self._later_label, self._cancel_label)),
                               (self.install, (self.install.text(),))):
            button.ensurePolished()
            font = button.font()
            font.setPixelSize(14)
            font.setStretch(93)
            font.setWeight(QFont.Weight.Normal)
            metrics = QFontMetrics(font)
            button.setMinimumSize(max(metrics.horizontalAdvance(label) for label in labels) + 28, 40)
        self.install.setVisible(can_install)
        fit_dialog_to_screen(self, QSize(690, 480))

    def set_status(self, message: str):
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def set_downloading(self, active: bool):
        self.downloading = active
        self.progress.setVisible(active)
        self.later.setText(self._cancel_label if active else self._later_label)
        self.later.setEnabled(True)
        for button in (self.install, self.github):
            button.setEnabled(not active)

    def reject(self):
        if self.downloading:
            self.cancel_download.emit()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.downloading:
            self.reject()
            event.ignore()
            return
        super().closeEvent(event)


class UpdateController(QObject):
    def __init__(self, window, executable: Path | None):
        super().__init__(window)
        self.window = window
        self.executable = executable
        self.dialog = None
        self._job = None
        self._complete = None
        self._manual = False
        self._staged = None
        self._install_on_close = False
        self._cancel_download = None
        self._close_after_download = False
        self._startup = QTimer(self)
        self._startup.setSingleShot(True)
        self._startup.timeout.connect(partial(self.check, automatic=True))
        self._poll = QTimer(self)
        self._poll.setInterval(50)
        self._poll.timeout.connect(self._finish_job)

    @property
    def startup_enabled(self) -> bool:
        return self.window.core.profile.value(STARTUP_SETTING, True, type=bool)

    def set_startup_enabled(self, enabled: bool):
        self.window.core.profile.setValue(STARTUP_SETTING, enabled)
        self.window.core.profile.sync()
        if not enabled:
            self._startup.stop()

    def schedule_startup(self):
        if self.executable is not None and self.startup_enabled:
            self._startup.start(1500)

    def check(self, *, automatic: bool = False):
        self._startup.stop()
        if self.dialog is not None:
            self.dialog.show()
            self.dialog.raise_()
            self.dialog.activateWindow()
            return
        if not automatic:
            self._manual = True
            self.window.show_toast("Проверяем обновления…", "Checking for updates…")
        if self._job is None:
            self._run(partial(check_for_update, VERSION), self._show_update)

    def _run(self, action, complete):
        job = Future()

        def work():
            try:
                job.set_result(action())
            except Exception as error:
                job.set_exception(error)

        self._job = job
        self._complete = complete
        try:
            Thread(target=work, daemon=True, name="cs2-update").start()
        except RuntimeError as error:
            job.set_exception(error)
        self._poll.start()

    def _finish_job(self):
        if self._job is None or not self._job.done():
            return
        self._poll.stop()
        job, complete = self._job, self._complete
        self._job = self._complete = None
        complete(job)

    def _show_update(self, job):
        manual, self._manual = self._manual, False
        t = self.window.msg
        try:
            update = job.result()
        except Exception as error:
            if manual:
                self._error(t("Не удалось проверить обновления.", "Could not check for updates."), error)
            return
        if update is None:
            if manual:
                self.window.show_toast("Установлена актуальная версия.", "You have the latest version.")
            return
        self.dialog = UpdateDialog(self.window, update, self.executable is not None)
        self.dialog.install.clicked.connect(self._install)
        self.dialog.cancel_download.connect(self._cancel)
        self.dialog.finished.connect(self._dismiss)
        self.dialog.show()

    def _restart_blocked(self) -> str:
        window = self.window
        t = window.msg
        if window._file_job is not None or window.scan_thread is not None or window._close_after_work:
            return t("Дождитесь завершения текущей операции.", "Wait for the current operation to finish.")
        if (window.core.save and window.core.save.changed) or window.has_pending_quantity():
            return t("Сохраните правки в редакторе перед перезапуском.",
                     "Save your edits in the editor before restarting.")
        return ""

    def _install(self):
        blocked = self._restart_blocked()
        self.dialog.set_status(blocked)
        if blocked:
            return
        if self._staged is not None:
            self._restart()
            return
        t = self.window.msg
        self.dialog.set_status(t("Загружаем и проверяем обновление…", "Downloading and verifying the update…"))
        self.dialog.set_downloading(True)
        cancel = self._cancel_download = Event()
        self._run(partial(stage_update, self.dialog.update, self.executable, cancel=cancel), self._downloaded)

    def _cancel(self):
        self._cancel_download.set()
        self.dialog.later.setEnabled(False)
        self.dialog.set_status(self.window.msg("Отменяем загрузку…", "Cancelling the download…"))

    def _downloaded(self, job):
        cancelled = self._cancel_download.is_set()
        self._cancel_download = None
        self.dialog.set_downloading(False)
        try:
            self._staged = job.result()
        except Exception as error:
            if not cancelled:
                self.dialog.set_status(self.window.msg("Загрузка обновления не удалась.",
                                                       "The update could not be downloaded."))
                self._error(self.dialog.status.text(), error)
                return
        if cancelled:
            self.dialog.reject()
            if self._close_after_download:
                self._close_after_download = False
                self.window.close()
            return
        self._restart()

    def _restart(self):
        blocked = self._restart_blocked()
        self.dialog.set_status(blocked)
        if blocked:
            return
        self._install_on_close = True
        try:
            self.window.close()
        finally:
            self._install_on_close = False

    def can_close(self) -> bool:
        if self.dialog is not None and self.dialog.downloading:
            self._close_after_download = True
            self._cancel()
            self.dialog.raise_()
            return False
        return True

    def finish_close(self) -> bool:
        if self._install_on_close:
            try:
                launch_installer(self._staged, language=self.window.language)
            except Exception as error:
                self._error(self.window.msg("Не удалось запустить установку.",
                                            "Could not start the installer."), error)
                return False
            self._staged = None
        self._startup.stop()
        self._poll.stop()
        if self.dialog is not None:
            self.dialog.reject()
        return True

    def _dismiss(self):
        self.dialog = None
        if self._staged is not None:
            self._staged.cleanup()
            self._staged = None

    def _error(self, message: str, error: Exception):
        dialog = QMessageBox(QMessageBox.Icon.Warning,
                             self.window.msg("Обновление редактора", "Editor update"),
                             message, QMessageBox.StandardButton.Ok, self.dialog or self.window)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setDetailedText(str(error))
        dialog.exec()
