"""Verify catalog window behavior with a small synthetic catalog."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QRect, QSettings, QSize, Qt
from PySide6.QtWidgets import QApplication

from item_catalog import CatalogItem
from qt_backend import EditorCore, ScanResult
from qt_changes_dialog import ChangesDialog
from qt_window import MainWindow


class CatalogWindowTests(TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        profile = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
        core = EditorCore(profile=profile)
        core.apply_scan_result(ScanResult(root, (), {
            item_id: CatalogItem(f"Sample {item_id}", "", "items", 99, 0x81, 0)
            for item_id in range(10)
        }))
        self.window = MainWindow(core)
        self.addCleanup(self.window.close)
        self.window.initial_load_timer.stop()
        self.window.show()
        self.window.navigate_section("catalog")

    def test_quantity_header_fits_the_compact_russian_layout(self):
        window = self.window
        window.lang.setCurrentIndex(0)
        window.fit_work_area(QSize(1280, 720))
        window.resize(1280, 720)
        self.app.processEvents()
        for table in (window.cat_table, window.inv_table):
            self.assertEqual(table.model().headers[3], "Кол-во")
        window.fit_work_area(QSize(1600, 900))
        window.resize(1600, 900)
        self.app.processEvents()
        for table in (window.cat_table, window.inv_table):
            self.assertEqual(table.model().headers[3], "В инвентаре")
        window.lang.setCurrentIndex(1)
        self.assertEqual(window.cat_table.model().headers[3], "Owned")

    def test_sort_preserves_full_and_disjoint_row_selection(self):
        window = self.window
        table = window.cat_table
        selection = table.selectionModel()
        model = table.model()
        select = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        for item_id in (2, 4, 5, 6, 9):
            selection.select(model.index_for_id(item_id), select)

        def verify(ids):
            self.assertCountEqual(window.selected_ids(table), ids)
            self.assertCountEqual(window.selected_ids(table), [
                index.data(Qt.ItemDataRole.UserRole) for index in selection.selectedRows()
            ])

        verify((2, 4, 5, 6, 9))
        window.sort_rows("catalog", 1)
        verify((2, 4, 5, 6, 9))
        table.selectAll()
        window.sort_rows("catalog", 1)
        verify(range(10))

    def test_selected_ids_are_unique_for_overlapping_ranges(self):
        table = self.window.cat_table
        model = table.model()
        selected = QItemSelection()
        last_column = model.columnCount() - 1
        selected.select(model.index(1, 0), model.index(4, last_column))
        selected.select(model.index(3, 0), model.index(7, last_column))
        table.selectionModel().select(selected, QItemSelectionModel.SelectionFlag.Select)
        expected = [index.data(Qt.ItemDataRole.UserRole) for index in table.selectionModel().selectedRows()]
        self.assertEqual(self.window.selected_ids(table), expected)

    def test_change_review_fits_a_small_work_area(self):
        area = QRect(0, 0, 731, 398)
        with patch.object(self.window, "screen", return_value=Mock(availableGeometry=lambda: area)):
            dialog = ChangesDialog(self.window, "overwrite")
        self.addCleanup(dialog.reject)
        dialog.show()
        self.app.processEvents()
        self.assertLessEqual(dialog.frameGeometry().width(), area.width())
        self.assertLessEqual(dialog.frameGeometry().height(), area.height())
        self.assertTrue(dialog.back.isVisible())
        self.assertTrue(dialog.proceed.isVisible())
