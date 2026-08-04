from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import os
from pathlib import Path
import traceback


REPO_ROOT = Path(__file__).resolve().parents[2]
FREECAD_RESOURCE = Path(os.environ["FREECAD_RESOURCE"])
sys.path.insert(0, str(FREECAD_RESOURCE / "lib"))

from PySide6 import QtTest, QtWidgets

import FreeCAD as App

# FreeCAD adds its bundled Mod paths during import; put the checkout under test
# back at the front so this probe never silently exercises an older installed UI.
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "src/workbench/Mod/SemaCAD"))

from semacad_ui.ui import AgentDock, HomePage, ProviderSettingsDialog


class FakeController:
    class Updates:
        available = False

    updates = Updates()
    submissions = []
    def new_document(self): pass
    def open_document(self): pass
    def show_provider_settings(self): pass
    def open_update_page(self): pass
    def check_for_updates(self): pass
    def activate_advanced_cad(self): pass
    def show_recovery_status(self): pass
    def open_recent(self, path): pass
    def submit(self, text, mode, reasoning, dock):
        self.submissions.append((text, mode, reasoning))
    def execute_plan(self, task_id, candidate_revision, generation, dock): pass
    def approve_preview(self, task_id, generation, preview_hash, dock): pass
    def revise_plan(self, task_id, feedback, dock): pass
    def cancel_run(self, task_id, dock): pass
    def confirm_preview(self, dock): pass
    def runtime_request(self, method, params, on_success, on_failure): pass


def main() -> None:
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    controller = FakeController()
    dock = AgentDock(controller)
    home = HomePage(controller)
    settings = ProviderSettingsDialog(controller)
    dock.show()
    application.processEvents()
    assert dock.windowTitle() == "Sema Agent"
    assert dock.findChild(QtWidgets.QTabWidget) is None
    assert dock.minimumWidth() == 360
    assert dock.confirm_button.isEnabled() is False
    assert dock.send_button.text() == "↑"
    assert dock.send_button.accessibleName() == "发送"
    assert dock.send_button.width() == 30
    assert dock.prompt.placeholderText() == "随心输入"
    assert dock.prompt.height() == 52
    assert 96 <= dock.composer.height() <= 110
    assert dock.plan_mode_button.text() == "计划模式"
    assert dock.plan_mode_button.isCheckable()
    assert not dock.plan_mode_button.isChecked()
    assert "开启计划模式" in dock.plan_mode_button.toolTip()
    assert dock.settings_button.text() == "⚙︎"
    assert dock.settings_button.accessibleName() == "设置"
    assert dock.settings_button.toolTip() == "打开 Agent 设置"
    assert dock.reasoning.currentData() == "high"
    assert dock.reasoning.currentText() == "高"
    assert dock.reasoning.text() == "思考强度  高  ⌄"
    assert "当前：高" in dock.reasoning.toolTip()
    popover = dock.reasoning.effortPopover()
    assert popover.slider.minimum() == 0
    assert popover.slider.maximum() == 2
    assert popover.slider.value() == 1
    popover.slider.setValue(2)
    assert dock.reasoning.currentData() == "max"
    assert dock.reasoning.currentText() == "最大"
    assert dock.reasoning.text() == "思考强度  最大  ⌄"
    assert popover.title.text() == "最大  ›"
    assert "当前：最大" in dock.reasoning.toolTip()
    assert dock.send_button.toolTip() == "发送消息"
    for effort in ("low", "high", "max"):
        dock.reasoning.setCurrentData(effort)
        for width in (360, 430):
            dock.resize(width, 720)
            application.processEvents()
            composer_rect = dock.composer.rect()
            assert dock.reasoning.width() >= (220 if width == 430 else 156)
            assert dock.reasoning.sizeHint().width() <= dock.reasoning.width()
            for control in (
                dock.plan_mode_button,
                dock.reasoning,
                dock.settings_button,
                dock.send_button,
            ):
                control_rect = control.rect().translated(
                    control.mapTo(dock.composer, control.rect().topLeft())
                )
                assert composer_rect.contains(control_rect), (
                    effort,
                    width,
                    control.objectName(),
                    composer_rect,
                    control_rect,
                )
    dock.reasoning.setCurrentData("high")
    dock.reasoning.show_effort_popover()
    application.processEvents()
    QtTest.QTest.qWait(170)
    popover_geometry = popover.frameGeometry()
    screen_geometry = dock.reasoning.screen().availableGeometry()
    assert screen_geometry.contains(popover_geometry), (
        screen_geometry,
        popover_geometry,
    )
    assert popover.title.text() == "高级  ›"
    assert popover.card.width() >= 220
    assert 84 <= popover.card.height() <= 92
    assert popover.height() == 110
    reasoning_top = dock.reasoning.mapToGlobal(dock.reasoning.rect().topLeft()).y()
    visible_card_bottom = popover.card.mapToGlobal(popover.card.rect().bottomLeft()).y()
    visible_gap = reasoning_top - visible_card_bottom
    assert 7 <= visible_gap <= 11, (
        visible_gap,
        reasoning_top,
        visible_card_bottom,
        popover.geometry(),
        popover.card.geometry(),
    )
    popover.hide()
    dock.prompt.setPlainText("普通输入")
    dock._submit()
    assert controller.submissions[-1][1] == "normal"
    dock.plan_mode_button.setChecked(True)
    dock.prompt.setPlainText("规划输入")
    dock._submit()
    assert controller.submissions[-1][1] == "plan"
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
    raise SystemExit(1)
