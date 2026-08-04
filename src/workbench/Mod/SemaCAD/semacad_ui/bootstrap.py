from __future__ import annotations

import FreeCAD as App
from PySide6 import QtCore, QtWidgets


_scheduled = False
_activated = False
_commands_registered = False


def _migrate_legacy_defaults() -> None:
    preferences = App.ParamGet("User parameter:BaseApp/Preferences/General")
    for key in ("LastModule", "AutoloadModule"):
        if preferences.GetString(key, "") == "SemaCADWorkbench":
            preferences.SetString(key, "PartDesignWorkbench")
    language = preferences.GetString("Language", "")
    if language in {"", "Simplified Chinese"}:
        preferences.SetString("Language", "Chinese (Simplified)")


def _activate() -> None:
    global _activated, _commands_registered
    if not _commands_registered:
        from .commands import register_commands

        register_commands()
        _commands_registered = True
    if _activated:
        return
    # FreeCADCmd imports InitGui during registration tests but has no GUI
    # application to own widgets.  Command discovery remains available while
    # the application-level dock waits for the real GUI event loop.
    if QtWidgets.QApplication.instance() is None:
        return
    _activated = True
    from .controller import controller

    controller.activate()
    _ensure_native_start_page()


def _ensure_native_start_page() -> None:
    """Open FreeCAD's native Start page when the app starts without a document."""
    if App.listDocuments():
        return
    try:
        import FreeCADGui as Gui
        import StartGui  # noqa: F401 - registers the native Start_Start command

        mdi = Gui.getMainWindow().findChild(QtWidgets.QMdiArea)
        if mdi is None or mdi.subWindowList():
            return
        Gui.runCommand("Start_Start")
    except Exception as error:
        App.Console.PrintWarning(
            f"semaCAD could not open the native FreeCAD Start page: {error}\n"
        )


def schedule_bootstrap() -> None:
    global _scheduled
    _migrate_legacy_defaults()
    if _scheduled:
        return
    _scheduled = True
    QtCore.QTimer.singleShot(0, _activate)
