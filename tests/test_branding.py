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
        self.assertEqual(
            fields["SplashScreen"],
            "share/semaCAD/branding/semacad-splash.png",
        )
        self.assertNotIn("freecadsplash", fields.values())

    def test_workbench_disables_bytecode_writes_inside_signed_bundle(self) -> None:
        module = ROOT / "src/workbench/Mod/SemaCAD"
        for entrypoint in (module / "Init.py", module / "InitGui.py"):
            source = entrypoint.read_text(encoding="utf-8")
            self.assertIn("sys.dont_write_bytecode = True", source)
        runtime_client = (
            module / "semacad_ui" / "runtime_client.py"
        ).read_text(encoding="utf-8")
        self.assertIn('"sys.dont_write_bytecode=True;"', runtime_client)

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


if __name__ == "__main__":
    unittest.main()
