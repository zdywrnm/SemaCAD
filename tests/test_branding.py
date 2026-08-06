from __future__ import annotations

import struct
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as handle:
        signature = handle.read(24)
    if signature[:8] != b"\x89PNG\r\n\x1a\n" or signature[12:16] != b"IHDR":
        raise AssertionError(f"not a PNG: {path}")
    return struct.unpack(">II", signature[16:24])


class BrandingTests(unittest.TestCase):
    def test_macos_branding_uses_semacad_icon_and_splash(self) -> None:
        icon = ROOT / "packaging/macos/assets/semacad-app-icon.png"
        splash = ROOT / "packaging/macos/assets/semacad-splash.png"
        workbench_icon = ROOT / "src/workbench/Mod/SemaCAD/Resources/icons/semacad.png"
        self.assertEqual(png_size(icon), (1024, 1024))
        self.assertEqual(png_size(splash), (960, 540))
        self.assertEqual(png_size(workbench_icon), (256, 256))

        fields = {
            item.tag: item.text
            for item in ET.parse(ROOT / "packaging/macos/branding.xml").getroot()
        }
        self.assertEqual(fields["Application"], "semaCAD")
        self.assertEqual(fields["WindowTitle"], "semaCAD")
        self.assertEqual(fields["ExeVersion"], "0.2.0")
        self.assertEqual(
            fields["SplashScreen"],
            "share/semaCAD/branding/semacad-splash.png",
        )
        self.assertNotIn("freecadsplash", fields.values())
        self.assertEqual(
            fields["MaintainerUrl"],
            "https://github.com/zdywrnm/SemaCAD",
        )

    def test_workbench_disables_bytecode_writes_inside_signed_bundle(self) -> None:
        module = ROOT / "src/workbench/Mod/SemaCAD"
        for entrypoint in (module / "Init.py", module / "InitGui.py"):
            source = entrypoint.read_text(encoding="utf-8")
            self.assertIn("sys.dont_write_bytecode = True", source)
        runtime_client = (
            module / "semacad_ui" / "runtime_client.py"
        ).read_text(encoding="utf-8")
        self.assertIn('"sys.dont_write_bytecode=True;"', runtime_client)
        builder = (ROOT / "scripts/build_dev_app.sh").read_text(encoding="utf-8")
        signer = (ROOT / "scripts/sign_release.sh").read_text(encoding="utf-8")
        verifier = (ROOT / "scripts/verify_release_bundle.sh").read_text(
            encoding="utf-8"
        )
        for source in (builder, signer, verifier):
            self.assertIn("LSEnvironment:PYTHONDONTWRITEBYTECODE", source)
        self.assertIn("signed runtime resources are writable", verifier)

    def test_freecad_upstream_simplified_chinese_is_the_default(self) -> None:
        template = ET.parse(ROOT / "packaging/macos/semacad-user.cfg")
        language = template.find(".//FCText[@Name='Language']")
        self.assertIsNotNone(language)
        self.assertEqual(language.text, "Chinese (Simplified)")

        init_gui = (
            ROOT / "src/workbench/Mod/SemaCAD/InitGui.py"
        ).read_text(encoding="utf-8")
        bootstrap = (
            ROOT / "src/workbench/Mod/SemaCAD/semacad_ui/bootstrap.py"
        ).read_text(encoding="utf-8")
        self.assertIn("schedule_bootstrap", init_gui)
        self.assertIn('{"", "Simplified Chinese"}', bootstrap)
        self.assertIn('preferences.SetString("Language", "Chinese (Simplified)")', bootstrap)
        self.assertIn('preferences.SetString(key, "PartDesignWorkbench")', bootstrap)
        self.assertIn('Gui.runCommand("Start_Start")', bootstrap)
        self.assertIn("mdi.subWindowList()", bootstrap)
        branding = ET.parse(ROOT / "packaging/macos/branding.xml").getroot()
        self.assertEqual(branding.findtext("StartWorkbench"), "PartDesignWorkbench")

    def test_pristine_source_verification_never_loads_a_python_file(self) -> None:
        verifier = (ROOT / "scripts/verify_freecad_runtime.sh").read_text(
            encoding="utf-8"
        )
        pristine_exit = verifier.index("SEMACAD_SOURCE_PRISTINE_OK")
        python_probe = verifier.index("VERIFY_OUTPUT=")
        self.assertLess(pristine_exit, python_probe)
        self.assertIn('if [[ "${MODE}" == "--require-pristine" ]]', verifier)

        for script_name in (
            "test_agent_runtime.sh",
            "test_benchmarks.sh",
            "test_freecad.sh",
            "test_shadow_sandbox.sh",
            "test_workbench.sh",
            "test_workbench_widgets.sh",
        ):
            source = (ROOT / "scripts" / script_name).read_text(encoding="utf-8")
            self.assertNotIn("/Applications/FreeCAD.app", source)

    def test_release_script_promotes_development_metadata_before_signing(self) -> None:
        signer = (ROOT / "scripts/sign_release.sh").read_text(encoding="utf-8")
        verifier = (ROOT / "scripts/verify_release_bundle.sh").read_text(
            encoding="utf-8"
        )
        signing_call = signer.index('"${REPO_DIR}/scripts/sign_macos_bundle.py"')
        self.assertLess(
            signer.index("Set :CFBundleIdentifier com.semacad.desktop"),
            signing_call,
        )
        self.assertLess(
            signer.index("packaging/macos/branding.xml"),
            signing_call,
        )
        self.assertIn("bundle identifier is not com.semacad.desktop", verifier)
        self.assertIn("com.semacad.desktop.runtime", signer)
        self.assertIn('codesign --verify --strict --verbose=2 "${RUNTIME_BUNDLE}"', verifier)
        self.assertIn('codesign --verify --strict --verbose=2 "${RUNTIME_EXECUTABLE}"', verifier)
        self.assertIn("runtime process bundle seal is invalid", verifier)
        self.assertIn("bundle version is not 0.2.0", verifier)
        self.assertNotIn("VERSION=${3:-", signer)
        self.assertNotIn("BUILD=${4:-", signer)
        self.assertIn("LSMinimumSystemVersion ${MINIMUM_SYSTEM}", signer)
        self.assertIn("development placeholder", verifier)

    def test_release_dmg_is_signed_before_notarization(self) -> None:
        creator = (ROOT / "scripts/create_dmg.sh").read_text(encoding="utf-8")
        notarizer = (ROOT / "scripts/notarize_dmg.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("Developer ID Application identity is required", creator)
        self.assertLess(
            creator.index('verify_release_bundle.sh" "${APP}" --pre-notarization'),
            creator.index("hdiutil create"),
        )
        self.assertLess(
            creator.index('codesign --verify --deep --strict --verbose=4 "${STAGING}/semaCAD.app"'),
            creator.index("hdiutil create"),
        )
        self.assertLess(
            creator.index("hdiutil create"),
            creator.index('codesign --force --timestamp --sign "${IDENTITY}"'),
        )
        self.assertIn("cleanup_staging()", creator)
        self.assertIn('chmod -R u+w "${STAGING}"', creator)
        self.assertIn('rm -rf "${STAGING}"', creator)
        self.assertIn("codesign --verify --verbose=2", creator)
        self.assertIn("--type open", notarizer)
        self.assertIn("context:primary-signature", notarizer)

    def test_beta_release_is_fail_closed_until_all_external_evidence_exists(self) -> None:
        release = (ROOT / "scripts/release_beta.sh").read_text(encoding="utf-8")
        self.assertIn("verify_beta_evidence.py", release)
        self.assertLess(release.index("verify_beta_evidence.py"), release.index("gh release create"))
        self.assertLess(release.index("gh release download"), release.index("git -C \"${PAGES_WORKTREE}\" push"))
        self.assertIn('rev-parse "${RELEASE_TAG}^{commit}"', release)
        self.assertIn("Release tag is missing or does not point", release)
        self.assertIn("--maximum-deltas 0", release)
        self.assertIn("--maximum-versions 3", release)
        self.assertIn("sparkle:edSignature=", release)
        self.assertIn("sparkle-signatures:", release)
        self.assertNotIn("'sparkle:signature='", release)
        self.assertEqual(release.count('"${SPARKLE_BIN}/sign_update"'), 3)
        self.assertIn(
            '--release-notes-url-prefix "https://zdywrnm.github.io/SemaCAD/"',
            release,
        )
        self.assertIn('--verify "${APPCAST}"', release)
        self.assertIn(
            '--verify "${ARCHIVE_DMG}" "${ENCLOSURE_SIGNATURE}"', release
        )
        self.assertIn(
            '--verify "${APPCAST_RELEASE_NOTES}" "${RELEASE_NOTES_SIGNATURE}"',
            release,
        )
        self.assertIn('and @url=\'${EXPECTED_ENCLOSURE_URL}\'', release)
        self.assertIn('"${ENCLOSURE_LENGTH}" != "${BYTES}"', release)
        self.assertIn('"${RELEASE_NOTES_URL}" != "${EXPECTED_RELEASE_NOTES_URL}"', release)
        self.assertIn('"${RELEASE_NOTES_LENGTH}" != "$(stat -f %z', release)
        self.assertIn('cp "${APPCAST_RELEASE_NOTES}" "${PAGES_RELEASE_NOTES}"', release)
        self.assertIn(
            'git -C "${PAGES_WORKTREE}" add appcast-beta.xml "${PAGES_RELEASE_NOTES:t}"',
            release,
        )
        self.assertIn("--artifact-bytes", release)
        self.assertIn("--artifact-sha256", release)
        self.assertLess(release.index("--artifact-sha256"), release.index("gh release create"))
        self.assertIn("SEMACAD_BETA_RELEASE_PREPARED", release)
        self.assertIn("clean_test_bytecode.sh", release)
        self.assertLess(
            release.index("test_gui_commit_flow.sh"),
            release.index('"${REPO_DIR}/scripts/sign_release.sh"'),
        )

    def test_test_bytecode_cleanup_is_fail_closed(self) -> None:
        cleaner = (ROOT / "scripts/clean_test_bytecode.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("file missing|file modified", cleaner)
        self.assertIn("added a non-bytecode application resource", cleaner)
        self.assertIn("codesign --verify --deep --strict", cleaner)


if __name__ == "__main__":
    unittest.main()
