from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import os
import traceback

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtWidgets


def main() -> None:
    application = QtWidgets.QApplication.instance()
    assert application is not None
    available = Gui.listWorkbenches()
    assert "SemaCADWorkbench" in available
    assert Gui.activeWorkbench().name() == "SemaCADWorkbench"
    official = sorted(name for name in available if name != "SemaCADWorkbench")
    assert len(official) >= 15, official
    target = os.environ.get("SEMACAD_WORKBENCH_TARGET")
    if target is None:
        print("SEMACAD_WORKBENCH_LIST=" + json.dumps(official), flush=True)
        QtCore.QTimer.singleShot(0, application.quit)
        return
    assert target in official, target
    Gui.activateWorkbench(target)
    assert Gui.activeWorkbench().name() == target
    os.write(1, f"WORKBENCH_OK={target}\n".encode("utf-8"))
    # This process validates one isolated activation only. FreeCAD 1.1.3 can
    # throw an upstream recursive_mutex exception when a scripted process
    # tears down immediately after initializing some workbenches on macOS 26.
    # Clean application shutdown is covered by the GUI commit-flow test.
    os._exit(0)


def run_after_gui_startup() -> None:
    try:
        main()
    except Exception:
        traceback.print_exc()
        print("SEMACAD_ALL_WORKBENCHES_FAILED", flush=True)
        application = QtWidgets.QApplication.instance()
        if application is not None:
            QtCore.QTimer.singleShot(0, application.quit)


def leave_delayed_startup_dialog() -> None:
    application = QtWidgets.QApplication.instance()
    if application is not None:
        for widget in application.topLevelWidgets():
            if isinstance(widget, QtWidgets.QDialog) and widget.isVisible():
                widget.reject()
    # Run only after FreeCAD's delayedStartup() has returned to the main event
    # loop; quitting from inside the Safe Mode modal loop can trip an upstream
    # recursive_mutex teardown failure on macOS.
    QtCore.QTimer.singleShot(250, run_after_gui_startup)


QtCore.QTimer.singleShot(500, leave_delayed_startup_dialog)
