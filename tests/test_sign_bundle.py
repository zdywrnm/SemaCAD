from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from scripts.sign_macos_bundle import MACHO_MAGICS, is_macho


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
