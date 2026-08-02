from __future__ import annotations

import FreeCADGui as Gui

from semacad_ui.commands import register_commands
from semacad_ui.controller import controller


class SemaCADWorkbench(Workbench):
    MenuText = "semaCAD"
    ToolTip = "中文智能参数化建模工作区"
    Icon = controller.resource_path("icons/semacad.svg")

    def Initialize(self):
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
        controller.activate()

    def Deactivated(self):
        controller.deactivate()

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(SemaCADWorkbench())
