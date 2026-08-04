from __future__ import annotations

import sys
from pathlib import Path

import FreeCAD as App


# Init.py normally establishes this before GUI discovery. Keep the GUI entry
# point safe when FreeCAD loads it independently during tests or recovery.
sys.dont_write_bytecode = True

# FreeCAD reconstructs sys.path between App and GUI module discovery, so the
# vendored control plane must be installed independently in both phases.
VENDOR_DIR = Path(App.getHomePath()) / "Mod" / "SemaCAD" / "vendor"
if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))


# semaCAD is an application-level extension, not a reduced custom workbench.
# The bootstrap keeps the full native Part Design UI and attaches Sema Agent
# independently of workbench activation.
from semacad_ui.bootstrap import schedule_bootstrap

schedule_bootstrap()
