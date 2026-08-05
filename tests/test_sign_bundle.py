from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts.sign_macos_bundle import (
    MACHO_MAGICS,
    is_macho,
    macho_signature_is_reusable,
    make_runtime_resources_read_only,
    nested_bundles,
    rebuild_helper_runtime_view,
    run_codesign,
    runtime_process_bundle,
    unique_machos,
)


class SignBundleTests(unittest.TestCase):
    def test_runtime_process_bundle_requires_metadata_and_macho(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "semaCAD.app"
            bundle = app / "Contents/Resources/bin"
            bundle.mkdir(parents=True)
            (bundle / "Info.plist").write_text("plist", encoding="utf-8")
            executable = bundle / "freecad"
            executable.write_bytes(next(iter(MACHO_MAGICS)) + b"payload")

            self.assertEqual(runtime_process_bundle(app), bundle)
            executable.write_bytes(b"not-macho")
            with self.assertRaisesRegex(ValueError, "runtime process executable"):
                runtime_process_bundle(app)

    def test_runtime_process_bundle_is_resealed_after_inner_code(self) -> None:
        source = (
            Path(__file__).resolve().parents[1] / "scripts/sign_macos_bundle.py"
        ).read_text(encoding="utf-8")
        runtime_seal = source.index("run_codesign(\n        runtime_bundle,")
        self.assertLess(source.index("for path in machos:"), runtime_seal)
        self.assertLess(source.index("for bundle in nested_bundles(app):"), runtime_seal)
        self.assertLess(
            runtime_seal,
            source.index("rebuild_helper_runtime_view(app", runtime_seal),
        )
        self.assertIn('str(runtime_bundle),', source[runtime_seal:])

    def test_runtime_resources_are_read_only_before_outer_seal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "semaCAD.app"
            helper = app / "Contents/Helpers/SemaCADShadowWorker.app"
            roots = [app / "Contents/Resources"]
            roots.extend(
                helper / "Contents" / name for name in ("lib", "Mod", "Ext", "share")
            )
            for root in roots:
                root.mkdir(parents=True)
                executable = root / "runtime"
                executable.write_bytes(b"runtime")
                executable.chmod(0o755)

            make_runtime_resources_read_only(app, helper)

            for root in roots:
                self.assertEqual(root.stat().st_mode & 0o222, 0)
                executable = root / "runtime"
                self.assertEqual(executable.stat().st_mode & 0o222, 0)
                self.assertNotEqual(executable.stat().st_mode & 0o111, 0)

    @mock.patch("scripts.sign_macos_bundle.subprocess.run")
    def test_only_matching_runtime_timestamp_signature_is_reused(
        self, run: mock.Mock
    ) -> None:
        run.side_effect = [
            subprocess.CompletedProcess(args=["codesign"], returncode=0),
            subprocess.CompletedProcess(
                args=["codesign"],
                returncode=0,
                stderr=(
                    "Authority=Developer ID Application: Example\n"
                    "Timestamp=Aug 4, 2026\n"
                    "Runtime Version=26.0.0\n"
                ),
            ),
        ]

        self.assertTrue(
            macho_signature_is_reusable(
                Path("runtime.dylib"),
                "Developer ID Application: Example",
                hardened_runtime=True,
                timestamp=True,
            )
        )

    @mock.patch("scripts.sign_macos_bundle.subprocess.run")
    def test_missing_timestamp_signature_is_not_reused(self, run: mock.Mock) -> None:
        run.side_effect = [
            subprocess.CompletedProcess(args=["codesign"], returncode=0),
            subprocess.CompletedProcess(
                args=["codesign"],
                returncode=0,
                stderr=(
                    "Authority=Developer ID Application: Example\n"
                    "Signed Time=Aug 4, 2026\n"
                    "Runtime Version=26.0.0\n"
                ),
            ),
        ]

        self.assertFalse(
            macho_signature_is_reusable(
                Path("runtime.dylib"),
                "Developer ID Application: Example",
                hardened_runtime=True,
                timestamp=True,
            )
        )

    @mock.patch("scripts.sign_macos_bundle.time.sleep")
    @mock.patch("scripts.sign_macos_bundle.subprocess.run")
    def test_timestamp_failure_is_retried_but_remains_bounded(
        self, run: mock.Mock, sleep: mock.Mock
    ) -> None:
        run.side_effect = [
            subprocess.CompletedProcess(
                args=["codesign"],
                returncode=1,
                stderr="A timestamp was expected but was not found.",
            ),
            subprocess.CompletedProcess(
                args=["codesign"],
                returncode=1,
                stderr="The timestamp service is not available.",
            ),
            subprocess.CompletedProcess(args=["codesign"], returncode=0),
        ]

        run_codesign(
            Path("runtime.dylib"),
            "Developer ID Application: Example",
            hardened_runtime=True,
            timestamp=True,
        )

        self.assertEqual(run.call_count, 3)
        self.assertEqual(sleep.call_args_list, [mock.call(1), mock.call(2)])

    @mock.patch("scripts.sign_macos_bundle.subprocess.run")
    def test_non_timestamp_codesign_failure_is_not_retried(self, run: mock.Mock) -> None:
        run.return_value = subprocess.CompletedProcess(
            args=["codesign"], returncode=1, stderr="errSecInternalComponent"
        )

        with self.assertRaisesRegex(RuntimeError, "errSecInternalComponent"):
            run_codesign(
                Path("runtime.dylib"),
                "Developer ID Application: Example",
                hardened_runtime=True,
                timestamp=True,
            )

        self.assertEqual(run.call_count, 1)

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
