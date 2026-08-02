from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any, Mapping

import FreeCAD as App

from semacad_core.canonical import canonical_bytes
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.protocol import OperationManifest, PreviewBundle

from .adapter import FreeCADDocumentAdapter


def _diff_objects(
    before: Mapping[str, Mapping[str, Any]],
    after: Mapping[str, Mapping[str, Any]],
) -> tuple[tuple[Mapping[str, Any], ...], tuple[Mapping[str, Any], ...]]:
    feature_diff: list[Mapping[str, Any]] = []
    parameter_diff: list[Mapping[str, Any]] = []
    for name in sorted(set(before).union(after)):
        if name not in before:
            feature_diff.append({"change": "added", "name": name, "typeId": after[name]["typeId"]})
            continue
        if name not in after:
            feature_diff.append({"change": "removed", "name": name, "typeId": before[name]["typeId"]})
            continue
        before_properties = before[name].get("properties", {})
        after_properties = after[name].get("properties", {})
        for prop in sorted(set(before_properties).union(after_properties)):
            if before_properties.get(prop) != after_properties.get(prop):
                parameter_diff.append(
                    {
                        "after": after_properties.get(prop),
                        "before": before_properties.get(prop),
                        "object": name,
                        "property": prop,
                    }
                )
    return tuple(feature_diff), tuple(parameter_diff)


def simulate(
    base_checkpoint: Path,
    manifest: OperationManifest,
    output_directory: Path,
) -> PreviewBundle:
    if not base_checkpoint.is_file():
        raise SemaError(ErrorCode.REF_NOT_FOUND, "shadow base checkpoint is missing")
    output_directory.mkdir(parents=True, exist_ok=True)
    doc = App.openDocument(str(base_checkpoint))
    try:
        adapter = FreeCADDocumentAdapter(
            doc,
            document_instance_id=manifest.document_instance_id,
            base_revision=manifest.base_revision,
            checkpoint_root=output_directory / "worker-checkpoints",
        )
        if adapter.base_fingerprint(manifest) != manifest.base_fingerprint:
            raise SemaError(ErrorCode.STALE_BASE, "shadow checkpoint does not match manifest base")
        before = {item.name: item.to_dict() for item in adapter.snapshot().objects}
        adapter.begin_transaction(f"semaCAD Shadow · {manifest.operation_id}")
        adapter.apply_manifest(manifest)
        report = adapter.validate_result(manifest)
        if not report.valid:
            adapter.abort_transaction()
            raise SemaError(
                ErrorCode.VALIDATION_FAILED,
                "shadow validation failed",
                {"checks": dict(report.checks), "diagnostics": list(report.diagnostics)},
            )
        adapter.commit_transaction()
        after = {item.name: item.to_dict() for item in adapter.snapshot().objects}
        feature_diff, parameter_diff = _diff_objects(before, after)
        preview_path = output_directory / f"{manifest.operation_id}-preview.FCStd"
        doc.saveCopy(str(preview_path))
        if not preview_path.is_file():
            raise SemaError(ErrorCode.TRANSACTION_FAILED, "failed to save shadow preview")
        return PreviewBundle(
            operation_id=manifest.operation_id,
            manifest_hash=manifest.manifest_hash,
            base_fingerprint=manifest.base_fingerprint,
            preview_result_fingerprint=report.result_fingerprint,
            feature_diff=feature_diff,
            parameter_diff=parameter_diff,
            diagnostics=report.diagnostics,
            postconditions=tuple(
                {"check": name, "passed": passed} for name, passed in sorted(report.checks.items())
            ),
            preview_artifact=str(preview_path),
        )
    finally:
        App.closeDocument(doc.Name)


def run_request(request_path: Path, response_path: Path) -> int:
    try:
        raw = json.loads(request_path.read_text(encoding="utf-8"))
        allowed = {"schemaVersion", "requestId", "baseCheckpoint", "outputDirectory", "manifest"}
        if not isinstance(raw, dict) or set(raw) != allowed or raw["schemaVersion"] != "semacad.shadow.v1":
            raise SemaError(ErrorCode.INVALID_SCHEMA, "invalid shadow request")
        manifest = OperationManifest.from_dict(raw["manifest"])
        bundle = simulate(Path(raw["baseCheckpoint"]), manifest, Path(raw["outputDirectory"]))
        response = {
            "schemaVersion": "semacad.shadow.v1",
            "requestId": raw["requestId"],
            "ok": True,
            "preview": bundle.to_dict(),
        }
        exit_code = 0
    except SemaError as error:
        response = {
            "schemaVersion": "semacad.shadow.v1",
            "requestId": raw.get("requestId") if isinstance(locals().get("raw"), dict) else None,
            "ok": False,
            "error": error.to_dict(),
        }
        exit_code = 2
    response_path.write_bytes(canonical_bytes(response))
    return exit_code


def _read_fd(fd: int, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = os.read(fd, min(1024 * 1024, limit + 1 - total))
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        total += len(chunk)
        if total > limit:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Shadow request exceeds size limit")


def _copy_fd_to_path(source_fd: int, destination: Path) -> None:
    with destination.open("wb") as stream:
        while True:
            chunk = os.read(source_fd, 1024 * 1024)
            if not chunk:
                break
            stream.write(chunk)


def _copy_path_to_fd(source: Path, destination_fd: int) -> None:
    with source.open("rb") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            view = memoryview(chunk)
            while view:
                written = os.write(destination_fd, view)
                view = view[written:]


def run_fd_request(request_fd: int, base_fd: int, preview_fd: int, response_fd: int) -> int:
    raw: Any = None
    try:
        raw = json.loads(_read_fd(request_fd, 4 * 1024 * 1024).decode("utf-8"))
        allowed = {"schemaVersion", "requestId", "manifest"}
        if not isinstance(raw, dict) or set(raw) != allowed or raw["schemaVersion"] != "semacad.shadow.v1":
            raise SemaError(ErrorCode.INVALID_SCHEMA, "invalid shadow request")
        manifest = OperationManifest.from_dict(raw["manifest"])
        with tempfile.TemporaryDirectory(prefix="semacad-shadow-worker-") as directory:
            worker_root = Path(directory)
            base_path = worker_root / "base.FCStd"
            _copy_fd_to_path(base_fd, base_path)
            bundle = simulate(base_path, manifest, worker_root / "output")
            if bundle.preview_artifact is None:
                raise SemaError(ErrorCode.TRANSACTION_FAILED, "Shadow preview artifact is missing")
            _copy_path_to_fd(Path(bundle.preview_artifact), preview_fd)
            preview = bundle.to_dict()
            preview.pop("previewArtifact", None)
        response = {
            "schemaVersion": "semacad.shadow.v1",
            "requestId": raw["requestId"],
            "ok": True,
            "preview": preview,
        }
        exit_code = 0
    except SemaError as error:
        response = {
            "schemaVersion": "semacad.shadow.v1",
            "requestId": raw.get("requestId") if isinstance(raw, dict) else None,
            "ok": False,
            "error": error.to_dict(),
        }
        exit_code = 2
    except Exception:
        response = {
            "schemaVersion": "semacad.shadow.v1",
            "requestId": raw.get("requestId") if isinstance(raw, dict) else None,
            "ok": False,
            "error": {
                "code": ErrorCode.WORKER_CRASHED.value,
                "message": "Shadow Worker failed",
            },
        }
        exit_code = 3
    payload = canonical_bytes(response)
    view = memoryview(payload)
    while view:
        written = os.write(response_fd, view)
        view = view[written:]
    return exit_code
