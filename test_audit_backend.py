"""Regression coverage for catalog localization and profile recovery."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings

from item_catalog import CatalogItem
from qt_backend import EditorCore, ITEM_TABLE, ScanResult, find_game_install, read_english_catalog
from save_storage import SteamSaveStorage


class BackendAuditTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.profile = QSettings(str(self.root / "settings.ini"), QSettings.Format.IniFormat)

    def test_explicit_english_translation_is_used_for_a_russian_base_item(self):
        core = EditorCore(profile=self.profile)
        core.apply_scan_result(ScanResult(self.root, (), {
            0: CatalogItem("Зелье", "Восстанавливает здоровье", "items", 99, 0x81, 0),
        }, translations={"en": {0: ("Potion", "")}}))
        core.set_language("en")
        self.assertEqual(core.item_name(0), "Potion")
        self.assertEqual(core.details_text(0), "")

    def test_english_catalog_import_includes_listed_read_only_items(self):
        items = {
            0: CatalogItem("Tear Balm", "Restores HP", "items", 99, 0x81, 0),
            1: CatalogItem("Journal", "A travel journal", "key", 1, 0x82, 0, editable=False),
            2: CatalogItem("Internal entry", "A hidden item", "items", 1, 0x81, 0, editable=False, listed=False),
        }
        with patch("qt_backend.read_catalog", return_value=items):
            self.assertEqual(read_english_catalog(self.root / ITEM_TABLE), {
                0: ("Tear Balm", "Restores HP"),
                1: ("Journal", "A travel journal"),
            })

    def test_latest_uses_steam_when_the_remembered_directory_is_inaccessible(self):
        fallback = self.root / "steam"
        storage = Mock(spec=SteamSaveStorage)
        storage.latest.side_effect = [PermissionError("No directory listing access"), object()]
        core = EditorCore(profile=self.profile, storage=storage)
        core.settings["save_directory"] = str(self.root)
        with patch("qt_backend.STEAM_SAVE_DIRECTORY", fallback):
            core.read_save()
        self.assertEqual([call.args for call in storage.latest.call_args_list], [(self.root,), (fallback,)])

    @skipUnless(os.name == "nt", "Windows Steam registry")
    def test_discovery_ignores_a_non_string_steam_registry_path(self):
        steam = self.root / "Steam"
        default = steam / "steamapps/common/Trails of Cold Steel II"
        library = self.root / "Other Library"
        game = library / "steamapps/common/Trails of Cold Steel II"
        (game / ITEM_TABLE).parent.mkdir(parents=True)
        (game / ITEM_TABLE).touch()
        (steam / "steamapps").mkdir(parents=True)
        escaped = str(library).replace("\\", "\\\\")
        (steam / "steamapps/libraryfolders.vdf").write_text(f'"path" "{escaped}"', encoding="utf-8")
        with (patch("qt_backend.STEAM_GAME", default), patch("winreg.OpenKey"),
              patch("winreg.QueryValueEx", return_value=(42, 4))):
            self.assertEqual(find_game_install(), game)
