from __future__ import annotations

import ctypes
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtWidgets


class UpdateService:
    """Main-thread-only Python facade for the narrow ObjC++ Sparkle bridge."""

    _TerminationCallback = ctypes.CFUNCTYPE(None, ctypes.c_void_p)

    def __init__(self, module_dir: Path) -> None:
        self.module_dir = module_dir
        self._bridge = None
        self._termination_callback = self._TerminationCallback(
            self._request_safe_termination
        )
        self.error: str | None = None

    @property
    def available(self) -> bool:
        return self._bridge is not None and self.error is None

    def initialize(self) -> bool:
        self._require_main_thread()
        if self._bridge is not None:
            return True
        library = self._bridge_path()
        if not library.is_file():
            self.error = "当前构建未包含 Sparkle 更新桥。"
            return False
        try:
            bridge = ctypes.CDLL(str(library))
            bridge.semacad_updater_initialize.argtypes = [
                self._TerminationCallback,
                ctypes.c_void_p,
            ]
            bridge.semacad_updater_initialize.restype = ctypes.c_int
            bridge.semacad_updater_check_for_updates.argtypes = []
            bridge.semacad_updater_check_for_updates.restype = ctypes.c_int
            bridge.semacad_updater_can_check_for_updates.argtypes = []
            bridge.semacad_updater_can_check_for_updates.restype = ctypes.c_bool
            bridge.semacad_updater_automatically_checks_for_updates.argtypes = []
            bridge.semacad_updater_automatically_checks_for_updates.restype = ctypes.c_bool
            bridge.semacad_updater_set_automatically_checks_for_updates.argtypes = [
                ctypes.c_bool
            ]
            bridge.semacad_updater_set_automatically_checks_for_updates.restype = ctypes.c_int
            bridge.semacad_updater_set_has_unsaved_documents.argtypes = [ctypes.c_bool]
            bridge.semacad_updater_set_has_unsaved_documents.restype = ctypes.c_int
            bridge.semacad_updater_resume_postponed_install.argtypes = []
            bridge.semacad_updater_resume_postponed_install.restype = ctypes.c_int
            bridge.semacad_updater_last_error.argtypes = []
            bridge.semacad_updater_last_error.restype = ctypes.c_char_p
            self._bridge = bridge
            self._check_result(
                bridge.semacad_updater_initialize(self._termination_callback, None)
            )
            self.sync_dirty_state()
            return True
        except Exception as error:
            self._bridge = None
            self.error = str(error)
            return False

    def check_for_updates(self) -> None:
        self._require_available()
        self.sync_dirty_state()
        self._check_result(self._bridge.semacad_updater_check_for_updates())

    def can_check_for_updates(self) -> bool:
        return bool(
            self.available and self._bridge.semacad_updater_can_check_for_updates()
        )

    def automatically_checks_for_updates(self) -> bool:
        self._require_available()
        return bool(
            self._bridge.semacad_updater_automatically_checks_for_updates()
        )

    def set_automatically_checks_for_updates(self, enabled: bool) -> None:
        self._require_available()
        self._check_result(
            self._bridge.semacad_updater_set_automatically_checks_for_updates(enabled)
        )

    def sync_dirty_state(self) -> bool:
        if not self.available:
            return False
        dirty = self.has_unsaved_documents()
        self._check_result(
            self._bridge.semacad_updater_set_has_unsaved_documents(dirty)
        )
        return dirty

    @staticmethod
    def has_unsaved_documents() -> bool:
        for document in App.listDocuments().values():
            filename = str(getattr(document, "FileName", ""))
            if not filename:
                return True
            try:
                gui_document = Gui.getDocument(document.Name)
            except Exception:
                # If GUI dirty state cannot be proven clean, postpone safely.
                return True
            if gui_document is None or bool(getattr(gui_document, "Modified", True)):
                return True
        return False

    def resume_postponed_install(self) -> None:
        if not self.available:
            return
        self._check_result(self._bridge.semacad_updater_resume_postponed_install())

    def _request_safe_termination(self, _context) -> None:
        # Sparkle invokes this delegate on the main thread. Let FreeCAD's own
        # close event present Save / Don't Save / Cancel for every open document.
        QtCore.QTimer.singleShot(0, Gui.getMainWindow().close)

    def _bridge_path(self) -> Path:
        executable = Path(QtCore.QCoreApplication.applicationFilePath()).resolve()
        # FreeCAD's Qt executable lives in Contents/Resources/bin rather than
        # the conventional Contents/MacOS directory. Resolve the enclosing App
        # bundle instead of assuming a fixed number of parent components.
        for ancestor in executable.parents:
            if ancestor.name == "Contents" and ancestor.parent.suffix.lower() == ".app":
                return ancestor / "Frameworks" / "libSemaCADUpdater.dylib"
        return executable.parent / "libSemaCADUpdater.dylib"

    def _check_result(self, result: int) -> None:
        if result >= 0:
            return
        detail = self._bridge.semacad_updater_last_error()
        message = detail.decode("utf-8", errors="replace") if detail else "Sparkle bridge failed"
        raise RuntimeError(message)

    def _require_available(self) -> None:
        self._require_main_thread()
        if not self.available:
            raise RuntimeError(self.error or "Sparkle bridge is unavailable")

    @staticmethod
    def _require_main_thread() -> None:
        application = QtWidgets.QApplication.instance()
        if application is not None and QtCore.QThread.currentThread() is not application.thread():
            raise RuntimeError("UpdateService must be called on the GUI main thread")
