from __future__ import annotations

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SparkleIntegrationTests(unittest.TestCase):
    def test_archive_is_exactly_pinned(self) -> None:
        source = (ROOT / "scripts/fetch_sparkle.sh").read_text(encoding="utf-8")
        self.assertIn("VERSION=2.9.5", source)
        self.assertIn("EXPECTED_BYTES=15557500", source)
        self.assertIn(
            "EXPECTED_SHA256=015336b601493e05c237964954bff6191370003d94edefe663724c88840d73cc",
            source,
        )
        self.assertIn('mktemp -d "${CACHE_ROOT}/.Sparkle-${VERSION}.extract.XXXXXX"', source)
        self.assertNotIn('if [[ ! -d "${EXTRACTED}" ]]', source)

    def test_objcpp_bridge_uses_explicit_host_bundle_on_main_thread(self) -> None:
        bridge = (ROOT / "native/updater/semacad_updater.mm").read_text(encoding="utf-8")
        self.assertIn("SPUUpdater", bridge)
        self.assertIn("SPUStandardUserDriver", bridge)
        self.assertIn("initWithHostBundle:hostBundle", bridge)
        self.assertIn("applicationBundle:applicationBundle", bridge)
        self.assertIn("semaCADRunningApplicationBundle", bridge)
        self.assertIn("[NSBundle mainBundle]", bridge)
        self.assertIn("[runtimePath hasPrefix:hostPrefix]", bridge)
        self.assertNotIn("applicationBundle:hostBundle", bridge)
        self.assertIn("[NSThread isMainThread]", bridge)
        self.assertIn("shouldPostponeRelaunchForUpdate", bridge)
        self.assertIn("allowedChannelsForUpdater", bridge)
        self.assertIn("dladdr", bridge)
        self.assertIn("_NSGetExecutablePath", bridge)
        self.assertIn("bundle.bundleIdentifier", bridge)
        self.assertIn('objectForInfoDictionaryKey:@"CFBundleVersion"', bridge)
        self.assertLess(
            bridge.index("dladdr"),
            bridge.index("arguments.firstObject"),
            "the bridge image must be preferred over launcher-controlled argv[0]",
        )
        self.assertNotIn("downloadTask", bridge)

    def test_python_service_is_only_a_narrow_bridge_client(self) -> None:
        service = (
            ROOT / "src/workbench/Mod/SemaCAD/semacad_ui/update_service.py"
        ).read_text(encoding="utf-8")
        self.assertIn("ctypes.CDLL", service)
        self.assertIn('ancestor.name == "Contents"', service)
        self.assertIn("Gui.getMainWindow().close", service)
        self.assertIn("Gui.getDocument(document.Name)", service)
        self.assertIn('getattr(gui_document, "Modified", True)', service)
        self.assertNotIn('getattr(document, "Touched"', service)
        self.assertNotIn("urllib", service)
        self.assertNotIn("requests", service)
        for runtime in (ROOT / "src/semacad_agent").glob("*.py"):
            runtime_source = runtime.read_text(encoding="utf-8")
            self.assertNotIn("semacad_updater", runtime_source)
            self.assertNotIn("SPUStandardUpdaterController", runtime_source)

    def test_non_sandbox_embedding_removes_xpc_and_preserves_supported_helpers(self) -> None:
        embed = (ROOT / "scripts/embed_sparkle.sh").read_text(encoding="utf-8")
        verifier = (ROOT / "scripts/verify_release_bundle.sh").read_text(encoding="utf-8")
        self.assertIn("XPCServices", embed)
        self.assertIn('rm -f "${DESTINATION_FRAMEWORK}/XPCServices"', embed)
        self.assertIn("Installer.xpc", verifier)
        self.assertIn("Downloader.xpc", verifier)
        self.assertIn("Versions/B/Autoupdate", verifier)
        self.assertIn("Versions/B/Updater.app", verifier)

    def test_info_plist_settings_are_fixed_and_manual_install_only(self) -> None:
        build = (ROOT / "scripts/build_dev_app.sh").read_text(encoding="utf-8")
        signer = (ROOT / "scripts/sign_release.sh").read_text(encoding="utf-8")
        verifier = (ROOT / "scripts/verify_release_bundle.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("Contents/Resources/bin/Info.plist", signer)
        self.assertIn("com.semacad.desktop.dev.runtime", build)
        self.assertIn("com.semacad.desktop.runtime", signer)
        self.assertIn("semaCAD runtime bundle metadata is invalid", verifier)
        expected = {
            "SUFeedURL": "https://zdywrnm.github.io/SemaCAD/appcast-beta.xml",
            "SUEnableAutomaticChecks": "YES",
            "SUScheduledCheckInterval": "86400",
            "SUAutomaticallyUpdate": "NO",
            "SUAllowsAutomaticUpdates": "NO",
            "SUEnableSystemProfiling": "NO",
            "SUEnableJavaScript": "NO",
            "SUVerifyUpdateBeforeExtraction": "YES",
            "SURequireSignedFeed": "YES",
            "SURelaunchHostBundle": "YES",
            "SUSignedFeedFailureExpirationInterval": "0",
        }
        for key, value in expected.items():
            self.assertIn(key, build)
            self.assertIn(value, build)
        self.assertIn("SURelaunchHostBundle", signer)
        self.assertIn("Sparkle must relaunch the outer semaCAD host bundle", verifier)

        controller = (
            ROOT / "src/workbench/Mod/SemaCAD/semacad_ui/controller.py"
        ).read_text(encoding="utf-8")
        self.assertIn("semaCAD 默认每日检查 Beta 更新", controller)
        self.assertIn('os.environ.get("SEMACAD_GUI_TEST_ROOT")', controller)


if __name__ == "__main__":
    unittest.main()
