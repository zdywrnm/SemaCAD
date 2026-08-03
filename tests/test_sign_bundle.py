from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from scripts.sign_macos_bundle import (
    MACHO_MAGICS,
    is_macho,
    nested_bundles,
    rebuild_helper_runtime_view,
    unique_machos,
)


class SignBundleTests(unittest.TestCase):
    def test_macho_magic_detection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "helper"
            binary.write_bytes(next(iter(MACHO_MAGICS)) + b"payload")
            self.assertTrue(is_macho(binary))

    def test_non_macho_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            text = Path(directory) / "helper.py"
            text.write_text("print('hello')", encoding="utf-8")
            self.assertFalse(is_macho(text))

    def test_nested_helper_bundle_is_discovered_inside_out(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "semaCAD.app"
            helper = app / "Contents/Helpers/SemaCADShadowWorker.app"
            framework = helper / "Contents/Frameworks/Test.framework"
            framework.mkdir(parents=True)
            bundles = nested_bundles(app)
            self.assertEqual(bundles, [framework, helper])

    def test_hard_linked_machos_are_signed_once(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "semaCAD.app"
            outer = app / "Contents/Resources/lib/runtime.dylib"
            shadow = app / "Contents/Helpers/Worker.app/Contents/lib/runtime.dylib"
            outer.parent.mkdir(parents=True)
            shadow.parent.mkdir(parents=True)
            outer.write_bytes(next(iter(MACHO_MAGICS)) + b"payload")
            shadow.hardlink_to(outer)
            paths = unique_machos(app)
            self.assertEqual(len(paths), 1)
            self.assertEqual(paths[0], shadow)

    def test_runtime_view_replaces_stale_copy_with_clone(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "semaCAD.app"
            source = app / "Contents/Resources/lib/runtime.dylib"
            helper = app / "Contents/Helpers/SemaCADShadowWorker.app"
            helper_contents = helper / "Contents"
            source.parent.mkdir(parents=True)
            helper_contents.mkdir(parents=True)
            source.write_bytes(next(iter(MACHO_MAGICS)) + b"signed")
            for name in ("Mod", "Ext", "share"):
                (app / "Contents/Resources" / name).mkdir(parents=True)
            stale = helper_contents / "lib/runtime.dylib"
            stale.parent.mkdir(parents=True)
            stale.write_bytes(b"stale")

            rebuild_helper_runtime_view(app, helper)

            linked = helper_contents / "lib/runtime.dylib"
            self.assertEqual(linked.read_bytes(), source.read_bytes())
            self.assertNotEqual(linked.stat().st_ino, source.stat().st_ino)
