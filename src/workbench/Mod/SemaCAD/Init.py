from __future__ import annotations

import sys
from pathlib import Path

import FreeCAD as App


# FreeCAD executes Init.py with exec() and does not define __file__.  Resolve
# from the signed runtime resource root instead of relying on script globals.
MODULE_DIR = Path(App.getHomePath()) / "Mod" / "SemaCAD"
VENDOR_DIR = MODULE_DIR / "vendor"
if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))
