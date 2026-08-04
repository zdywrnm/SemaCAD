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
from PySide6 import QtCore, QtWidgets

from semacad_core.context import DisclosurePolicy, build_provider_context
from semacad_core.approval import ApprovalService
from semacad_core.agent_service import AgentApplicationService
from semacad_core.agent_state import (
    AgentMode,
    AgentPhase,
    ReasoningEffort,
    sanitize_agent_message,
)
from semacad_core.canonical import canonical_hash
from semacad_core.commit import SafeCommitCoordinator
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import compile_manifest
from semacad_core.protocol import CandidatePlan, SUPPORTED_OPERATION_KINDS
from semacad_core.store import CompanionStore, preflight_store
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
    failed = QtCore.Signal(str)

    def __init__(self, callback) -> None:
        super().__init__()
        self.callback = callback

    def run(self) -> None:
        try:
            self.succeeded.emit(self.callback())
        except Exception as error:
            self.failed.emit(str(error))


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
    continuation: list[dict]
    revision_count: int = 0
    provider_revision: int = 0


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
        if self.controller._dock is not None:
            self.controller._dock.refresh_document_state()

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
        self._requests: set[QtCore.QThread] = set()
        self._document_state: dict[int, tuple[str, int]] = {}
        self._plan_sources: dict[str, PlanSession] = {}
        self._pending_preview: PendingPreview | None = None
        self._provider_history: dict[int, list[dict]] = {}
        self._conversation_records: dict[str, list[dict]] = {}
        self._store: CompanionStore | None = None
        self._agent_disabled_reason: str | None = None
        self._storage_warned = False
        self._storage_checked = False
        self._approval = ApprovalService(ttl_seconds=60)
        self._preview_overlay: tuple[object, object] | None = None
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
        if App.ActiveDocument is None:
            self.show_home()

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
        qm_path = self.module_dir / "Resources" / "translations" / "semaCAD_zh-CN.qm"
        if not qm_path.is_file():
            return
        translator = QtCore.QTranslator(self)
        if translator.load(str(qm_path)):
            QtWidgets.QApplication.instance().installTranslator(translator)
            self._translator = translator

    def _apply_theme(self) -> None:
        qss_path = self.module_dir / "Resources" / "styles" / "semacad-light.qss"
        if not qss_path.is_file():
            return
        marker = "/* semaCAD-theme */"
        app = QtWidgets.QApplication.instance()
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

    def _shadow_probe_failed(self, message: str) -> None:
        self._shadow_ready = False
        self._shadow_readiness_error = message

    def _companion_store(self) -> CompanionStore:
        if self._store is None:
            root = Path.home() / "Library" / "Application Support" / "semaCAD"
            build_id = self._bundle_build_id()
            preflight = preflight_store(root, build_id=build_id)
            self._store = CompanionStore(root, build_id=build_id, preflight=preflight)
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
        self._clear_geometry_preview()
        self._pending_preview = None
        doc = App.ActiveDocument
        if doc is None:
            dock.show_error("请先新建或打开一个 FCStd 文档。")
            return
        try:
            store = self._companion_store()
            document_instance_id, revision, filename, resource_id, source_digest = (
                self._document_identity(doc, store)
            )
            state = self.agent.submit(
                prompt,
                AgentMode(mode),
                ReasoningEffort(reasoning_effort),
                document_instance_id=document_instance_id,
                base_revision=revision,
            )
            snapshot, context = self._build_plan_context(doc, state)
            task_id = state.task_id
            self._plan_sources[task_id] = PlanSession(
                document=doc,
                snapshot=snapshot,
                provider_context=context,
                original_prompt=prompt,
                continuation=[],
            )
            store.upsert_document(
                document_instance_id,
                resource_id=resource_id,
                source_digest=source_digest,
                local_path_hint=filename,
                base_revision=revision,
            )
            store.save_agent_run(state)
        except Exception as error:
            dock.show_error(str(error))
            return
        dock.set_busy(True)
        dock.current_state = state
        dock.show_event(state.events[-1])
        history = self._provider_history.get(id(doc), [])[-12:]
        self._send_provider_request(task_id, prompt, history, dock)

    def request_plan(self, prompt: str, dock: AgentDock) -> None:
        self.submit(prompt, "plan", "high", dock)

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
        if id(doc) not in self._document_state:
            existing = store.find_document_instance(
                resource_id=resource_id,
                source_digest=source_digest,
            )
            self._document_state[id(doc)] = existing or (str(uuid.uuid4()), 0)
        document_instance_id, revision = self._document_state[id(doc)]
        return document_instance_id, revision, filename, resource_id, source_digest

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
        messages: list[dict],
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
                "messages": messages,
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
        path = Path(App.getResourceDir()) / "share" / "semaCAD" / "schemas" / "capabilities.v1.json"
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
            pass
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
        continuation = result.get("continuationMessages", [])
        if isinstance(continuation, list) and all(isinstance(item, dict) for item in continuation):
            source.continuation = [dict(item) for item in continuation]
            self._provider_history[id(source.document)] = source.continuation[-12:]
        self._persist_state(state)
        dock.set_busy(False)
        dock.show_event(state.events[-1])
        dock.show_candidate_plan(plan, str(result.get("model", "DeepSeek")), state)
        if plan.clarification_questions:
            return
        if state.mode is AgentMode.DIRECT:
            self.execute_plan(
                state.task_id,
                state.candidate_revision,
                state.generation,
                dock,
            )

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
            lambda message: self._request_plan_revision(
                plan.task_id,
                plan,
                "shadow",
                message,
                dock,
            ),
        )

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
        if App.ActiveDocument is not document:
            self._preview_failed("试算期间文档已切换，预览已作废。", dock)
            return
        preview_hash = canonical_hash(preview.to_dict())
        state = None
        if task_id is not None and document_instance_id is not None:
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
        self._pending_preview = PendingPreview(
            task_id or "",
            generation,
            preview_hash,
            document,
            manifest,
            preview,
            coordinator,
            adapter,
        )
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
        revision_prompt = (
            "上一候选计划未通过本地 Harness。只修订候选计划，不要声称已经提交；"
            "保持相同 taskId，并使用已披露的操作 Schema。诊断："
            + json.dumps(
                {
                    "phase": phase,
                    "code": code,
                    "message": message,
                    "revision": source.revision_count,
                    "maximumRevisions": self.MAX_HARNESS_REVISIONS,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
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
            source.continuation,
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
        self._clear_geometry_preview()
        if self._pending_preview is not None and self._pending_preview.task_id == task_id:
            self._pending_preview = None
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
        revision_prompt = (
            "用户要求修改当前候选计划。保持相同 taskId；不要声称已经试算或提交。"
            "用户反馈：" + feedback
        )
        self._send_provider_request(task_id, revision_prompt, source.continuation, dock)

    def cancel_run(self, task_id: str, dock: AgentDock) -> None:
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
        self._clear_geometry_preview()
        if self._pending_preview is not None and self._pending_preview.task_id == task_id:
            self._pending_preview = None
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
        self._clear_geometry_preview()
        if self._pending_preview is not None and self._pending_preview.task_id == state.task_id:
            self._pending_preview = None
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
            source.continuation = []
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
            self._send_provider_request(task_id, state.prompt, [], self._dock)

    def document_closed(self, document) -> None:
        identity = self._document_state.pop(id(document), None)
        if identity is None:
            return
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
            self._preview_overlay = (root, separator)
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

    def _clear_geometry_preview(self) -> None:
        if self._preview_overlay is None:
            return
        root, separator = self._preview_overlay
        self._preview_overlay = None
        try:
            root.removeChild(separator)
        except Exception:
            pass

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
        self._clear_geometry_preview()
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
            self._pending_preview = None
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
        self._pending_preview = None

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
