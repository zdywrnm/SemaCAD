from __future__ import annotations

import platform
import sys

from semacad_core.errors import ErrorCode, SemaError


EXPECTED_FREECAD = "1.1.3"
EXPECTED_OCCT = "7.8.1"
EXPECTED_ARCH = "arm64"
SEMA_CORE_VERSION = "0.1.0"
TOOL_SCHEMA_VERSION = "semacad.protocol.v1"


def runtime_version_matrix() -> dict[str, str]:
    import FreeCAD as App
    import Part
    from PySide6 import QtCore

    return {
        "architecture": platform.machine(),
        "freecad": ".".join(App.Version()[:3]),
        "occt": Part.OCC_VERSION,
        "python": ".".join(str(item) for item in sys.version_info[:3]),
        "qt": QtCore.qVersion(),
        "semaCore": SEMA_CORE_VERSION,
        "toolSchema": TOOL_SCHEMA_VERSION,
    }


def verify_runtime(*, strict_occt: bool = True) -> dict[str, str]:
    matrix = runtime_version_matrix()
    mismatches: dict[str, dict[str, str]] = {}
    expected = {"architecture": EXPECTED_ARCH, "freecad": EXPECTED_FREECAD}
    if strict_occt:
        expected["occt"] = EXPECTED_OCCT
    for key, expected_value in expected.items():
        if matrix[key] != expected_value:
            mismatches[key] = {"expected": expected_value, "actual": matrix[key]}
    if mismatches:
        raise SemaError(
            ErrorCode.VERSION_MISMATCH,
            "FreeCAD runtime does not match semaCAD lock",
            mismatches,
        )
    return matrix
