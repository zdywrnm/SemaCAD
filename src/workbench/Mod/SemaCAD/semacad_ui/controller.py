from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile
import time
import uuid

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from semacad_core.context import DisclosurePolicy, build_provider_context
from semacad_core.approval import ApprovalService
from semacad_core.agent_service import AgentApplicationService
from semacad_core.agent_state import (
    AgentMode,
    AgentPhase,
    AgentRunState,
    ReasoningEffort,
    sanitize_agent_message,
)
from semacad_core.canonical import canonical_hash
from semacad_core.commit import SafeCommitCoordinator
from semacad_core.conversation import (
    AppHelpContext,
    AssistantReply,
    Clarification,
    ConversationApplicationService,
    ConversationPhase,
    InteractionMode,
    ModelingIntent,
    conversation_result_from_dict,
)
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import MANDATORY_INVARIANTS, compile_manifest
from semacad_core.plan_revision import (
    build_harness_plan_revision_prompt,
    build_user_plan_revision_prompt,
)
from semacad_core.protocol import CandidatePlan, SUPPORTED_OPERATION_KINDS
from semacad_core.store import (
    CompanionStore,
    create_store_backup,
    preflight_store,
    restore_store_backup,
)
from semacad_freecad.adapter import FreeCADDocumentAdapter
from semacad_freecad.snapshot import build_snapshot
from semacad_freecad.worker_runner import ShadowWorkerRunner

from .runtime_client import AgentRuntimeClient
from .update_service import UpdateService
from .ui import AgentDock, HomePage, ProviderSettingsDialog


class RuntimeRequest(QtCore.QThread):
    succeeded = QtCore.Signal(dict)
    failed = QtCore.Signal(str)

    def __init__(
        self,
        client: AgentRuntimeClient,
        method: str,
        params: dict[str, object],
        timeout_seconds: float,
    ) -> None:
        super().__init__()
        self.client = client
        self.method = method
        self.params = params
        self.timeout_seconds = timeout_seconds

    def run(self) -> None:
        try:
            self.succeeded.emit(
                self.client.request(
                    self.method,
                    self.params,
                    timeout_seconds=self.timeout_seconds,
                )
            )
        except Exception as error:
            self.failed.emit(str(error))


class BackgroundTask(QtCore.QThread):
    succeeded = QtCore.Signal(object)
    failed = QtCore.Signal(object)

    def __init__(self, callback) -> None:
        super().__init__()
        self.callback = callback

    def run(self) -> None:
        try:
            self.succeeded.emit(self.callback())
        except Exception as error:
            self.failed.emit(error)


@dataclass
class PendingPreview:
    task_id: str
    generation: int
    preview_hash: str
    document: object
    manifest: object
    preview: object
    coordinator: SafeCommitCoordinator
    adapter: FreeCADDocumentAdapter


@dataclass
class PlanSession:
    document: object
    snapshot: object
    provider_context: object
    original_prompt: str
    revision_count: int = 0
    provider_revision: int = 0


@dataclass
class ConversationSubmission:
    document: object | None
    document_instance_id: str | None
    base_revision: int | None


class DocumentObserver:
    def __init__(self, controller: "SemaCADController") -> None:
        self.controller = controller

    def _notify_object_document(self, observed_object) -> None:
        document = getattr(observed_object, "Document", None)
        if document is not None:
            self.controller.notify_document_changed(document)

    def slotChangedObject(self, observed_object, *_properties) -> None:
        self._notify_object_document(observed_object)

    def slotCreatedObject(self, observed_object) -> None:
        self._notify_object_document(observed_object)

    def slotDeletedObject(self, observed_object) -> None:
        self._notify_object_document(observed_object)

    def slotChangedDocument(self, document, *_properties) -> None:
        self.controller.notify_document_changed(document)

    def slotActivateDocument(self, _document) -> None:
        self.controller.document_activated(_document)

    def slotFinishSaveDocument(self, document, _filepath=None) -> None:
        self.controller.document_saved(document)

    def slotDeletedDocument(self, document) -> None:
        self.controller.document_closed(document)


class SemaCADController(QtCore.QObject):
    MAX_HARNESS_REVISIONS = 3
    REPLAN_STABLE_MS = 1500

    def __init__(self) -> None:
        super().__init__()
        self.module_dir = Path(__file__).resolve().parents[1]
        self._dock: AgentDock | None = None
        self._home_windows: list[QtWidgets.QWidget] = []
        self._translator: QtCore.QTranslator | None = None
        self.runtime = AgentRuntimeClient(self.module_dir)
        self.updates = UpdateService(self.module_dir)
        self.agent = AgentApplicationService()
        self.conversation = ConversationApplicationService()
        self._conversation_id = str(uuid.uuid4())
        self._visible_history: list[dict[str, str]] = []
        self._turn_submissions: dict[str, ConversationSubmission] = {}
        self._requests: set[QtCore.QThread] = set()
        self._document_state: dict[int, tuple[str, int]] = {}
        self._provisional_documents: set[int] = set()
        self._plan_sources: dict[str, PlanSession] = {}
        self._pending_preview: PendingPreview | None = None
        self._pending_previews: dict[str, PendingPreview] = {}
        self._store: CompanionStore | None = None
        self._store_hydrated = False
        self._hydrated_documents: set[str] = set()
        self._latest_task_by_document: dict[str, str] = {}
        self._agent_disabled_reason: str | None = None
        self._storage_warned = False
        self._storage_checked = False
        self._approval = ApprovalService(ttl_seconds=60)
        self._preview_overlay: tuple[object, object] | None = None
        self._preview_overlays: dict[int, tuple[object, object]] = {}
        self._shadow_readiness_started = False
        self._shadow_ready = False
        self._shadow_readiness_error: str | None = None
        self._document_observer = DocumentObserver(self)
        self._observer_registered = False
        self._mutation_depth = 0
        self._replan_timers: dict[str, QtCore.QTimer] = {}
        application = QtWidgets.QApplication.instance()
        if application is not None:
            application.aboutToQuit.connect(self.shutdown)

    def resource_path(self, relative: str) -> str:
        return str(self.module_dir / "Resources" / relative)

    def activate(self) -> None:
        self._load_translation()
        self._apply_theme()
        self.show_agent_dock()
        self._install_global_menu()
        self._register_document_observer()
        if self.updates.initialize():
            self._show_first_update_notice()
        try:
            self._companion_store()
        except Exception as error:
            self._agent_disabled_reason = str(error)
            if self._dock is not None:
                self._dock.disable_agent(
                    "本地 Agent 数据预检未通过，Agent 已停用；手工 CAD 仍可使用。" + str(error)
                )
        self._start_shadow_readiness_probe()

    def _install_global_menu(self) -> None:
        main_window = Gui.getMainWindow()
        menu = main_window.findChild(QtWidgets.QMenu, "SemaCADGlobalMenu")
        if menu is not None:
            return
        menu = main_window.menuBar().addMenu("semaCAD")
        menu.setObjectName("SemaCADGlobalMenu")
        menu.menuAction().setObjectName("SemaCADGlobalMenuAction")
        # FreeCAD's MenuManager retranslation uses QAction.data() as the
        # native menu translation key. Without it, the next workbench refresh
        # translates an empty key and clears this top-level title.
        menu.menuAction().setData("semaCAD")
        # Qt's macOS text heuristic may otherwise absorb a product-named menu
        # into the native application menu and hide its app-specific actions.
        menu.menuAction().setMenuRole(QtGui.QAction.MenuRole.NoRole)
        toggle = menu.addAction("显示 / 隐藏 OpenVac")
        toggle.setMenuRole(QtGui.QAction.MenuRole.NoRole)
        toggle.setCheckable(True)
        toggle.setChecked(True)
        toggle.toggled.connect(self.set_agent_dock_visible)
        settings = menu.addAction("设置…", self.show_provider_settings)
        settings.setMenuRole(QtGui.QAction.MenuRole.PreferencesRole)
        check_updates = menu.addAction("检查更新…", self.check_for_updates)
        check_updates.setMenuRole(QtGui.QAction.MenuRole.NoRole)
        menu.addSeparator()
        recovery = menu.addAction("Store / 提交恢复…", self.show_recovery_menu)
        recovery.setMenuRole(QtGui.QAction.MenuRole.NoRole)
        menu.addSeparator()
        about = menu.addAction("关于 semaCAD", self.about)
        about.setMenuRole(QtGui.QAction.MenuRole.AboutRole)

    def set_agent_dock_visible(self, visible: bool) -> None:
        if visible:
            self.show_agent_dock()
        elif self._dock is not None:
            self._dock.hide()

    def _show_first_update_notice(self) -> None:
        # GUI acceptance runs in an isolated FreeCAD profile and must not block
        # on a modal first-launch dialog. Production launches never set this.
        if os.environ.get("SEMACAD_GUI_TEST_ROOT"):
            return
        preferences = App.ParamGet("User parameter:BaseApp/Preferences/SemaCAD")
        if preferences.GetBool("UpdateScheduleNoticeV020", False):
            return
        preferences.SetBool("UpdateScheduleNoticeV020", True)
        QtWidgets.QMessageBox.information(
            Gui.getMainWindow(),
            "semaCAD 更新检查",
            "semaCAD 默认每日检查 Beta 更新；不会静默下载、安装或重启。"
            "你可以随时在设置中关闭定期检查。",
        )

    def deactivate(self) -> None:
        # Keep the dock available while an Advanced CAD workbench is active;
        # it observes the same document and never creates a second CAD process.
        pass

    def _load_translation(self) -> None:
        if self._translator is not None:
            return
        application = QtWidgets.QApplication.instance()
        if application is None:
            return
        qm_path = self.module_dir / "Resources" / "translations" / "semaCAD_zh-CN.qm"
        if not qm_path.is_file():
            return
        translator = QtCore.QTranslator(self)
        if translator.load(str(qm_path)):
            application.installTranslator(translator)
            self._translator = translator

    def _apply_theme(self) -> None:
        qss_path = self.module_dir / "Resources" / "styles" / "semacad-light.qss"
        if not qss_path.is_file():
            return
        marker = "/* semaCAD-theme */"
        app = QtWidgets.QApplication.instance()
        if app is None:
            return
        current = app.styleSheet()
        if marker not in current:
            app.setStyleSheet(current + "\n" + qss_path.read_text(encoding="utf-8"))

    def show_agent_dock(self) -> None:
        main_window = Gui.getMainWindow()
        if self._dock is None:
            self._dock = AgentDock(self, main_window)
            self._dock.setObjectName("SemaCADAgentDock")
            main_window.addDockWidget(QtCore.Qt.RightDockWidgetArea, self._dock)
            main_window.resizeDocks([self._dock], [430], QtCore.Qt.Horizontal)
        self._dock.show()
        self._dock.raise_()
        self._dock.refresh_document_state()

    def _register_document_observer(self) -> None:
        if self._observer_registered:
            return
        App.addDocumentObserver(self._document_observer)
        self._observer_registered = True

    @contextmanager
    def mutation_scope(self):
        self._mutation_depth += 1
        try:
            yield
        finally:
            self._mutation_depth -= 1

    def show_home(self) -> None:
        main_window = Gui.getMainWindow()
        page = HomePage(self)
        mdi = main_window.findChild(QtWidgets.QMdiArea)
        if mdi is not None:
            subwindow = mdi.addSubWindow(page)
            subwindow.setWindowTitle("semaCAD 首页")
            subwindow.setAttribute(QtCore.Qt.WA_DeleteOnClose)
            subwindow.resize(900, 640)
            subwindow.show()
            self._home_windows.append(subwindow)
            return
        dialog = QtWidgets.QDialog(main_window)
        dialog.setWindowTitle("semaCAD 首页")
        dialog.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.addWidget(page)
        dialog.resize(900, 640)
        dialog.show()
        self._home_windows.append(dialog)

    def new_document(self) -> None:
        Gui.runCommand("Std_New")
        self.show_agent_dock()

    def open_document(self) -> None:
        Gui.runCommand("Std_Open")
        self.show_agent_dock()

    def open_recent(self, path: str) -> None:
        if path and Path(path).is_file():
            App.openDocument(path)
            self.show_agent_dock()

    def activate_advanced_cad(self) -> None:
        Gui.activateWorkbench("PartDesignWorkbench")
        self.show_agent_dock()

    def show_recovery_status(self) -> None:
        store = self._companion_store()
        incomplete = store.list_incomplete_operations()
        if not incomplete:
            QtWidgets.QMessageBox.information(
                Gui.getMainWindow(), "崩溃恢复", "没有检测到未完成的正式写入。"
            )
            return
        labels = [
            f"{index + 1}. 操作 {record.operation_id[:12]} · 文档 {record.document_instance_id[:12]}"
            for index, record in enumerate(incomplete)
        ]
        selected, accepted = QtWidgets.QInputDialog.getItem(
            Gui.getMainWindow(),
            "检测到未完成写入",
            "选择一个操作，semaCAD 将从只读提交前 checkpoint 创建并打开恢复副本。\n"
            "原 FCStd 和 checkpoint 都不会被覆盖。",
            labels,
            0,
            False,
        )
        if not accepted:
            return
        record = incomplete[labels.index(selected)]
        try:
            recovery_copy = store.create_recovery_copy(record)
            recovered_document = App.openDocument(str(recovery_copy))
            if recovered_document is None:
                raise RuntimeError("FreeCAD 未能打开恢复副本")
            store.mark_incomplete_recovered(record.idempotency_key, recovery_copy)
            self.show_agent_dock()
        except Exception as error:
            QtWidgets.QMessageBox.critical(
                Gui.getMainWindow(), "恢复失败", str(error)
            )
            return
        QtWidgets.QMessageBox.information(
            Gui.getMainWindow(),
            "已打开恢复副本",
            "已在新文档中打开提交前状态。原 FCStd 未被修改；"
            "请使用“另存为”选择正式保存位置。",
        )

    def show_recovery_menu(self) -> None:
        choices = ("提交 checkpoint 恢复", "创建 Store 备份", "恢复 Store 备份")
        selected, accepted = QtWidgets.QInputDialog.getItem(
            Gui.getMainWindow(),
            "semaCAD 恢复",
            "选择安全恢复操作：",
            choices,
            0,
            False,
        )
        if not accepted:
            return
        if selected == choices[0]:
            self.show_recovery_status()
        elif selected == choices[1]:
            self.create_store_backup_now()
        else:
            self.restore_store_backup_ui()

    def create_store_backup_now(self) -> None:
        try:
            store = self._companion_store()
            backup = create_store_backup(store.root, build_id=self._bundle_build_id())
        except Exception as error:
            QtWidgets.QMessageBox.critical(Gui.getMainWindow(), "Store 备份失败", str(error))
            return
        QtWidgets.QMessageBox.information(
            Gui.getMainWindow(),
            "Store 备份完成",
            f"已创建 WAL 一致备份：\n{backup.name}",
        )

    def restore_store_backup_ui(self) -> None:
        try:
            store = self._companion_store()
            backups = tuple(
                sorted(store.backup_root.glob("metadata*.sqlite"), reverse=True)
            )
        except Exception as error:
            QtWidgets.QMessageBox.critical(Gui.getMainWindow(), "读取备份失败", str(error))
            return
        if not backups:
            QtWidgets.QMessageBox.information(
                Gui.getMainWindow(), "恢复 Store", "尚无可恢复的 Store 备份。"
            )
            return
        labels = [item.name for item in backups]
        selected, accepted = QtWidgets.QInputDialog.getItem(
            Gui.getMainWindow(),
            "恢复 Store",
            "恢复前会再备份当前数据库。选择备份：",
            labels,
            0,
            False,
        )
        if not accepted:
            return
        if (
            QtWidgets.QMessageBox.question(
                Gui.getMainWindow(),
                "确认恢复 Store",
                "当前数据库会先保留副本，然后以所选兼容备份恢复并重新打开 Agent。继续吗？",
            )
            != QtWidgets.QMessageBox.Yes
        ):
            return
        candidate = backups[labels.index(selected)]
        root = store.root
        build_id = self._bundle_build_id()
        store.close()
        self._store = None
        try:
            restore_store_backup(root, candidate, build_id=build_id)
            self._reset_after_store_restore()
            self._companion_store()
            if App.ActiveDocument is not None:
                self._document_identity(App.ActiveDocument, self._store)
        except Exception as error:
            self._store = None
            self._store_hydrated = False
            try:
                self._companion_store()
            except Exception:
                pass
            QtWidgets.QMessageBox.critical(Gui.getMainWindow(), "Store 恢复失败", str(error))
            return
        QtWidgets.QMessageBox.information(
            Gui.getMainWindow(), "Store 已恢复", "已恢复兼容备份并重新打开 Agent 数据。"
        )

    def _reset_after_store_restore(self) -> None:
        self._store_hydrated = False
        self._storage_checked = False
        self.conversation = ConversationApplicationService()
        self.agent = AgentApplicationService()
        self._conversation_id = str(uuid.uuid4())
        self._visible_history.clear()
        self._turn_submissions.clear()
        self._document_state.clear()
        self._provisional_documents.clear()
        self._hydrated_documents.clear()
        self._latest_task_by_document.clear()
        self._plan_sources.clear()
        self._pending_preview = None
        self._pending_previews.clear()
        self._clear_geometry_preview()
        if self._dock is not None:
            self._dock.reset_timeline()

    def show_provider_settings(self) -> None:
        ProviderSettingsDialog(self, Gui.getMainWindow()).exec()

    def runtime_request(self, method: str, params: dict[str, object], on_success, on_failure) -> None:
        timeout_seconds = 300.0 if method == "provider.plan" else 50.0
        worker = RuntimeRequest(self.runtime, method, params, timeout_seconds)
        self._requests.add(worker)
        worker.succeeded.connect(on_success)
        worker.failed.connect(on_failure)
        worker.finished.connect(lambda: self._requests.discard(worker))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def background_task(self, callback, on_success, on_failure) -> None:
        worker = BackgroundTask(callback)
        self._requests.add(worker)
        worker.succeeded.connect(on_success)
        worker.failed.connect(on_failure)
        worker.finished.connect(lambda: self._requests.discard(worker))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _start_shadow_readiness_probe(self) -> None:
        if self._shadow_readiness_started:
            return
        self._shadow_readiness_started = True
        helper = (
            Path(App.getHomePath()).parent
            / "Helpers"
            / "SemaCADShadowWorker.app"
            / "Contents"
            / "MacOS"
            / "semacad-shadow-worker"
        )
        self.background_task(
            lambda: self._probe_shadow_helper(helper),
            self._shadow_probe_succeeded,
            self._shadow_probe_failed,
        )

    @staticmethod
    def _probe_shadow_helper(helper: Path) -> bool:
        if not helper.is_file():
            raise FileNotFoundError("签名 Shadow Worker 不存在")
        environment = {
            key: value for key, value in os.environ.items() if key in {"LANG", "LC_ALL"}
        }
        environment.update({"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        with tempfile.TemporaryDirectory(prefix="semacad-shadow-readiness-") as directory:
            completed = subprocess.run(
                [str(helper), "--safe-mode", "--version"],
                cwd=directory,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=60,
                check=False,
            )
        if completed.returncode != 0:
            raise RuntimeError("Shadow Worker readiness probe failed")
        return True

    def _shadow_probe_succeeded(self, _: object) -> None:
        self._shadow_ready = True
        self._shadow_readiness_error = None

    def _shadow_probe_failed(self, message: object) -> None:
        self._shadow_ready = False
        self._shadow_readiness_error = str(message)

    def _companion_store(self) -> CompanionStore:
        if self._store is None:
            root = Path.home() / "Library" / "Application Support" / "semaCAD"
            build_id = self._bundle_build_id()
            preflight = preflight_store(root, build_id=build_id)
            self._store = CompanionStore(root, build_id=build_id, preflight=preflight)
        if not self._store_hydrated:
            self._hydrate_store(self._store)
            self._store_hydrated = True
        if not self._storage_checked:
            self._storage_checked = True
            if self._store.storage_bytes() >= 10 * 1024**3:
                self._storage_warned = True
                QtWidgets.QMessageBox.warning(
                    Gui.getMainWindow(),
                    "semaCAD 本地存储已达 10 GB",
                    "请在版本管理中手动清理旧预览或未固定 checkpoint。"
                    "semaCAD 不会静默删除最新版本或固定 checkpoint。",
                )
        return self._store

    def _hydrate_store(self, store: CompanionStore) -> None:
        thread = store.latest_conversation_thread()
        if thread is None:
            store.ensure_conversation_thread(self._conversation_id)
        else:
            self._conversation_id = thread.conversation_id
        store.cancel_stale_routing_turns(self._conversation_id)
        for turn in store.load_conversation_turn_states(self._conversation_id):
            self.conversation.restore_state(turn)
        messages = store.list_conversation_messages(self._conversation_id)
        self._visible_history = [
            {"role": item.role, "content": item.content} for item in messages
        ]
        if self._dock is not None and messages:
            self._dock.restore_conversation(messages)

    @staticmethod
    def _bundle_build_id() -> str:
        executable = Path(QtCore.QCoreApplication.applicationFilePath()).resolve()
        candidates = (
            executable.parent.parent / "Info.plist",
            Path(App.getHomePath()).resolve().parent / "Info.plist",
        )
        for path in candidates:
            if not path.is_file():
                continue
            try:
                info = plistlib.loads(path.read_bytes())
                build = str(info["CFBundleVersion"])
            except (OSError, KeyError, TypeError, ValueError, plistlib.InvalidFileException):
                continue
            if build:
                return build
        return "dev"

    def submit(
        self,
        prompt: str,
        mode: str,
        reasoning_effort: str,
        dock: AgentDock,
    ) -> None:
        if self._agent_disabled_reason is not None:
            dock.show_error("Agent 已停用；手工 CAD 仍可使用。" + self._agent_disabled_reason)
            return
        try:
            store = self._companion_store()
            interaction_mode = InteractionMode(mode)
            effort = ReasoningEffort(reasoning_effort)
            document = App.ActiveDocument
            document_instance_id = None
            revision = None
            if document is not None:
                document_instance_id, revision, *_ = self._document_identity(document, store)
            previous = self.conversation.active(self._conversation_id)
            turn = self.conversation.submit(
                prompt,
                interaction_mode,
                effort,
                conversation_id=self._conversation_id,
                document_instance_hint=document_instance_id,
            )
            if previous is not None:
                self._persist_conversation_turn(self.conversation.state(previous.turn_id))
            self._turn_submissions[turn.turn_id] = ConversationSubmission(
                document=document,
                document_instance_id=document_instance_id,
                base_revision=revision,
            )
            prior_history = [dict(item) for item in self._visible_history[-40:]]
            self._visible_history.append({"role": "user", "content": turn.prompt})
            self._persist_conversation_turn(turn)
            self._persist_visible_message("user", turn.prompt, turn_id=turn.turn_id)
        except Exception as error:
            dock.show_error(str(error))
            return
        dock.set_busy(True, "正在理解你的消息…")
        started = time.monotonic()
        self.runtime_request(
            "provider.turn",
            {
                "provider": "deepseek",
                "prompt": turn.prompt,
                "history": prior_history,
                "appHelpContext": self._app_help_context().to_dict(),
                "reasoningEffort": turn.reasoning_effort.value,
            },
            lambda result: self._turn_received(
                result,
                dock,
                turn.turn_id,
                turn.conversation_id,
                turn.generation,
                int((time.monotonic() - started) * 1000),
            ),
            lambda message: self._turn_request_failed(
                turn.turn_id,
                turn.conversation_id,
                turn.generation,
                message,
                dock,
            ),
        )

    def request_plan(self, prompt: str, dock: AgentDock) -> None:
        self.submit(prompt, "plan", "high", dock)

    @staticmethod
    def _app_help_context() -> AppHelpContext:
        return AppHelpContext(
            app_version="0.2.0 Beta 1",
            locale="zh-CN",
            capabilities=(
                "回答 semaCAD 使用问题",
                "讲解 FreeCAD 与参数化 CAD 建模方法",
                "将明确的当前文档建模请求转入本地计划与 Shadow 试算",
            ),
            safety_rules=(
                "普通聊天不会创建建模运行",
                "本地试算完成且用户同意执行前不得修改文档",
                "semaCAD 不会自动覆盖或保存原 FCStd",
            ),
        )

    def _turn_received(
        self,
        payload: dict,
        dock: AgentDock,
        turn_id: str,
        conversation_id: str,
        generation: int,
        elapsed_ms: int,
    ) -> None:
        try:
            result = conversation_result_from_dict(payload["result"])
            turn = self.conversation.accept_result(
                result,
                turn_id=turn_id,
                conversation_id=conversation_id,
                generation=generation,
            )
        except Exception as error:
            self._turn_request_failed(
                turn_id,
                conversation_id,
                generation,
                str(error),
                dock,
            )
            return
        if turn is None:
            dock.append_timeline("Thinking", "已丢弃过期的对话返回。", kind="diagnostic")
            return
        if isinstance(result, AssistantReply):
            self._visible_history.append({"role": "assistant", "content": result.message})
            self._persist_conversation_turn(turn)
            self._persist_visible_message("assistant", result.message, turn_id=turn.turn_id)
            dock.set_busy(False)
            dock.show_assistant_reply(result.message, elapsed_ms=elapsed_ms)
            return
        if isinstance(result, Clarification):
            self._visible_history.append({"role": "assistant", "content": result.question})
            self._persist_conversation_turn(turn)
            self._persist_visible_message("assistant", result.question, turn_id=turn.turn_id)
            dock.set_busy(False)
            dock.show_assistant_reply(result.question, elapsed_ms=elapsed_ms)
            return
        if isinstance(result, ModelingIntent):
            self._promote_modeling_turn(turn, result, dock)

    def _turn_request_failed(
        self,
        turn_id: str,
        conversation_id: str,
        generation: int,
        message: str,
        dock: AgentDock,
    ) -> None:
        try:
            turn = self.conversation.state(turn_id)
        except SemaError:
            return
        if not turn.accepts_callback(
            turn_id=turn_id,
            conversation_id=conversation_id,
            generation=generation,
        ):
            dock.append_timeline("Thinking", "已忽略过期请求的失败返回。", kind="diagnostic")
            return
        blocked = self.conversation.block(turn_id)
        self._persist_conversation_turn(blocked)
        dock.set_busy(False)
        dock.show_error(message)

    def _promote_modeling_turn(
        self,
        turn,
        result: ModelingIntent,
        dock: AgentDock,
    ) -> None:
        submission = self._turn_submissions.get(turn.turn_id)
        document = App.ActiveDocument
        if (
            submission is None
            or submission.document is None
            or document is not submission.document
            or submission.document_instance_id is None
            or submission.base_revision is None
            or self._document_state.get(id(document))
            != (submission.document_instance_id, submission.base_revision)
        ):
            blocked = self.conversation.block(turn.turn_id)
            self._persist_conversation_turn(blocked)
            dock.set_busy(False)
            dock.show_assistant_reply(
                "建模请求返回前文档已关闭、切换或发生变化。请确认当前文档后重新发送。"
            )
            return
        try:
            store = self._companion_store()
            previous = self.agent.active_for_document(submission.document_instance_id)
            tentative = AgentRunState.start(
                task_id=str(uuid.uuid4()),
                document_instance_id=submission.document_instance_id,
                base_revision=submission.base_revision,
                prompt=result.normalized_prompt,
                mode=AgentMode.PLAN if turn.mode is InteractionMode.PLAN else AgentMode.DIRECT,
                reasoning_effort=turn.reasoning_effort,
            )
            snapshot, context = self._build_plan_context(document, tentative)
            document_instance_id, revision, filename, resource_id, source_digest = (
                self._document_identity(document, store)
            )
            if (
                document_instance_id != tentative.document_instance_id
                or revision != tentative.base_revision
            ):
                raise SemaError(ErrorCode.STALE_BASE, "Document identity changed during promotion")
            store.upsert_document(
                document_instance_id,
                resource_id=resource_id,
                source_digest=source_digest,
                local_path_hint=filename,
                base_revision=revision,
            )
            # Only now mutate the per-document Agent session. Everything above is
            # read-only preparation, so a failed promotion cannot cancel an older run.
            state = self.agent.submit(
                result.normalized_prompt,
                AgentMode.PLAN if turn.mode is InteractionMode.PLAN else AgentMode.DIRECT,
                turn.reasoning_effort,
                document_instance_id=submission.document_instance_id,
                base_revision=submission.base_revision,
                task_id=tentative.task_id,
            )
            if previous is not None:
                cancelled = self.agent.state(previous.task_id)
                if cancelled.phase is AgentPhase.CANCELLED:
                    self._persist_state(cancelled)
            self._plan_sources[state.task_id] = PlanSession(
                document=document,
                snapshot=snapshot,
                provider_context=context,
                original_prompt=result.normalized_prompt,
            )
            self._latest_task_by_document[state.document_instance_id] = state.task_id
            store.save_agent_run(state)
            promoted = self.conversation.promote(turn.turn_id, state.task_id)
            self._persist_conversation_turn(promoted)
        except Exception as error:
            try:
                blocked = self.conversation.block(turn.turn_id)
                self._persist_conversation_turn(blocked)
            except Exception:
                pass
            dock.set_busy(False)
            dock.show_error(str(error))
            return
        # Ordinary replies never reach this branch, so existing previews and approvals
        # remain intact until a new modeling task has been safely promoted.
        self._clear_geometry_preview(document)
        self._discard_pending_preview(document_instance_id=state.document_instance_id)
        dock.current_state = state
        dock.show_event(state.events[-1])
        dock.set_busy(True, "正在生成建模计划…")
        self._send_provider_request(state.task_id, result.normalized_prompt, dock)

    def _persist_conversation_turn(self, turn) -> None:
        store = self._companion_store()
        callback = getattr(store, "save_conversation_turn", None)
        if callback is not None:
            callback(turn)

    def _persist_visible_message(self, role: str, content: str, *, turn_id: str) -> None:
        store = self._companion_store()
        callback = getattr(store, "append_conversation_message", None)
        if callback is not None:
            callback(
                self._conversation_id,
                turn_id=turn_id,
                role=role,
                content=content,
            )

    def _document_identity(self, doc, store: CompanionStore):
        filename = str(getattr(doc, "FileName", "")) or None
        resource_id = None
        source_digest = None
        if filename and Path(filename).is_file():
            path = Path(filename)
            stat = path.stat()
            resource_id = f"{stat.st_dev}:{stat.st_ino}"
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            source_digest = digest.hexdigest()
        document_key = id(doc)
        existing = store.find_document_instance(
            resource_id=resource_id,
            source_digest=source_digest,
        )
        if document_key not in self._document_state:
            if existing is None:
                self._document_state[document_key] = (str(uuid.uuid4()), 0)
                self._provisional_documents.add(document_key)
            else:
                self._document_state[document_key] = existing
        elif document_key in self._provisional_documents and existing is not None:
            previous_id, _previous_revision = self._document_state[document_key]
            # A document can be activated before FreeCAD has populated FileName.
            # Reconcile that temporary identity once the saved resource becomes
            # visible, but never silently move an already-running model task.
            if self.agent.active_for_document(previous_id) is None:
                self._document_state[document_key] = existing
                self._provisional_documents.discard(document_key)
                self._hydrated_documents.discard(previous_id)
                self._latest_task_by_document.pop(previous_id, None)
        document_instance_id, revision = self._document_state[document_key]
        self._hydrate_document_session(doc, document_instance_id, revision, store)
        return document_instance_id, revision, filename, resource_id, source_digest

    def _hydrate_document_session(
        self,
        document,
        document_instance_id: str,
        revision: int,
        store: CompanionStore,
    ) -> None:
        if document_instance_id in self._hydrated_documents:
            return
        self._hydrated_documents.add(document_instance_id)
        records = store.list_agent_runs(document_instance_id)
        for record in reversed(records):
            state = store.load_agent_run_state(record.task_id)
            if state is not None:
                self.agent.restore_state(state)
        if not records:
            return
        latest = self.agent.state(records[0].task_id)
        self._latest_task_by_document[document_instance_id] = latest.task_id
        interrupted = {
            AgentPhase.PLANNING,
            AgentPhase.REVISING,
            AgentPhase.COMPILING,
            AgentPhase.SHADOWING,
            AgentPhase.COMMITTING,
            AgentPhase.PREVIEW_READY,
        }
        if latest.phase in interrupted:
            latest = self.agent.block(
                latest.task_id,
                "上次运行因应用重启中断；旧预览和批准均已失效，请再次修改或重新提交。",
            )
            store.save_agent_run(latest)
        if (
            latest.candidate_plan is not None
            and latest.base_revision == revision
            and latest.phase
            in {
                AgentPhase.PLAN_READY,
                AgentPhase.CLARIFICATION_REQUIRED,
                AgentPhase.BLOCKED,
            }
        ):
            try:
                snapshot, context = self._build_plan_context(document, latest)
                self._plan_sources[latest.task_id] = PlanSession(
                    document=document,
                    snapshot=snapshot,
                    provider_context=context,
                    original_prompt=latest.prompt,
                    provider_revision=latest.provider_revision,
                )
            except Exception:
                pass
        if App.ActiveDocument is document:
            self._render_document_session(document)

    def document_activated(self, document) -> None:
        if self._dock is not None:
            self._dock.refresh_document_state()
        if document is None:
            if self._dock is not None:
                self._dock.clear_document_card()
            return
        try:
            self._document_identity(document, self._companion_store())
        except Exception:
            return
        self._render_document_session(document)

    def document_saved(self, document) -> None:
        """Refresh the persistent resource binding after Save or Save As."""

        if document is None:
            return
        try:
            store = self._companion_store()
            document_instance_id, revision, filename, resource_id, source_digest = (
                self._document_identity(document, store)
            )
            store.upsert_document(
                document_instance_id,
                resource_id=resource_id,
                source_digest=source_digest,
                local_path_hint=filename,
                base_revision=revision,
            )
        except Exception:
            # Saving the CAD file must remain usable even if Agent persistence is
            # unavailable; Store preflight will surface the storage failure.
            return

    def _render_document_session(self, document) -> None:
        if self._dock is None:
            return
        identity = self._document_state.get(id(document))
        if identity is None:
            self._pending_preview = None
            self._dock.clear_document_card()
            return
        self._pending_preview = self._pending_previews.get(identity[0])
        task_id = self._latest_task_by_document.get(identity[0])
        if task_id is None:
            self._dock.clear_document_card()
            return
        try:
            state = self.agent.state(task_id)
        except SemaError:
            self._dock.clear_document_card()
            return
        self._dock.current_state = state
        if state.phase in {AgentPhase.PLAN_READY, AgentPhase.CLARIFICATION_REQUIRED}:
            if state.candidate_plan is not None:
                self._dock.show_candidate_plan(state.candidate_plan, "已恢复", state)
        elif state.phase in {AgentPhase.COMPILING, AgentPhase.SHADOWING}:
            self._dock.show_compiling(state)
        elif state.phase is AgentPhase.PREVIEW_READY:
            pending = self._pending_previews.get(identity[0])
            if pending is not None and pending.task_id == state.task_id:
                self._dock.show_preview(pending.preview, state)
            else:
                self._dock.invalidate_preview(state, "旧批准未持久化；请重新试算。")
        elif state.phase in {AgentPhase.BLOCKED, AgentPhase.STALE}:
            self._dock.invalidate_preview(state, "该文档的上次运行需要重新生成或修改。")
        elif state.phase is AgentPhase.CANCELLED:
            self._dock.show_cancelled(state)
        elif state.phase is AgentPhase.COMMITTED:
            self._dock.show_restored_result(state, "该文档的上次 Agent 写入已完成。")
        else:
            self._dock.clear_document_card()

    def _build_plan_context(self, doc, state):
        snapshot = build_snapshot(
            doc,
            document_instance_id=state.document_instance_id,
            base_revision=state.base_revision,
        )
        names = self._task_object_names(snapshot, state.prompt)
        if not names and snapshot.active_body:
            names.add(snapshot.active_body)
        by_name = {item.name: item for item in snapshot.objects}
        policy = DisclosurePolicy(
            object_names=frozenset(names),
            property_names={
                name: frozenset(by_name[name].properties)
                for name in names
                if name in by_name
            },
            include_expressions=True,
            include_shape_summary=False,
            include_operation_contracts=True,
        )
        context = build_provider_context(
            snapshot,
            task_id=state.task_id,
            bound_refs=snapshot.selection,
            capabilities=self._provider_capabilities(),
            policy=policy,
        )
        return snapshot, context

    def _send_provider_request(
        self,
        task_id: str,
        prompt: str,
        dock: AgentDock,
    ) -> None:
        source = self._plan_sources[task_id]
        state = self.agent.state(task_id)
        generation = state.generation
        document_id = state.document_instance_id
        base_revision = state.base_revision
        started = time.monotonic()
        self.runtime_request(
            "provider.plan",
            {
                "provider": "deepseek",
                "prompt": prompt,
                "context": source.provider_context.to_dict(),
                "thinking": True,
                "reasoningEffort": state.reasoning_effort.value,
            },
            lambda result: self._plan_received(
                result,
                dock,
                task_id,
                generation,
                document_id,
                base_revision,
                int((time.monotonic() - started) * 1000),
            ),
            lambda message: self._plan_request_failed(
                task_id,
                generation,
                document_id,
                base_revision,
                message,
                dock,
            ),
        )

    def _provider_capabilities(self) -> tuple[str, ...]:
        resource_root = Path(App.getResourceDir())
        # FreeCAD's macOS runtime reports Contents/Resources/share as its
        # resource directory, while some development layouts report the
        # parent Resources directory. Accept both exact layouts instead of
        # silently dropping all maintained L3 recipes because of a doubled
        # `share/share` path.
        candidates = (
            resource_root / "semaCAD" / "schemas" / "capabilities.v1.json",
            resource_root / "share" / "semaCAD" / "schemas" / "capabilities.v1.json",
        )
        for path in candidates:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                visible = raw["providerVisibleLevels"]
                levels = raw["levels"]
                disabled = set(raw.get("disabledCapabilities", {}))
                result = [
                    f"{level}:{name}"
                    for level in visible
                    for name in levels[level]
                    if level != "L4_LOCAL_ONLY"
                    and name not in disabled
                ]
                if result:
                    return tuple(result)
            except (OSError, KeyError, TypeError, json.JSONDecodeError):
                continue
        return tuple(f"L2:{name}" for name in sorted(SUPPORTED_OPERATION_KINDS))

    @staticmethod
    def _task_object_names(snapshot, prompt: str) -> set[str]:
        normalized = prompt.casefold()
        selected = {ref.object_name for ref in snapshot.selection if ref.object_name}
        names = {
            item.name
            for item in snapshot.objects
            if item.name.casefold() in normalized or item.label.casefold() in normalized
        }
        aliases = {
            "凸台": {"PartDesign::Pad"},
            "pad": {"PartDesign::Pad"},
            "凹槽": {"PartDesign::Pocket"},
            "pocket": {"PartDesign::Pocket"},
            "孔": {"PartDesign::Hole"},
            "hole": {"PartDesign::Hole"},
            "圆角": {"PartDesign::Fillet"},
            "fillet": {"PartDesign::Fillet"},
            "倒角": {"PartDesign::Chamfer"},
            "chamfer": {"PartDesign::Chamfer"},
            "草图": {"Sketcher::SketchObject"},
            "sketch": {"Sketcher::SketchObject"},
            "阵列": {"PartDesign::LinearPattern", "PartDesign::PolarPattern"},
            "pattern": {"PartDesign::LinearPattern", "PartDesign::PolarPattern"},
        }
        for alias, type_ids in aliases.items():
            if alias not in normalized:
                continue
            matches = {item.name for item in snapshot.objects if item.type_id in type_ids}
            selected_matches = matches.intersection(selected)
            if selected_matches:
                names.update(selected_matches)
            elif len(matches) == 1:
                names.update(matches)
            elif len(matches) > 1:
                raise RuntimeError(f"文档中有多个“{alias}”候选，请先在模型树或视图中选择目标。")
        names.update(selected)
        return names

    def _plan_received(
        self,
        result: dict,
        dock: AgentDock,
        expected_task_id: str,
        generation: int,
        document_instance_id: str,
        base_revision: int,
        elapsed_ms: int,
    ) -> None:
        try:
            plan = CandidatePlan.from_dict(result["candidatePlan"])
        except Exception as error:
            self._block_run(expected_task_id, error, dock)
            return
        if plan.task_id != expected_task_id:
            self._block_run(expected_task_id, "模型计划与当前任务不匹配，已阻止继续。", dock)
            return
        source = self._plan_sources.get(plan.task_id)
        if source is None:
            return
        source.provider_revision += 1
        state = self.agent.accept_candidate(
            plan,
            task_id=expected_task_id,
            generation=generation,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
            provider_revision=source.provider_revision,
            elapsed_ms=elapsed_ms,
        )
        if state is None:
            dock.append_timeline("Thinking", "已丢弃过期的模型返回。", kind="diagnostic")
            return
        self._persist_state(state)
        dock.set_busy(False)
        dock.show_event(state.events[-1])
        if plan.clarification_questions:
            dock.show_candidate_plan(plan, str(result.get("model", "DeepSeek")), state)
            return
        if state.mode is AgentMode.DIRECT:
            self.execute_plan(
                state.task_id,
                state.candidate_revision,
                state.generation,
                dock,
            )
            return
        dock.show_candidate_plan(plan, str(result.get("model", "DeepSeek")), state)

    def execute_plan(
        self,
        task_id: str,
        candidate_revision: int,
        generation: int,
        dock: AgentDock,
    ) -> None:
        try:
            state = self.agent.execute_plan(task_id, candidate_revision, generation)
        except Exception as error:
            dock.show_error(str(error))
            return
        self._persist_state(state)
        dock.show_event(state.events[-1])
        dock.show_compiling(state)
        source = self._plan_sources.get(task_id)
        if source is None or state.candidate_plan is None:
            self._block_run(task_id, "候选计划对应的本地基态已失效，请重新生成。", dock)
            return
        document = source.document
        snapshot = source.snapshot
        provider_context = source.provider_context
        if App.ActiveDocument is not document:
            self._block_run(task_id, "当前文档已经切换，请回到原文档并重新生成计划。", dock)
            return
        plan = state.candidate_plan
        try:
            allowed_operations = {
                item.split(":", 1)[1]
                for item in self._provider_capabilities()
                if item.startswith("L2:")
            }
            disallowed = sorted(
                {item.kind for item in plan.proposed_operations}.difference(allowed_operations)
            )
            if disallowed:
                raise SemaError(
                    ErrorCode.UNSUPPORTED_OPERATION,
                    "candidate plan contains disabled operations: " + ", ".join(disallowed),
                )
            manifest = compile_manifest(
                snapshot,
                plan,
                disclosed_names=frozenset(
                    item["name"]
                    for item in provider_context.objects
                    if isinstance(item.get("name"), str)
                ),
            )
            store = self._companion_store()
            adapter = FreeCADDocumentAdapter(
                document,
                document_instance_id=manifest.document_instance_id,
                base_revision=manifest.base_revision,
                checkpoint_root=store.checkpoint_root,
                store=store,
            )
            if adapter.base_fingerprint(manifest) != manifest.base_fingerprint:
                raise SemaError(
                    ErrorCode.STALE_BASE,
                    "live document no longer matches the candidate plan base",
                )
            preview_directory = store.preview_root / manifest.document_instance_id / manifest.operation_id
            preview_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            base_path = preview_directory / "base.FCStd"
            document.saveCopy(str(base_path))
            helper_bundle = (
                Path(App.getHomePath()).parent
                / "Helpers"
                / "SemaCADShadowWorker.app"
            )
            worker = ShadowWorkerRunner(
                executable=(
                    helper_bundle / "Contents" / "MacOS" / "semacad-shadow-worker"
                ),
                module_root=(
                    helper_bundle / "Contents" / "Mod" / "SemaCAD" / "vendor"
                ),
                require_release_helper=True,
                # The background readiness probe normally primes Gatekeeper and
                # dyld. Keep a fail-closed 60 s cold-start ceiling for the first
                # request after a fresh install or signature change.
                timeout_seconds=60,
            )
        except Exception as error:
            if self._is_stale_base_error(error):
                self._block_run(
                    task_id,
                    "当前文档与候选计划的本地基态不再一致；旧计划和预览已失效，请重新发送建模请求。",
                    dock,
                )
                return
            self._request_plan_revision(task_id, plan, "compile", error, dock)
            return
        state = self.agent.begin_shadow(task_id, harness_revision=source.revision_count)
        self._persist_state(state)
        dock.current_state = state
        dock.show_event(state.events[-1])
        dock.show_compiling(state)
        generation = state.generation
        document_id = state.document_instance_id
        base_revision = state.base_revision
        started = time.monotonic()
        self.background_task(
            lambda: worker.simulate(base_path, manifest, preview_directory),
            lambda preview: self._preview_ready(
                document,
                adapter,
                manifest,
                preview,
                dock,
                task_id=task_id,
                generation=generation,
                document_instance_id=document_id,
                base_revision=base_revision,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                plan=plan,
            ),
            lambda message: self._shadow_failed(
                task_id,
                generation,
                document_id,
                base_revision,
                document,
                plan,
                message,
                dock,
            ),
        )

    def _shadow_failed(
        self,
        task_id: str,
        generation: int,
        document_instance_id: str,
        base_revision: int,
        document,
        plan: CandidatePlan,
        message: object,
        dock: AgentDock,
    ) -> None:
        try:
            state = self.agent.state(task_id)
        except SemaError:
            return
        if not state.accepts_callback(
            task_id=task_id,
            generation=generation,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
        ):
            dock.append_timeline("Thinking", "已忽略过期 Shadow 的失败返回。", kind="diagnostic")
            return
        if (
            App.ActiveDocument is not document
            or self._document_state.get(id(document))
            != (document_instance_id, base_revision)
        ):
            self._block_run(task_id, "Shadow 返回时文档身份已变化，请重新生成计划。", dock)
            return
        if self._is_stale_base_error(message):
            self._block_run(
                task_id,
                "当前文档与本地试算基态不再一致；旧计划和预览已失效，请重新发送建模请求。",
                dock,
            )
            return
        self._request_plan_revision(task_id, plan, "shadow", message, dock)

    def _preview_ready(
        self,
        document,
        adapter,
        manifest,
        preview,
        dock: AgentDock,
        *,
        task_id: str | None = None,
        generation: int = 0,
        document_instance_id: str | None = None,
        base_revision: int = 0,
        elapsed_ms: int | None = None,
        plan: CandidatePlan | None = None,
    ) -> None:
        preview_hash = canonical_hash(preview.to_dict())
        state = None
        if task_id is not None and document_instance_id is not None:
            try:
                current = self.agent.state(task_id)
            except SemaError:
                return
            if not current.accepts_callback(
                task_id=task_id,
                generation=generation,
                document_instance_id=document_instance_id,
                base_revision=base_revision,
            ):
                dock.append_timeline("Thinking", "已丢弃过期的 Shadow 返回。", kind="diagnostic")
                return
            if (
                App.ActiveDocument is not document
                or self._document_state.get(id(document))
                != (document_instance_id, base_revision)
            ):
                self._block_run(task_id, "试算期间文档已切换或变化，预览已作废。", dock)
                return
            state = self.agent.accept_preview(
                task_id=task_id,
                generation=generation,
                document_instance_id=document_instance_id,
                base_revision=base_revision,
                preview_hash=preview_hash,
                summary=(
                    f"{len(preview.feature_diff)} 项特征变化，"
                    f"{len(preview.parameter_diff)} 项参数变化"
                ),
                elapsed_ms=elapsed_ms,
            )
            if state is None:
                dock.append_timeline("Thinking", "已丢弃过期的 Shadow 返回。", kind="diagnostic")
                return
            self._persist_state(state)
        coordinator = SafeCommitCoordinator(self._companion_store(), self._approval, adapter)
        pending = PendingPreview(
            task_id or "",
            generation,
            preview_hash,
            document,
            manifest,
            preview,
            coordinator,
            adapter,
        )
        self._pending_previews[manifest.document_instance_id] = pending
        self._pending_preview = pending
        dock.set_busy(False)
        if state is not None:
            dock.show_event(state.events[-1])
        dock.show_preview(preview, state)
        if not self._show_geometry_preview(document, manifest, preview):
            dock.diagnostics_view.append("3D 临时叠加不可用；结构化差异与正式指纹仍有效。")

    @staticmethod
    def _preview_failed(message: str, dock: AgentDock) -> None:
        dock.set_busy(False)
        dock.show_error(message)

    def _persist_state(self, state) -> None:
        self._companion_store().save_agent_run(state)

    def _discard_pending_preview(
        self,
        *,
        task_id: str | None = None,
        document_instance_id: str | None = None,
    ) -> None:
        stale_keys = [
            key
            for key, pending in self._pending_previews.items()
            if (task_id is not None and pending.task_id == task_id)
            or (document_instance_id is not None and key == document_instance_id)
        ]
        for key in stale_keys:
            pending = self._pending_previews.pop(key)
            if self._pending_preview is pending:
                self._pending_preview = None

    def _block_run(self, task_id: str, message: object, dock: AgentDock) -> None:
        safe_message = sanitize_agent_message(message)
        try:
            state = self.agent.block(task_id, safe_message)
            self._persist_state(state)
            dock.current_state = state
            dock.show_event(state.events[-1])
        except Exception:
            pass
        self._plan_failed(safe_message, dock)

    @staticmethod
    def _provider_safe_diagnostic(error: object) -> tuple[str, str]:
        if isinstance(error, SemaError):
            code = error.code.value
            message = error.message
            details = error.details
            failed_checks = details.get("failedChecks") if details is not None else None
            if isinstance(failed_checks, (list, tuple)):
                allowed_checks = tuple(
                    item
                    for item in failed_checks
                    if isinstance(item, str) and item in MANDATORY_INVARIANTS
                )
                if allowed_checks:
                    message = "Failed local checks: " + ", ".join(allowed_checks) + "."
                    if "operations.effectful" in allowed_checks:
                        message += (
                            " At least one shape-producing operation had no measurable effect;"
                            " check feature order, sketch support, and additive or subtractive direction."
                        )
        else:
            rendered = str(error)
            prefix, separator, remainder = rendered.partition(":")
            known = {item.value for item in ErrorCode}
            if separator and prefix in known:
                code = prefix
                message = remainder.strip()
            else:
                code = ErrorCode.VALIDATION_FAILED.value
                message = "The local Harness rejected the candidate plan."
        if (
            len(message) > 320
            or "/" in message
            or "\\" in message
            or any(not character.isprintable() for character in message)
        ):
            message = "The local Harness rejected the candidate plan."
        return code, message

    @staticmethod
    def _is_stale_base_error(error: object) -> bool:
        if isinstance(error, SemaError):
            return error.code is ErrorCode.STALE_BASE
        prefix, separator, _remainder = str(error).partition(":")
        return bool(separator and prefix == ErrorCode.STALE_BASE.value)

    def _request_plan_revision(
        self,
        task_id: str,
        plan: CandidatePlan,
        phase: str,
        error: object,
        dock: AgentDock,
    ) -> None:
        source = self._plan_sources.get(task_id)
        if source is None:
            self._plan_failed("候选计划的本地修订会话已失效，请重新生成。", dock)
            return
        if App.ActiveDocument is not source.document:
            self._plan_sources.pop(task_id, None)
            self._plan_failed("修订前文档已经切换，已阻止继续。", dock)
            return
        code, message = self._provider_safe_diagnostic(error)
        if source.revision_count >= self.MAX_HARNESS_REVISIONS:
            self._block_run(
                task_id,
                f"本地验证在 {self.MAX_HARNESS_REVISIONS} 轮修订后仍未通过：{code}。"
                "请调整需求或手工检查文档后重试。",
                dock,
            )
            return
        source.revision_count += 1
        revision_prompt = build_harness_plan_revision_prompt(
            task_id=task_id,
            original_prompt=source.original_prompt,
            previous_plan=plan,
            phase=phase,
            code=code,
            message=message,
            revision=source.revision_count,
            maximum_revisions=self.MAX_HARNESS_REVISIONS,
        )
        try:
            blocked = self.agent.block(task_id, f"Harness {phase}: {code} {message}")
            revised = self.agent.revise_plan(task_id, revision_prompt)
            self._persist_state(blocked)
            self._persist_state(revised)
            dock.current_state = revised
            dock.show_event(blocked.events[-1])
            dock.show_event(revised.events[-1])
        except Exception as transition_error:
            self._plan_failed(str(transition_error), dock)
            return
        dock.set_busy(
            True,
            f"本地诊断未通过，正在自动修订 {source.revision_count}/{self.MAX_HARNESS_REVISIONS}…",
        )
        self._send_provider_request(
            task_id,
            revision_prompt,
            dock,
        )

    def _plan_request_failed(
        self,
        task_id: str,
        generation: int,
        document_instance_id: str,
        base_revision: int,
        message: str,
        dock: AgentDock,
    ) -> None:
        try:
            state = self.agent.state(task_id)
        except SemaError:
            return
        if not state.accepts_callback(
            task_id=task_id,
            generation=generation,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
        ):
            dock.append_timeline("Thinking", "已忽略过期请求的失败返回。", kind="diagnostic")
            return
        self._block_run(task_id, message, dock)

    def revise_plan(self, task_id: str, feedback: str, dock: AgentDock) -> None:
        source = self._plan_sources.get(task_id)
        if source is None:
            dock.show_error("计划对应的本地基态已失效，请重新提交任务。")
            return
        previous_plan = self.agent.state(task_id).candidate_plan
        self._clear_geometry_preview(source.document)
        self._discard_pending_preview(task_id=task_id)
        try:
            state = self.agent.revise_plan(task_id, feedback)
            self._persist_state(state)
        except Exception as error:
            dock.show_error(str(error))
            return
        dock.current_state = state
        dock.show_event(state.events[-1])
        dock.invalidate_preview(state, "旧计划、manifest、预览和批准均已失效。")
        dock.set_busy(True, "正在根据反馈修改计划…")
        revision_prompt = build_user_plan_revision_prompt(
            task_id=task_id,
            original_prompt=source.original_prompt,
            previous_plan=previous_plan,
            feedback=feedback,
        )
        self._send_provider_request(task_id, revision_prompt, dock)

    def cancel_run(self, task_id: str, dock: AgentDock) -> None:
        source = self._plan_sources.get(task_id)
        try:
            state = self.agent.cancel_run(task_id)
            self._persist_state(state)
        except Exception as error:
            dock.show_error(str(error))
            return
        timer = self._replan_timers.pop(task_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        if source is not None:
            self._clear_geometry_preview(source.document)
        self._discard_pending_preview(task_id=task_id)
        dock.set_busy(False)
        dock.show_event(state.events[-1])
        dock.show_cancelled(state)

    def notify_document_changed(self, document) -> None:
        if self.updates.available:
            try:
                self.updates.sync_dirty_state()
            except Exception:
                pass
        if self._mutation_depth > 0:
            return
        identity = self._document_state.get(id(document))
        if identity is None:
            return
        document_id, revision = identity
        state = self.agent.active_for_document(document_id)
        if state is None:
            return
        revision += 1
        self._document_state[id(document)] = (document_id, revision)
        try:
            state = self.agent.document_changed(state.task_id, base_revision=revision)
            self._persist_state(state)
        except Exception as error:
            if self._dock is not None:
                self._dock.show_error(str(error))
            return
        self._clear_geometry_preview(document)
        self._discard_pending_preview(task_id=state.task_id)
        if self._dock is not None:
            self._dock.show_event(state.events[-1])
            self._dock.invalidate_preview(
                state,
                f"检测到手工 CAD 变化；第 {state.auto_replan_count} 次等待稳定重算。",
            )
        timer = self._replan_timers.get(state.task_id)
        if timer is None:
            timer = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(
                lambda task_id=state.task_id: self._auto_replan_after_stable(task_id)
            )
            self._replan_timers[state.task_id] = timer
        timer.start(self.REPLAN_STABLE_MS)

    def _auto_replan_after_stable(self, task_id: str) -> None:
        source = self._plan_sources.get(task_id)
        if source is None or App.ActiveDocument is not source.document:
            return
        try:
            stale = self.agent.state(task_id)
            if stale.phase is not AgentPhase.STALE:
                return
            state = self.agent.restart_after_stale(task_id)
            snapshot, context = self._build_plan_context(source.document, state)
            source.snapshot = snapshot
            source.provider_context = context
            source.revision_count = 0
            self._persist_state(state)
        except Exception as error:
            if self._dock is not None:
                self._block_run(task_id, error, self._dock)
            return
        if self._dock is not None:
            self._dock.current_state = state
            self._dock.show_event(state.events[-1])
            self._dock.set_busy(True, "正在基于当前文档重新生成…")
            self._send_provider_request(task_id, state.prompt, self._dock)

    def document_closed(self, document) -> None:
        document_key = id(document)
        identity = self._document_state.pop(document_key, None)
        self._provisional_documents.discard(document_key)
        if identity is None:
            return
        self._clear_geometry_preview(document)
        self._discard_pending_preview(document_instance_id=identity[0])
        state = self.agent.active_for_document(identity[0])
        if state is None:
            return
        try:
            cancelled = self.agent.cancel_run(state.task_id)
            self._persist_state(cancelled)
        except Exception:
            pass
        timer = self._replan_timers.pop(state.task_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def _show_geometry_preview(self, document, manifest, preview) -> bool:
        if not preview.preview_artifact or not Path(preview.preview_artifact).is_file():
            return False
        self._clear_geometry_preview(document)
        preview_document = None
        try:
            from pivy import coin

            preview_document = App.openDocument(str(preview.preview_artifact), True)
            body = preview_document.getObject(manifest.operations[0].target_body)
            tip = getattr(body, "Tip", None) if body is not None else None
            shape = getattr(tip, "Shape", None) if tip is not None else None
            if shape is None or shape.isNull():
                return False
            source = coin.SoInput()
            source.setBuffer(shape.writeInventor())
            shape_node = coin.SoDB.readAll(source)
            if shape_node is None:
                return False
            separator = coin.SoSeparator()
            material = coin.SoMaterial()
            material.diffuseColor = (0.05, 0.62, 0.68)
            material.transparency = 0.38
            separator.addChild(material)
            separator.addChild(shape_node)
            view = Gui.getDocument(document.Name).activeView()
            root = view.getSceneGraph()
            root.addChild(separator)
            overlay = (root, separator)
            self._preview_overlays[id(document)] = overlay
            self._preview_overlay = overlay
            view.fitAll()
            return True
        except Exception:
            return False
        finally:
            if preview_document is not None:
                App.closeDocument(preview_document.Name)
            try:
                App.setActiveDocument(document.Name)
            except Exception:
                pass

    def _clear_geometry_preview(self, document=None) -> None:
        if document is None:
            overlays = tuple(self._preview_overlays.values())
            self._preview_overlays.clear()
        else:
            overlay = self._preview_overlays.pop(id(document), None)
            overlays = (overlay,) if overlay is not None else ()
        for root, separator in overlays:
            try:
                root.removeChild(separator)
            except Exception:
                pass
        if self._preview_overlay in overlays or document is None:
            self._preview_overlay = None

    def approve_preview(
        self,
        task_id: str,
        generation: int,
        preview_hash: str,
        dock: AgentDock,
    ) -> None:
        pending = self._pending_preview
        if pending is None:
            dock.show_error("没有可确认的本地预览。")
            return
        if (
            pending.task_id != task_id
            or pending.generation != generation
            or pending.preview_hash != preview_hash
        ):
            dock.show_error("该预览已经失效，已阻止写入。")
            return
        if App.ActiveDocument is not pending.document:
            dock.show_error("当前文档不是该预览的基态文档，已阻止写入。")
            return
        try:
            state = self.agent.approve_preview(task_id, generation, preview_hash)
            self._persist_state(state)
        except Exception as error:
            dock.show_error(str(error))
            return
        dock.current_state = state
        dock.show_event(state.events[-1])
        self._commit_pending_preview(pending, dock, state)

    def confirm_preview(self, dock: AgentDock) -> None:
        """Compatibility entry used by the existing GUI acceptance probe."""

        pending = self._pending_preview
        if pending is None:
            dock.show_error("没有可确认的本地预览。")
            return
        if pending.task_id:
            self.approve_preview(
                pending.task_id,
                pending.generation,
                pending.preview_hash,
                dock,
            )
            return
        self._commit_pending_preview(pending, dock, None)

    def _commit_pending_preview(self, pending: PendingPreview, dock: AgentDock, state) -> None:
        dock.confirm_button.setEnabled(False)
        self._clear_geometry_preview(pending.document)
        started = time.monotonic()
        try:
            token = self._approval.mint(pending.manifest, pending.preview)
            with self.mutation_scope():
                result = pending.coordinator.commit(pending.manifest, pending.preview, token)
        except Exception as error:
            if pending.task_id:
                blocked = self.agent.block(pending.task_id, error)
                self._persist_state(blocked)
                dock.current_state = blocked
            dock.show_error(str(error))
            self._discard_pending_preview(
                document_instance_id=pending.manifest.document_instance_id
            )
            return
        if result.status == "committed":
            self._document_state[id(pending.document)] = (
                pending.manifest.document_instance_id,
                pending.adapter.base_revision,
            )
            filename = str(getattr(pending.document, "FileName", "")) or None
            resource_id = None
            source_digest = None
            if filename and Path(filename).is_file():
                path = Path(filename)
                stat = path.stat()
                resource_id = f"{stat.st_dev}:{stat.st_ino}"
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                source_digest = digest.hexdigest()
            self._companion_store().upsert_document(
                pending.manifest.document_instance_id,
                resource_id=resource_id,
                source_digest=source_digest,
                local_path_hint=filename,
                base_revision=pending.adapter.base_revision,
            )
            if pending.task_id:
                state = self.agent.commit_succeeded(
                    pending.task_id,
                    elapsed_ms=int((time.monotonic() - started) * 1000),
                )
                self._persist_state(state)
                dock.show_event(state.events[-1])
            dock.show_commit_result(
                "已写入当前文档；原 FCStd 尚未自动保存。", True, state
            )
            Gui.activeDocument().activeView().fitAll()
        else:
            message = str(result.error.get("message", "正式写入已阻断")) if result.error else "正式写入已阻断"
            if pending.task_id:
                state = self.agent.block(pending.task_id, message)
                self._persist_state(state)
            dock.show_commit_result(message, False, state)
        self._discard_pending_preview(
            document_instance_id=pending.manifest.document_instance_id
        )

    @staticmethod
    def _plan_failed(message: str, dock: AgentDock) -> None:
        dock.set_busy(False)
        dock.show_error(message)

    def about(self) -> None:
        QtWidgets.QMessageBox.about(
            Gui.getMainWindow(),
            "关于 semaCAD",
            "<h2>semaCAD 0.2.0 Beta 1</h2>"
            "<p>中文、本地优先的智能参数化建模应用。</p>"
            "<p>基于 FreeCAD 1.1.3 与 OCCT 7.8.1。semaCAD 不是 FreeCAD 官方产品。</p>"
            "<p>几何计算与 FCStd 默认保留在本机；模型 API 只接收任务所需的最小上下文。</p>",
        )

    def check_for_updates(self) -> None:
        if not self.updates.available:
            QtWidgets.QMessageBox.information(
                Gui.getMainWindow(),
                "检查新版本",
                self.updates.error or "当前构建未包含 Sparkle 更新能力。",
            )
            return
        try:
            self.updates.check_for_updates()
        except Exception as error:
            QtWidgets.QMessageBox.warning(Gui.getMainWindow(), "检查新版本失败", str(error))

    def open_update_page(self) -> None:
        self.check_for_updates()

    def automatic_update_checks(self) -> bool:
        return (
            self.updates.automatically_checks_for_updates()
            if self.updates.available
            else False
        )

    def set_automatic_update_checks(self, enabled: bool) -> None:
        self.updates.set_automatically_checks_for_updates(enabled)

    def shutdown(self) -> None:
        self._clear_geometry_preview()
        for timer in self._replan_timers.values():
            timer.stop()
            timer.deleteLater()
        self._replan_timers.clear()
        if self._observer_registered:
            try:
                App.removeDocumentObserver(self._document_observer)
            except Exception:
                pass
            self._observer_registered = False
        try:
            self.updates.resume_postponed_install()
        except Exception:
            pass
        self.runtime.stop()
        if self._store is not None:
            self._store.close()
            self._store = None


controller = SemaCADController()
