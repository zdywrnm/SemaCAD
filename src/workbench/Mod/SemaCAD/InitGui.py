from __future__ import annotations

import sys
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui


# Init.py normally establishes this before GUI discovery.  Keep the GUI entry
# point safe when FreeCAD loads it independently during tests or recovery.
sys.dont_write_bytecode = True

# FreeCAD reconstructs sys.path between App and GUI module discovery, so the
# vendored control plane must be installed independently in both phases.
VENDOR_DIR = Path(App.getHomePath()) / "Mod" / "SemaCAD" / "vendor"
if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))


FREECAD_SIMPLIFIED_CHINESE = "Chinese (Simplified)"
LEGACY_SEMACAD_LANGUAGE_DEFAULTS = {"", "Simplified Chinese"}

class SemaCADWorkbench(Workbench):
    MenuText = "semaCAD"
    ToolTip = "中文智能参数化建模工作区"

    @staticmethod
    def ensure_freecad_simplified_chinese_default() -> None:
        """Migrate only semaCAD's missing or invalid legacy language default.

        FreeCAD executes InitGui with separate globals and locals. Keeping this
        helper on the persisted Workbench class avoids a later global lookup
        for a name that only existed in the transient exec locals.
        """

        preferences = App.ParamGet("User parameter:BaseApp/Preferences/General")
        current = preferences.GetString("Language", "")
        if current not in {"", "Simplified Chinese"}:
            return
        preferences.SetString("Language", "Chinese (Simplified)")
        Gui.updateLocale()

    def Initialize(self):
        from semacad_ui.commands import register_commands

        self.ensure_freecad_simplified_chinese_default()
        register_commands()
        self.appendToolbar(
            "semaCAD",
            [
                "SemaCAD_Home",
                "SemaCAD_New",
                "SemaCAD_Open",
                "SemaCAD_AgentDock",
                "SemaCAD_AdvancedCAD",
            ],
        )
        self.appendMenu(
            "semaCAD",
            [
                "SemaCAD_Home",
                "SemaCAD_AgentDock",
                "SemaCAD_ProviderSettings",
                "Separator",
                "SemaCAD_AdvancedCAD",
                "SemaCAD_About",
            ],
        )

    def Activated(self):
        from semacad_ui.controller import controller

        controller.activate()

    def Deactivated(self):
        from semacad_ui.controller import controller

        controller.deactivate()

    def GetClassName(self):
        return "Gui::PythonWorkbench"


SemaCADWorkbench.Icon = str(VENDOR_DIR.parent / "Resources" / "icons" / "semacad.png")
Gui.addWorkbench(SemaCADWorkbench())
