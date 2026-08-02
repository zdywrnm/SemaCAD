from __future__ import annotations

import runpy
import sys
import traceback
from pathlib import Path

import FreeCADGui as Gui


def main() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    module_dir = repo_root / "dist/semaCAD.app/Contents/Resources/Mod/SemaCAD"
    sys.path.insert(0, str(module_dir / "vendor"))
    sys.path.insert(0, str(module_dir))
    registered = []
    commands = {}

    class FakeWorkbench:
        def __init__(self):
            self.toolbars = []
            self.menus = []

        def appendToolbar(self, name, items):
            self.toolbars.append((name, list(items)))

        def appendMenu(self, name, items):
            self.menus.append((name, list(items)))

    original_add_workbench = getattr(Gui, "addWorkbench", None)
    original_add_command = getattr(Gui, "addCommand", None)
    Gui.addWorkbench = registered.append
    Gui.addCommand = lambda name, command: commands.setdefault(name, command)
    try:
        runpy.run_path(str(module_dir / "InitGui.py"), init_globals={"Workbench": FakeWorkbench})
        assert len(registered) == 1
        workbench = registered[0]
        assert workbench.MenuText == "semaCAD"
        workbench.Initialize()
        assert "SemaCAD_Home" in commands
        assert "SemaCAD_AdvancedCAD" in commands
        assert "SemaCAD_AgentDock" in commands
        assert workbench.toolbars
        assert workbench.menus
        print("SEMACAD_WORKBENCH_REGISTRATION_OK")
    finally:
        if original_add_workbench is not None:
            Gui.addWorkbench = original_add_workbench
        if original_add_command is not None:
            Gui.addCommand = original_add_command


try:
    main()
except Exception:
    traceback.print_exc()
    print("SEMACAD_WORKBENCH_REGISTRATION_FAILED")
