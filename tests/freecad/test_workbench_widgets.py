from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import os
from pathlib import Path
import traceback


REPO_ROOT = Path(__file__).resolve().parents[2]
FREECAD_RESOURCE = Path(os.environ["FREECAD_RESOURCE"])
sys.path.insert(0, str(FREECAD_RESOURCE / "lib"))
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "src/workbench/Mod/SemaCAD"))

from PySide6 import QtWidgets

import FreeCAD as App

from semacad_ui.ui import AgentDock, HomePage, ProviderSettingsDialog


class FakeController:
    def new_document(self): pass
    def open_document(self): pass
    def show_provider_settings(self): pass
    def open_update_page(self): pass
    def activate_advanced_cad(self): pass
    def show_recovery_status(self): pass
    def open_recent(self, path): pass
    def request_plan(self, text, dock): pass
    def confirm_preview(self, dock): pass
    def runtime_request(self, method, params, on_success, on_failure): pass


def main() -> None:
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    controller = FakeController()
    dock = AgentDock(controller)
    home = HomePage(controller)
    settings = ProviderSettingsDialog(controller)
    assert dock.tabs.count() == 4
    assert dock.confirm_button.isEnabled() is False
    assert dock.send_button.text() == "生成计划"
    assert home.objectName() == "SemaCADHome"
    assert settings.key.echoMode() == QtWidgets.QLineEdit.Password
    dock.close()
    home.close()
    settings.close()
    application.processEvents()
    print("SEMACAD_WORKBENCH_WIDGETS_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    print("SEMACAD_WORKBENCH_WIDGETS_FAILED")
