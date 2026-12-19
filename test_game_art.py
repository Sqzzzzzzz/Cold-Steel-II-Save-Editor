from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from threading import Barrier, Event, get_ident
from time import sleep
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from PySide6.QtCore import QThreadPool
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication

from game_art import (ART_PACKAGES, ASSETS, GENERATED_ART, BackdropFrame, _decompress_type1,
                      _pkg_textures, import_art, prepare_art, steam_logo)
from qt_backend import find_game_install


class GameArtworkTests(TestCase):
    def test_package_reads_only_requested_texture(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'textures.pkg'
            tokens = b'ab\xff\x02\x04\xff\xff'
            compressed = pack('<III', 7, 12 + len(tokens), 255) + tokens
            path.write_bytes(pack('<2I64s4I', 0, 1, b'texture', 7, len(compressed), 88, 1) + compressed)
            self.assertEqual(_pkg_textures(path, {'texture'}), {'texture': b'ababab\xff'})
            with self.assertRaisesRegex(ValueError, 'Required textures missing'):
                _pkg_textures(path, {'missing'})

    def test_decompression_rejects_out_of_bounds_reference(self):
        with self.assertRaisesRegex(ValueError, 'reference'):
            _decompress_type1(pack('<III', 3, 15, 255) + b'\xff\x01\x03', 3)

    def test_decompression_rejects_an_oversized_literal_run(self):
        payload = b"x" * 8192
        with self.assertRaisesRegex(ValueError, "exceeds its declared size"):
            _decompress_type1(pack("<III", 1, len(payload) + 12, 255) + payload, 1)

    def test_texture_reader_reports_an_index_short_read_as_invalid_art(self):
        class ShortRead(BytesIO):
            def read(self, size=-1):
                return super().read(size - 1 if self.tell() == 8 else size)

        payload = pack("<2I64s4I", 0, 1, b"texture", 1, 13, 88, 1)
        with patch.object(Path, "open", return_value=ShortRead(payload)):
            with self.assertRaisesRegex(ValueError, "Truncated Cold Steel II package index"):
                _pkg_textures(Path("textures.pkg"), {"texture"})

    @skipUnless(os.name == "nt", "Steam registry lookup runs on Windows")
    def test_steam_logo_uses_the_library_when_registry_path_is_not_text(self):
        import winreg

        app = QApplication.instance() or QApplication([])
        self.addCleanup(app.processEvents)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            game = root / "steamapps/common/Trails of Cold Steel II"
            logo = root / "appcache/librarycache/748490/logo.png"
            logo.parent.mkdir(parents=True)
            image = QImage(16, 16, QImage.Format.Format_RGB32)
            image.fill(0xFF123456)
            self.assertTrue(image.save(str(logo)))
            with patch("winreg.OpenKey"), patch("winreg.QueryValueEx", return_value=(42, winreg.REG_DWORD)):
                self.assertFalse(steam_logo(game).isNull())

    def test_backdrop_frame_is_displayed_while_the_cache_is_written(self):
        app = QApplication.instance() or QApplication([])
        self.addCleanup(app.processEvents)
        image = QImage(16, 16, QImage.Format.Format_RGB32)
        image.fill(0xFF123456)
        frame = Mock()
        frame.isValid.return_value = True
        frame.startTime.return_value = BackdropFrame.timestamp * 1000
        frame.toImage.return_value = image
        entered = Event()
        finished = Event()
        writer_thread = []

        def save(*args):
            writer_thread.append(get_ident())
            entered.set()
            finished.wait(2)

        with TemporaryDirectory() as directory:
            path = Path(directory) / "backdrop.jpg"
            with patch.object(QMediaPlayer, "setSource"), patch("game_art.save_art", side_effect=save) as writer:
                backdrop = BackdropFrame(Path(directory) / "intro.avi", path)
                ready = []
                backdrop.ready.connect(ready.append)
                try:
                    backdrop._frame(frame)
                    self.assertTrue(entered.wait(2))
                    self.assertEqual(ready, [image])
                    self.assertNotEqual(writer_thread, [get_ident()])
                    writer.assert_called_once_with(image, path, "JPG")
                finally:
                    finished.set()
                    QThreadPool.globalInstance().waitForDone(3000)

    def test_import_matches_the_approved_art_and_preserves_game_packages(self):
        game = find_game_install()
        if game is None:
            self.skipTest('Cold Steel II Steam installation unavailable')
        system = game / 'data/asset/D3D11_us/I_SYSTEM.pkg'
        if not system.is_file():
            self.skipTest('Cold Steel II game textures unavailable')
        before = sha256(system.read_bytes()).digest()
        with TemporaryDirectory() as directory:
            output = Path(directory)
            import_art(game, output)
            for name in ('item-atlas.png', 'secondary-atlas.png', 'master-atlas.png', 'menu-atlas.png',
                         'arrow-up.png', 'arrow-down.png', 'fish-art.png', 'blade-ii.png', 'shining-pom.png', 'thors.png'):
                with self.subTest(name=name):
                    image = QImage(str(output / name))
                    self.assertFalse(image.isNull())
                    reference = ASSETS / name
                    if reference.is_file():
                        self.assertEqual(image, QImage(str(reference)))
        self.assertEqual(sha256(system.read_bytes()).digest(), before)


class SharedArtworkCacheTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.game = root / "game"
        for package in ART_PACKAGES:
            source = self.game / package
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(b"fixture")
        self.enterContext(patch("game_art.ASSETS", root / "bundled"))
        self.enterContext(patch("game_art.ART_CACHE", root / "cache"))
        self.extract = self.enterContext(patch("game_art.import_art", side_effect=self.write_atlases))

    @staticmethod
    def write_atlases(game, destination):
        destination.mkdir(parents=True, exist_ok=True)
        for filename in GENERATED_ART:
            (destination / filename).write_bytes(b"image")

    def test_repairs_a_cache_with_a_missing_or_empty_secondary_atlas(self):
        destination = prepare_art(self.game)
        secondary = destination / "secondary-atlas.png"
        secondary.unlink()
        self.assertEqual(prepare_art(self.game), destination)
        self.assertTrue(secondary.is_file())
        self.assertEqual(self.extract.call_count, 2)
        secondary.write_bytes(b"")
        self.assertEqual(prepare_art(self.game), destination)
        self.assertGreater(secondary.stat().st_size, 0)
        self.assertEqual(self.extract.call_count, 3)

    def test_changing_a_source_package_invalidates_the_cache(self):
        destination = prepare_art(self.game)
        (self.game / ART_PACKAGES[0]).write_bytes(b"changed package")
        self.assertNotEqual(prepare_art(self.game), destination)
        self.assertEqual(self.extract.call_count, 2)

    def test_rejected_import_is_retried_if_the_original_sources_return(self):
        source = self.game / ART_PACKAGES[0]
        original = source.read_bytes()
        original_stat = source.stat()

        def extract(game, destination):
            self.write_atlases(game, destination)
            source.write_bytes(b"changed while reading")

        self.extract.side_effect = extract
        with self.assertRaisesRegex(ValueError, "changed during import"):
            prepare_art(self.game)
        source.write_bytes(original)
        os.utime(source, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
        self.extract.side_effect = self.write_atlases
        prepare_art(self.game)
        self.assertEqual(self.extract.call_count, 2)

    def test_concurrent_scans_share_one_import(self):
        start = Barrier(2)

        def extract(game, destination):
            sleep(0.1)
            self.write_atlases(game, destination)

        self.extract.side_effect = extract

        def scan():
            start.wait(timeout=2)
            return prepare_art(self.game)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(scan)
            second = pool.submit(scan)
            self.assertEqual(first.result(timeout=3), second.result(timeout=3))
        self.extract.assert_called_once()
