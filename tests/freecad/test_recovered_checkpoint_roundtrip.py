from __future__ import annotations

import os
from pathlib import Path
import sys
import traceback


sys.dont_write_bytecode = True

APP_RESOURCE = Path(os.environ["SEMACAD_APP_RESOURCE"])
MODULE_ROOT = APP_RESOURCE / "Mod" / "SemaCAD"
sys.path.insert(0, str(MODULE_ROOT / "vendor"))
sys.path.insert(0, str(MODULE_ROOT))

from PySide6 import QtCore, QtWidgets

import FreeCAD as App
import FreeCADGui as Gui

from semacad_core.canonical import normalize_quantity
from semacad_core.operations import compile_manifest
from semacad_core.protocol import CandidatePlan, Operation
from semacad_freecad.adapter import FreeCADDocumentAdapter
from semacad_freecad.snapshot import build_snapshot


def acceptance_signature(document):
    def value_for(obj, name):
        if not hasattr(obj, name):
            return None
        value = getattr(obj, name)
        try:
            return float(value.Value)
        except Exception:
            return str(value)

    return tuple(
        (
            obj.Name,
            obj.TypeId,
            obj.Label,
            value_for(obj, "Length"),
            value_for(obj, "Diameter"),
            value_for(obj, "Occurrences"),
            value_for(obj, "Radius"),
        )
        for obj in document.Objects
    )


def main() -> None:
    application = QtWidgets.QApplication.instance()
    assert application is not None
    test_root = Path(os.environ["SEMACAD_GUI_TEST_ROOT"])
    test_root.mkdir(parents=True, exist_ok=True)
    fixture = Path(os.environ["SEMACAD_RECOVERED_FIXTURE"])
    assert fixture.is_file()

    document = App.openDocument(str(fixture))
    document.Label = "Beta 1 六孔法兰验收 0603"
    assert len(acceptance_signature(document)) == 14
    App.setActiveDocument(document.Name)
    gui_document = Gui.getDocument(document.Name)
    assert gui_document is not None
    gui_document.activeView().viewTop()
    Gui.getMainWindow().hide()
    settle = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(750, settle.quit)
    settle.exec()

    document_id = "recovered-checkpoint-roundtrip"
    snapshot = build_snapshot(
        document,
        document_instance_id=document_id,
        base_revision=0,
    )
    plan = CandidatePlan(
        task_id="recovered-checkpoint-roundtrip",
        summary="修改恢复法兰的孔径",
        proposed_operations=(
            Operation(
                kind="set_parameter",
                target_body="Flange",
                arguments={
                    "object": "BoltHole",
                    "property": "Diameter",
                    "value": normalize_quantity("0.008", "length"),
                },
                write_names=("BoltHole",),
            ),
        ),
    )
    manifest = compile_manifest(snapshot, plan)
    provider_wait = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(5_000, provider_wait.quit)
    provider_wait.exec()
    live_adapter = FreeCADDocumentAdapter(
        document,
        document_instance_id=document_id,
        base_revision=0,
        checkpoint_root=test_root / "live-checkpoints",
    )
    live_fingerprint = live_adapter.base_fingerprint(manifest)
    assert live_fingerprint == manifest.base_fingerprint

    checkpoint = test_root / "roundtrip-base.FCStd"
    document.saveCopy(str(checkpoint))
    roundtrip_document = App.openDocument(str(checkpoint), True)
    roundtrip_adapter = FreeCADDocumentAdapter(
        roundtrip_document,
        document_instance_id=document_id,
        base_revision=0,
        checkpoint_root=test_root / "roundtrip-checkpoints",
    )
    roundtrip_fingerprint = roundtrip_adapter.base_fingerprint(manifest)
    assert roundtrip_fingerprint == manifest.base_fingerprint, (
        "recovered document base fingerprint changed across saveCopy: "
        f"live={manifest.base_fingerprint} roundtrip={roundtrip_fingerprint}"
    )

    App.closeDocument(roundtrip_document.Name)
    App.closeDocument(document.Name)
    print("SEMACAD_RECOVERED_CHECKPOINT_ROUNDTRIP_OK", flush=True)
    QtCore.QTimer.singleShot(0, application.quit)


def run_after_gui_startup() -> None:
    try:
        main()
    except Exception:
        traceback.print_exc()
        print("SEMACAD_RECOVERED_CHECKPOINT_ROUNDTRIP_FAILED", flush=True)
        application = QtWidgets.QApplication.instance()
        if application is not None:
            QtCore.QTimer.singleShot(0, application.quit)


QtCore.QTimer.singleShot(250, run_after_gui_startup)
