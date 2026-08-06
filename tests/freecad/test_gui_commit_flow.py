from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import hashlib
import json
import os
from pathlib import Path
import time
import traceback


REPO_ROOT = Path(__file__).resolve().parents[2]
APP_RESOURCE = Path(os.environ["SEMACAD_APP_RESOURCE"])
MODULE_ROOT = APP_RESOURCE / "Mod" / "SemaCAD"
sys.path.insert(0, str(MODULE_ROOT / "vendor"))
sys.path.insert(0, str(MODULE_ROOT))

from PySide6 import QtCore, QtWidgets

import FreeCAD as App
import FreeCADGui as Gui

from semacad_core.canonical import normalize_quantity
from semacad_core.operations import compile_manifest
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.protocol import CandidatePlan, Operation, ProviderContext
from semacad_core.store import CompanionStore, preflight_store
from semacad_freecad.adapter import FreeCADDocumentAdapter
from semacad_freecad.snapshot import build_snapshot
from semacad_freecad.worker_runner import ShadowWorkerRunner
from semacad_ui.controller import (
    BackgroundTask,
    DocumentObserver,
    PlanSession,
    SemaCADController,
    controller as workbench_controller,
)
from semacad_ui.ui import AgentDock


def quantity(value: str, dimension: str = "length") -> dict[str, str]:
    return normalize_quantity(value, dimension)


def point(x: str, y: str) -> dict[str, dict[str, str]]:
    return {"x": quantity(x), "y": quantity(y)}


def geometry_ref(geometry_id: str, position: str = "whole") -> dict[str, str]:
    return {"geometryId": geometry_id, "position": position}


def circle_pad_operations() -> tuple[Operation, ...]:
    return (
        Operation(
            kind="create_body",
            target_body="Body",
            arguments={"nameHint": "Body", "label": "GUI 验收主体"},
            write_names=("Body",),
        ),
        Operation(
            kind="create_sketch",
            target_body="Body",
            arguments={
                "nameHint": "Sketch",
                "label": "全约束圆",
                "supportPlane": "XY_Plane",
                "mapMode": "FlatFace",
            },
            write_names=("Sketch",),
        ),
        Operation(
            kind="add_sketch_geometry",
            target_body="Body",
            arguments={
                "sketch": "Sketch",
                "geometry": [{
                    "kind": "circle",
                    "geometryId": "profile",
                    "center": point("0", "0"),
                    "radius": quantity("0.012"),
                }],
            },
            write_names=("Sketch",),
        ),
        Operation(
            kind="add_sketch_constraints",
            target_body="Body",
            arguments={
                "sketch": "Sketch",
                "constraints": [
                    {
                        "kind": "distanceX",
                        "constraintId": "centerX",
                        "references": [geometry_ref("profile", "center")],
                        "value": quantity("0"),
                    },
                    {
                        "kind": "distanceY",
                        "constraintId": "centerY",
                        "references": [geometry_ref("profile", "center")],
                        "value": quantity("0"),
                    },
                    {
                        "kind": "radius",
                        "constraintId": "radius",
                        "references": [geometry_ref("profile")],
                        "value": quantity("0.012"),
                    },
                ],
            },
            write_names=("Sketch",),
        ),
        Operation(
            kind="create_pad",
            target_body="Body",
            arguments={
                "nameHint": "Pad",
                "label": "圆柱凸台",
                "sketch": "Sketch",
                "length": quantity("0.02"),
                "reversed": False,
                "midplane": False,
            },
            write_names=("Pad",),
        ),
    )


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    test_root = Path(os.environ["SEMACAD_GUI_TEST_ROOT"])
    test_root.mkdir(parents=True, exist_ok=True)
    application = QtWidgets.QApplication.instance()
    assert application is not None

    document = App.newDocument("SemaCADGUIAcceptance", "SemaCAD GUI Acceptance")
    App.setActiveDocument(document.Name)
    startup_wait = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(750, startup_wait.quit)
    startup_wait.exec()
    readiness_deadline = time.monotonic() + 60
    while (
        not workbench_controller._shadow_ready
        and workbench_controller._shadow_readiness_error is None
        and time.monotonic() < readiness_deadline
    ):
        application.processEvents()
        time.sleep(0.025)
    semacad_menu = Gui.getMainWindow().findChild(
        QtWidgets.QMenu, "SemaCADGlobalMenu"
    )
    assert semacad_menu is not None
    semacad_menu_action = semacad_menu.menuAction()
    assert semacad_menu.title() == "semaCAD"
    assert semacad_menu_action.text() == "semaCAD"
    assert semacad_menu_action.data() == "semaCAD"
    assert {
        action.text()
        for action in semacad_menu.actions()
        if not action.isSeparator()
    } == {
        "显示 / 隐藏 OpenVac",
        "设置…",
        "检查更新…",
        "Store / 提交恢复…",
        "关于 semaCAD",
    }
    assert workbench_controller._shadow_readiness_started
    assert workbench_controller._shadow_ready, workbench_controller._shadow_readiness_error
    assert workbench_controller.updates.available, workbench_controller.updates.error
    assert workbench_controller.updates.can_check_for_updates()
    provider_capabilities = workbench_controller._provider_capabilities()
    assert "L3:recipe_circular_flange_hole_pattern" in provider_capabilities
    assert "L4_LOCAL_ONLY:commit_manifest" not in provider_capabilities
    assert isinstance(
        workbench_controller.updates.automatically_checks_for_updates(), bool
    )

    # Background Shadow failures must retain their structured, already-safe
    # SemaError across the queued Qt signal. Converting to text here would
    # discard failedChecks before the automatic revision prompt is built.
    background_errors = []
    error_loop = QtCore.QEventLoop()

    def record_background_error(error):
        background_errors.append(error)
        error_loop.quit()

    def raise_background_error():
        raise SemaError(
            ErrorCode.VALIDATION_FAILED,
            "shadow validation failed",
            {"failedChecks": ("operations.effectful",)},
        )

    background_worker = BackgroundTask(raise_background_error)
    background_worker.failed.connect(record_background_error)
    background_worker.start()
    QtCore.QTimer.singleShot(5_000, error_loop.quit)
    error_loop.exec()
    assert background_worker.wait(5_000)
    assert len(background_errors) == 1
    assert isinstance(background_errors[0], SemaError)
    assert background_errors[0].details == {
        "failedChecks": ("operations.effectful",),
    }
    background_worker.deleteLater()
    gui_document = Gui.getDocument(document.Name)
    assert gui_document is not None
    Gui.getMainWindow().hide()
    gui_document.activeView().viewAxonometric()
    user_file = test_root / "user-document.FCStd"
    document.saveAs(str(user_file))
    original_digest = file_digest(user_file)
    document_id = "gui-acceptance-document"
    snapshot = build_snapshot(document, document_instance_id=document_id, base_revision=0)
    manifest = compile_manifest(
        snapshot,
        CandidatePlan(
            task_id="gui-acceptance",
            summary="创建圆柱凸台",
            proposed_operations=circle_pad_operations(),
        ),
    )
    base_path = test_root / "base.FCStd"
    document.saveCopy(str(base_path))

    helper_bundle = APP_RESOURCE.parent / "Helpers" / "SemaCADShadowWorker.app"
    worker = ShadowWorkerRunner(
        executable=helper_bundle / "Contents" / "MacOS" / "semacad-shadow-worker",
        module_root=helper_bundle / "Contents" / "Mod" / "SemaCAD" / "vendor",
        require_release_helper=True,
        timeout_seconds=60,
    )
    preview = worker.simulate(base_path, manifest, test_root / "preview")

    # Cross-process Shadow parity: replay the same manifest in the GUI runtime
    # before touching the user's document so fingerprint drift is diagnosable.
    parity_document = App.openDocument(str(base_path), True)
    parity_adapter = FreeCADDocumentAdapter(
        parity_document,
        document_instance_id=document_id,
        base_revision=0,
        checkpoint_root=test_root / "parity-checkpoints",
    )
    parity_adapter.begin_transaction("semaCAD parity probe")
    parity_adapter.apply_manifest(manifest)
    parity_report = parity_adapter.validate_result(manifest)
    assert parity_report.result_fingerprint == preview.preview_result_fingerprint
    parity_state = parity_adapter._result_state("Body")
    assert all("label" not in item and "diagnostics" not in item for item in parity_state["objects"])
    parity_adapter.abort_transaction()
    App.closeDocument(parity_document.Name)
    App.setActiveDocument(document.Name)

    store_root = test_root / "store"
    store_preflight = preflight_store(store_root, build_id="gui-acceptance")
    store = CompanionStore(
        store_root,
        build_id="gui-acceptance",
        preflight=store_preflight,
    )
    adapter = FreeCADDocumentAdapter(
        document,
        document_instance_id=document_id,
        base_revision=0,
        checkpoint_root=store.checkpoint_root,
        store=store,
    )
    controller = SemaCADController()
    controller._store = store
    controller._document_state[id(document)] = (document_id, 0)
    dock = AgentDock(controller, Gui.getMainWindow())
    Gui.getMainWindow().addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)

    # FreeCAD's observer sends the object (and optionally a property name),
    # not a separate document argument, for object lifecycle callbacks.
    observer_calls = []
    observer_save_calls = []
    observer = DocumentObserver(type("Recorder", (), {
        "notify_document_changed": lambda _self, value: observer_calls.append(value),
        "document_saved": lambda _self, value: observer_save_calls.append(value),
    })())
    observed = type("Observed", (), {"Document": document})()
    observer.slotCreatedObject(observed)
    observer.slotChangedObject(observed, "Label")
    observer.slotDeletedObject(observed)
    observer.slotFinishSaveDocument(document, str(user_file))
    assert observer_calls == [document, document, document]
    assert observer_save_calls == [document]

    # Compile/Shadow diagnostics may be sent back for at most three model
    # revisions, but local paths and raw unexpected exception text must never
    # enter ProviderContext or the revision prompt.
    revision_task = "gui-revision-test"
    revision_plan = CandidatePlan(
        task_id=revision_task,
        summary="修订测试",
        proposed_operations=(),
    )
    revision_context = ProviderContext(
        task_id=revision_task,
        document_instance_id=document_id,
        base_revision=0,
        objects=(),
        bound_refs=(),
        capabilities=("L2:create_body",),
        disclosure_categories=("capability.schema",),
    )
    controller._plan_sources[revision_task] = PlanSession(
        document=document,
        snapshot=snapshot,
        provider_context=revision_context,
        original_prompt="创建零件",
    )
    revision_state = controller.agent.submit(
        "创建零件",
        "plan",
        "high",
        document_instance_id=document_id,
        base_revision=0,
        task_id=revision_task,
    )
    revision_state = controller.agent.accept_candidate(
        revision_plan,
        task_id=revision_task,
        generation=0,
        document_instance_id=document_id,
        base_revision=0,
        provider_revision=1,
    )
    controller.agent.execute_plan(
        revision_task,
        revision_state.candidate_revision,
        revision_state.generation,
    )
    revision_requests = []
    real_runtime_request = controller.runtime_request
    controller.runtime_request = lambda method, params, on_success, on_failure: revision_requests.append(
        (method, params)
    )
    controller._request_plan_revision(
        revision_task,
        revision_plan,
        "compile",
        RuntimeError("/Users/private/project/model.FCStd should never be disclosed"),
        dock,
    )
    assert len(revision_requests) == 1
    assert revision_requests[0][0] == "provider.plan"
    harness_revision_payload = json.loads(revision_requests[0][1]["prompt"])
    assert harness_revision_payload["originalRequest"] == "创建零件"
    assert harness_revision_payload["previousCandidatePlan"]["taskId"] == revision_task
    assert harness_revision_payload["revision"]["kind"] == "harness_diagnostic"
    serialized_revision = str(revision_requests[0][1])
    assert "/Users/private" not in serialized_revision
    assert "VALIDATION_FAILED" in serialized_revision
    controller._request_plan_revision(
        revision_task,
        revision_plan,
        "shadow",
        SemaError(
            ErrorCode.VALIDATION_FAILED,
            "shadow validation failed",
            {
                "failedChecks": ("operations.effectful",),
                "localPath": "/Users/private/must-not-cross",
            },
        ),
        dock,
    )
    assert len(revision_requests) == 2
    effectful_payload = json.loads(revision_requests[1][1]["prompt"])
    effectful_message = effectful_payload["revision"]["message"]
    assert "operations.effectful" in effectful_message
    assert "feature order" in effectful_message
    assert "/Users/private" not in str(revision_requests[1][1])
    controller._plan_sources[revision_task].revision_count = 3
    controller._request_plan_revision(
        revision_task,
        revision_plan,
        "shadow",
        SemaError(ErrorCode.VALIDATION_FAILED, "sketch is under-constrained"),
        dock,
    )
    assert len(revision_requests) == 2
    assert controller.agent.state(revision_task).phase.value == "BLOCKED"

    # Document activation can happen before FreeCAD has populated FileName.
    # Once a saved file becomes identifiable, a provisional UUID must reconcile
    # to the existing Store identity rather than fork the same document history.
    identity_document = App.newDocument(
        "SemaCADIdentityReconciliation", "Identity reconciliation"
    )
    provisional_identity = controller._document_identity(identity_document, store)
    assert provisional_identity[2] is None
    identity_file = test_root / "identity-reconciliation.FCStd"
    identity_document.saveAs(str(identity_file))
    identity_stat = identity_file.stat()
    identity_resource = f"{identity_stat.st_dev}:{identity_stat.st_ino}"
    identity_digest = file_digest(identity_file)
    store.upsert_document(
        "existing-recovered-document",
        resource_id=identity_resource,
        source_digest=identity_digest,
        local_path_hint=str(identity_file),
        base_revision=7,
    )
    reconciled_identity = controller._document_identity(identity_document, store)
    assert reconciled_identity[:2] == ("existing-recovered-document", 7)
    assert reconciled_identity[:2] != provisional_identity[:2]
    App.closeDocument(identity_document.Name)

    # Save As keeps the logical document session. Refreshing the Store binding
    # must let the new file restore the same Agent run after the document closes.
    save_as_document = App.newDocument("SemaCADSaveAsIdentity", "Save As identity")
    controller._document_state[id(save_as_document)] = ("save-as-document", 3)
    first_save_path = test_root / "save-as-original.FCStd"
    save_as_document.saveAs(str(first_save_path))
    controller.document_saved(save_as_document)
    second_save_path = test_root / "save-as-final.FCStd"
    save_as_document.saveAs(str(second_save_path))
    controller.document_saved(save_as_document)
    second_stat = second_save_path.stat()
    assert store.find_document_instance(
        resource_id=f"{second_stat.st_dev}:{second_stat.st_ino}",
        source_digest=file_digest(second_save_path),
    ) == ("save-as-document", 3)
    App.closeDocument(save_as_document.Name)
    reopened_save_as = App.openDocument(str(second_save_path), True)
    assert controller._document_identity(reopened_save_as, store)[:2] == (
        "save-as-document",
        3,
    )
    App.closeDocument(reopened_save_as.Name)

    # A STALE_BASE failure means the local checkpoint no longer represents the
    # manifest's source document. A model revision cannot repair that boundary
    # mismatch, so the controller must stop locally without sending any CAD
    # details back to the provider.
    stale_task = "gui-stale-shadow-test"
    stale_plan = CandidatePlan(
        task_id=stale_task,
        summary="恢复文档的孔径修改",
        proposed_operations=(),
    )
    controller._plan_sources[stale_task] = PlanSession(
        document=document,
        snapshot=snapshot,
        provider_context=ProviderContext(
            task_id=stale_task,
            document_instance_id=document_id,
            base_revision=0,
            objects=(),
            bound_refs=(),
            capabilities=("L2:set_parameter",),
            disclosure_categories=("capability.schema",),
        ),
        original_prompt="把孔径改为 8 毫米",
    )
    stale_state = controller.agent.submit(
        "把孔径改为 8 毫米",
        "plan",
        "high",
        document_instance_id=document_id,
        base_revision=0,
        task_id=stale_task,
    )
    stale_state = controller.agent.accept_candidate(
        stale_plan,
        task_id=stale_task,
        generation=stale_state.generation,
        document_instance_id=document_id,
        base_revision=0,
        provider_revision=1,
    )
    stale_state = controller.agent.execute_plan(
        stale_task,
        stale_state.candidate_revision,
        stale_state.generation,
    )
    stale_state = controller.agent.begin_shadow(stale_task, harness_revision=0)
    controller._document_state[id(document)] = (document_id, 0)
    stale_requests = []
    controller.runtime_request = lambda method, params, on_success, on_failure: stale_requests.append(
        (method, params)
    )
    controller._shadow_failed(
        stale_task,
        stale_state.generation,
        document_id,
        0,
        document,
        stale_plan,
        SemaError(
            ErrorCode.STALE_BASE,
            "shadow checkpoint does not match manifest base",
        ),
        dock,
    )
    assert stale_requests == []
    assert controller.agent.state(stale_task).phase.value == "BLOCKED"
    assert controller._plan_sources[stale_task].revision_count == 0

    user_revision_task = "gui-user-revision-test"
    user_revision_plan = CandidatePlan(
        task_id=user_revision_task,
        summary="创建外径 80 mm 的六孔法兰",
        proposed_operations=(),
        clarification_questions=("是否沿 +Z 拉伸？",),
    )
    user_revision_context = ProviderContext(
        task_id=user_revision_task,
        document_instance_id=document_id,
        base_revision=0,
        objects=(),
        bound_refs=(),
        capabilities=("L2:create_body",),
        disclosure_categories=("capability.schema",),
    )
    controller._plan_sources[user_revision_task] = PlanSession(
        document=document,
        snapshot=snapshot,
        provider_context=user_revision_context,
        original_prompt="创建外径80毫米、厚10毫米、孔径6毫米的六孔法兰",
    )
    controller.agent.submit(
        "创建外径80毫米、厚10毫米、孔径6毫米的六孔法兰",
        "plan",
        "high",
        document_instance_id=document_id,
        base_revision=0,
        task_id=user_revision_task,
    )
    controller.agent.accept_candidate(
        user_revision_plan,
        task_id=user_revision_task,
        generation=0,
        document_instance_id=document_id,
        base_revision=0,
        provider_revision=1,
    )
    user_revision_requests = []
    controller.runtime_request = lambda method, params, on_success, on_failure: user_revision_requests.append(
        (method, params)
    )
    controller.revise_plan(
        user_revision_task,
        "确认 XY 平面并沿 +Z 拉伸",
        dock,
    )
    assert len(user_revision_requests) == 1
    assert user_revision_requests[0][0] == "provider.plan"
    user_revision_payload = json.loads(user_revision_requests[0][1]["prompt"])
    assert "外径80毫米" in user_revision_payload["originalRequest"]
    assert user_revision_payload["previousCandidatePlan"]["taskId"] == user_revision_task
    assert user_revision_payload["revision"] == {
        "kind": "user_feedback",
        "feedback": "确认 XY 平面并沿 +Z 拉伸",
    }
    assert "reasoning_content" not in user_revision_requests[0][1]["prompt"]
    controller.runtime_request = real_runtime_request
    from pivy import coin  # noqa: F401 - registers SWIG scenegraph wrappers

    view_root = gui_document.activeView().getSceneGraph()
    children_before = view_root.getNumChildren()

    controller._preview_ready(document, adapter, manifest, preview, dock)
    application.processEvents()
    assert controller._pending_preview is not None
    assert controller._preview_overlay is not None
    # The harness deliberately hides the whole FreeCAD main window above, so
    # QWidget.isVisible() must be false for every descendant. Verify that the
    # card itself is no longer explicitly hidden; it will render when the
    # parent dock is visible in the real application.
    assert not dock.plan_card.isHidden()
    assert view_root.getNumChildren() == children_before + 1
    assert dock.confirm_button.isEnabled()
    assert document.getObject("Body") is None
    assert file_digest(user_file) == original_digest

    controller.confirm_preview(dock)
    application.processEvents()
    body = document.getObject("Body")
    if body is None or body.Tip is not document.getObject("Pad"):
        failed_record = store.get_operation(manifest.idempotency_key)
        print(
            "GUI_COMMIT_DIAGNOSTIC="
            + repr(failed_record.result if failed_record is not None else None),
            flush=True,
        )
        timeline_messages = [
            label.text()
            for label in dock.timeline.findChildren(QtWidgets.QLabel)
            if label.text()
        ]
        print("GUI_TIMELINE_DIAGNOSTIC=" + repr(timeline_messages[-8:]), flush=True)
    assert body is not None and body.Tip is document.getObject("Pad")
    assert body.Tip.Shape.isValid() and len(body.Tip.Shape.Solids) == 1
    assert document.getObject("Sketch").FullyConstrained
    assert controller._pending_preview is None
    assert controller._preview_overlay is None
    assert view_root.getNumChildren() == children_before
    assert not dock.confirm_button.isEnabled()
    assert file_digest(user_file) == original_digest
    assert Path(document.FileName) == user_file
    record = store.get_operation(manifest.idempotency_key)
    assert record is not None and record.status == "committed"
    assert record.pre_checkpoint and Path(record.pre_checkpoint).is_file()
    assert record.post_checkpoint and Path(record.post_checkpoint).is_file()
    assert os.stat(record.pre_checkpoint).st_mode & 0o777 == 0o400
    assert os.stat(record.post_checkpoint).st_mode & 0o777 == 0o400

    # Crash recovery must open a new writable copy of the immutable pre-state;
    # neither the original FCStd nor its checkpoint may be overwritten.
    crash_checkpoint = store.checkpoint_root / document_id / "crash-pre.FCStd"
    document.saveCopy(str(crash_checkpoint))
    store.register_checkpoint(
        "gui-crash-pre",
        document_id,
        "gui-crash-operation",
        "pre",
        crash_checkpoint,
    )
    crash_key = "gui-crash-operation:gui-crash-manifest"
    store._connection.execute(
        """
        INSERT INTO operations(
            idempotency_key, document_instance_id, operation_id, manifest_hash,
            status, pre_checkpoint, started_at
        ) VALUES (?, ?, 'gui-crash-operation', 'gui-crash-manifest',
                  'committing', ?, 1)
        """,
        (crash_key, document_id, str(crash_checkpoint.resolve())),
    )
    original_get_item = QtWidgets.QInputDialog.getItem
    original_information = QtWidgets.QMessageBox.information
    original_critical = QtWidgets.QMessageBox.critical
    messages: list[tuple[str, str]] = []
    QtWidgets.QInputDialog.getItem = staticmethod(
        lambda parent, title, label, items, current, editable: (items[0], True)
    )
    QtWidgets.QMessageBox.information = staticmethod(
        lambda parent, title, message: messages.append((title, message))
    )
    QtWidgets.QMessageBox.critical = staticmethod(
        lambda parent, title, message: (_ for _ in ()).throw(
            AssertionError(f"unexpected recovery error: {title}: {message}")
        )
    )
    documents_before_recovery = set(App.listDocuments())
    try:
        controller.show_recovery_status()
    finally:
        QtWidgets.QInputDialog.getItem = original_get_item
        QtWidgets.QMessageBox.information = original_information
        QtWidgets.QMessageBox.critical = original_critical
    recovered_record = store.get_operation(crash_key)
    assert recovered_record is not None and recovered_record.status == "recovered"
    recovery_copy = Path(recovered_record.result["recoveryCopy"])
    assert recovery_copy.is_file()
    assert recovery_copy.parent == store.recovery_root.resolve()
    assert os.stat(recovery_copy).st_mode & 0o777 == 0o600
    assert os.stat(crash_checkpoint).st_mode & 0o777 == 0o400
    assert file_digest(user_file) == original_digest
    recovered_names = set(App.listDocuments()).difference(documents_before_recovery)
    assert len(recovered_names) == 1
    recovered_document = App.getDocument(recovered_names.pop())
    assert Path(recovered_document.FileName).resolve() == recovery_copy
    assert recovered_document.getObject("Body") is not None
    assert any(title == "已打开恢复副本" for title, _ in messages)
    App.closeDocument(recovered_document.Name)
    print("SEMACAD_GUI_COMMIT_FLOW_OK", flush=True)

    dock.close()
    controller.shutdown()
    App.closeDocument(document.Name)
    QtCore.QTimer.singleShot(0, application.quit)


def run_after_gui_startup() -> None:
    try:
        main()
    except Exception:
        traceback.print_exc()
        print("SEMACAD_GUI_COMMIT_FLOW_FAILED", flush=True)
        if App.ActiveDocument is not None:
            App.closeDocument(App.ActiveDocument.Name)
        application = QtWidgets.QApplication.instance()
        if application is not None:
            QtCore.QTimer.singleShot(0, application.quit)


QtCore.QTimer.singleShot(250, run_after_gui_startup)
