"""Verify the window's update flow with a local release fixture."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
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
            download.assert_called_once_with(update, self.executable)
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
