"""Verify the window's update flow with a local release fixture."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import ANY, Mock, patch

from PySide6.QtCore import QRect, QSettings
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from item_catalog import CatalogItem
from qt_backend import EditorCore, ScanResult
from qt_window import MainWindow
from release_updates import ReleaseUpdate


class UpdateWindowTests(TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        profile = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
        self.core = EditorCore(profile=profile)
        self.core.set_language("en")
        self.core.apply_scan_result(ScanResult(root, (), {
            0: CatalogItem("Tear Balm", "", "items", 99, 0x81, 0),
        }))
        self.executable = root / "Editor.exe"
        with patch("qt_window.standalone_executable", return_value=self.executable):
            self.window = MainWindow(self.core, enable_updates=True)
        self.addCleanup(self.close_window)
        self.window.initial_load_timer.stop()
        self.window.show()
        self.window.navigate_section("tools")

    def close_window(self):
        self.core.reset()
        self.window.close()
        self.app.processEvents()

    def wait_for(self, condition):
        for _ in range(100):
            if condition():
                return
            QTest.qWait(20)
        self.fail("Timed out waiting for the update window.")

    def show_release_notes(self):
        update = ReleaseUpdate("1.2.3", "## Fixes\n\n- Inventory sorting")
        with patch("qt_updates.check_for_update", return_value=update):
            self.window.tool_btns["Проверить обновления"].click()
            self.wait_for(lambda: self.window.updates.dialog is not None)
        dialog = self.window.updates.dialog
        self.assertIn("Inventory sorting", dialog.notes.toPlainText())
        self.assertTrue(dialog.isVisible())
        return update, dialog

    def test_release_notes_appear_before_user_approves_download(self):
        staged = Mock()
        with patch("qt_updates.stage_update", return_value=staged) as download, patch(
            "qt_updates.launch_installer"
        ) as install:
            update, dialog = self.show_release_notes()
            download.assert_not_called()
            install.assert_not_called()
            dialog.install.click()
            self.wait_for(lambda: not self.window.isVisible())
            download.assert_called_once_with(update, self.executable, cancel=ANY)
            install.assert_called_once_with(staged, language="en")
            staged.cleanup.assert_not_called()

    def test_dirty_inventory_blocks_the_update_until_it_is_resolved(self):
        _, dialog = self.show_release_notes()
        self.core.change({0: 6})
        with patch("qt_updates.stage_update") as download, patch("qt_updates.launch_installer") as install:
            dialog.install.click()
            self.assertIn("Save your edits", dialog.status.text())
            self.assertTrue(self.core.save.changed)
            download.assert_not_called()
            install.assert_not_called()
            dialog.later.click()
            self.assertTrue(self.window.isVisible())

    def test_disabling_startup_checks_persists_in_the_editor_profile(self):
        self.assertTrue(self.window.update_at_startup.isChecked())
        self.window.update_at_startup.click()
        self.window.updates.schedule_startup()
        self.assertFalse(self.window.updates.startup_enabled)
        self.assertFalse(self.window.updates._startup.isActive())

    def test_worker_start_failure_leaves_update_check_available(self):
        with patch("qt_updates.Thread") as thread, patch.object(self.window.updates, "_error") as report:
            thread.return_value.start.side_effect = RuntimeError("can't start new thread")
            self.window.tool_btns["Проверить обновления"].click()
            self.wait_for(lambda: report.called)
        self.show_release_notes()

    def test_update_dialog_buttons_fit_both_languages_and_download_states(self):
        screen = Mock()
        screen.availableGeometry.return_value = QRect(0, 0, 1024, 768)
        for language in ("en", "ru"):
            self.window.lang.setCurrentIndex(int(language == "en"))
            with patch.object(self.window, "screen", return_value=screen):
                _, dialog = self.show_release_notes()
            try:
                for downloading in (False, True):
                    dialog.set_downloading(downloading)
                    dialog.layout().activate()
                    with self.subTest(language=language, downloading=downloading):
                        self.assertEqual(dialog.width(), 690)
                        for button in (dialog.github, dialog.later, dialog.install):
                            paint_font = button.font()
                            paint_font.setPixelSize(14)
                            paint_font.setStretch(93)
                            paint_font.setWeight(QFont.Weight.Normal)
                            advance = QFontMetrics(paint_font).horizontalAdvance(button.text())
                            left = max(9, (button.width() - advance) // 2)
                            self.assertGreaterEqual(button.width() - left - 14, advance, button.text())
            finally:
                dialog.set_downloading(False)
                dialog.reject()

    def test_update_dialog_fits_a_short_screen(self):
        area = QRect(0, 0, 731, 398)
        screen = Mock()
        screen.availableGeometry.return_value = area
        with patch.object(self.window, "screen", return_value=screen):
            _, dialog = self.show_release_notes()
        self.assertLessEqual(dialog.frameGeometry().height(), area.height())
        self.assertLessEqual(dialog.frameGeometry().width(), area.width())
        for button in (dialog.github, dialog.later, dialog.install):
            self.assertTrue(button.isVisible())
            self.assertTrue(dialog.rect().contains(button.geometry()))

    def test_cancel_during_download_discards_a_late_result(self):
        release_download = Event()
        staged = Mock()
        self.addCleanup(release_download.set)

        def finish_download(*args, **kwargs):
            release_download.wait(timeout=3)
            return staged

        with patch("qt_updates.stage_update", side_effect=finish_download) as download, patch(
                "qt_updates.launch_installer") as install:
            _, dialog = self.show_release_notes()
            dialog.install.click()
            self.wait_for(lambda: download.called)
            self.assertTrue(dialog.later.isEnabled())
            dialog.later.click()
            self.assertTrue(download.call_args.kwargs["cancel"].is_set())
            release_download.set()
            self.wait_for(lambda: self.window.updates.dialog is None)
            self.assertTrue(self.window.isVisible())
            staged.cleanup.assert_called_once()
            install.assert_not_called()

    def test_close_cancels_the_download_and_finishes_closing(self):
        release_download = Event()
        staged = Mock()
        self.addCleanup(release_download.set)

        def finish_download(*args, **kwargs):
            release_download.wait(timeout=3)
            return staged

        with patch("qt_updates.stage_update", side_effect=finish_download) as download, patch(
                "qt_updates.launch_installer") as install:
            _, dialog = self.show_release_notes()
            dialog.install.click()
            self.wait_for(lambda: download.called)
            self.assertFalse(self.window.close())
            self.assertTrue(download.call_args.kwargs["cancel"].is_set())
            release_download.set()
            self.wait_for(lambda: not self.window.isVisible())
            staged.cleanup.assert_called_once()
            install.assert_not_called()
