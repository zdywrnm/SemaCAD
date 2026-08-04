from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any, Callable, Mapping, TypeVar

import FreeCAD as App

from semacad_core.canonical import canonical_bytes
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.protocol import OperationManifest, PreviewBundle

from .adapter import FreeCADDocumentAdapter


_T = TypeVar("_T")


def _run_shadow_stage(
    stage: str,
    callback: Callable[[], _T],
    *,
    error_code: ErrorCode,
    message: str,
) -> _T:
    try:
        return callback()
    except SemaError:
        raise
    except Exception as error:
        # The model may produce a schema-valid operation sequence that FreeCAD
        # or OCCT rejects only while applying or recomputing it. That is a
        # candidate validation failure, not evidence that the isolated process
        # crashed. Preserve only a stable stage and exception class: raw
        # messages, paths and tracebacks must not cross the Worker boundary.
        raise SemaError(
            error_code,
            message,
            {"stage": stage, "exceptionType": type(error).__name__},
        ) from None


def _abort_safely(adapter: FreeCADDocumentAdapter) -> None:
    try:
        adapter.abort_transaction()
    except Exception:
        # The Worker is short lived and the Document is closed below. Cleanup
        # must not replace the original safe diagnostic with WORKER_CRASHED.
        pass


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
    doc = _run_shadow_stage(
        "open_checkpoint",
        lambda: App.openDocument(str(base_checkpoint)),
        error_code=ErrorCode.TRANSACTION_FAILED,
        message="Shadow transaction failed",
    )
    try:
        adapter = _run_shadow_stage(
            "adapter_init",
            lambda: FreeCADDocumentAdapter(
                doc,
                document_instance_id=manifest.document_instance_id,
                base_revision=manifest.base_revision,
                checkpoint_root=output_directory / "worker-checkpoints",
            ),
            error_code=ErrorCode.TRANSACTION_FAILED,
            message="Shadow transaction failed",
        )
        base_fingerprint = _run_shadow_stage(
            "base_fingerprint",
            lambda: adapter.base_fingerprint(manifest),
            error_code=ErrorCode.TRANSACTION_FAILED,
            message="Shadow transaction failed",
        )
        if base_fingerprint != manifest.base_fingerprint:
            raise SemaError(ErrorCode.STALE_BASE, "shadow checkpoint does not match manifest base")
        before_snapshot = _run_shadow_stage(
            "snapshot_before",
            adapter.snapshot,
            error_code=ErrorCode.TRANSACTION_FAILED,
            message="Shadow transaction failed",
        )
        before = {item.name: item.to_dict() for item in before_snapshot.objects}
        _run_shadow_stage(
            "begin_transaction",
            lambda: adapter.begin_transaction(f"semaCAD Shadow · {manifest.operation_id}"),
            error_code=ErrorCode.TRANSACTION_FAILED,
            message="Shadow transaction failed",
        )
        try:
            _run_shadow_stage(
                "apply_manifest",
                lambda: adapter.apply_manifest(manifest),
                error_code=ErrorCode.VALIDATION_FAILED,
                message="Shadow CAD evaluation rejected the manifest",
            )
            report = _run_shadow_stage(
                "validate_result",
                lambda: adapter.validate_result(manifest),
                error_code=ErrorCode.VALIDATION_FAILED,
                message="Shadow CAD evaluation rejected the manifest",
            )
        except Exception:
            _abort_safely(adapter)
            raise
        if not report.valid:
            _abort_safely(adapter)
            raise SemaError(
                ErrorCode.VALIDATION_FAILED,
                "shadow validation failed",
                {"checks": dict(report.checks), "diagnostics": list(report.diagnostics)},
            )
        _run_shadow_stage(
            "commit_transaction",
            adapter.commit_transaction,
            error_code=ErrorCode.TRANSACTION_FAILED,
            message="Shadow transaction failed",
        )
        after_snapshot = _run_shadow_stage(
            "snapshot_after",
            adapter.snapshot,
            error_code=ErrorCode.TRANSACTION_FAILED,
            message="Shadow transaction failed",
        )
        after = {item.name: item.to_dict() for item in after_snapshot.objects}
        feature_diff, parameter_diff = _diff_objects(before, after)
        preview_path = output_directory / f"{manifest.operation_id}-preview.FCStd"
        _run_shadow_stage(
            "save_preview",
            lambda: doc.saveCopy(str(preview_path)),
            error_code=ErrorCode.TRANSACTION_FAILED,
            message="Shadow transaction failed",
        )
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
        try:
            App.closeDocument(doc.Name)
        except Exception:
            # The release Worker exits immediately after one request. A close
            # failure must not mask the actual validation result or disclose a
            # raw FreeCAD exception.
            pass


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
    stage = "read_request"
    unexpected_code = ErrorCode.INVALID_SCHEMA
    unexpected_message = "Shadow request is invalid"
    try:
        raw = json.loads(_read_fd(request_fd, 4 * 1024 * 1024).decode("utf-8"))
        allowed = {"schemaVersion", "requestId", "manifest"}
        if not isinstance(raw, dict) or set(raw) != allowed or raw["schemaVersion"] != "semacad.shadow.v1":
            raise SemaError(ErrorCode.INVALID_SCHEMA, "invalid shadow request")
        stage = "parse_manifest"
        manifest = OperationManifest.from_dict(raw["manifest"])
        unexpected_code = ErrorCode.TRANSACTION_FAILED
        unexpected_message = "Shadow transaction failed"
        with tempfile.TemporaryDirectory(prefix="semacad-shadow-worker-") as directory:
            worker_root = Path(directory)
            base_path = worker_root / "base.FCStd"
            stage = "copy_checkpoint"
            _copy_fd_to_path(base_fd, base_path)
            stage = "run_simulation"
            bundle = simulate(base_path, manifest, worker_root / "output")
            if bundle.preview_artifact is None:
                raise SemaError(ErrorCode.TRANSACTION_FAILED, "Shadow preview artifact is missing")
            stage = "copy_preview"
            _copy_path_to_fd(Path(bundle.preview_artifact), preview_fd)
            stage = "serialize_preview"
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
    except Exception as error:
        # A Python exception that the Worker can catch and encode is not a
        # process crash. Classify request decoding as invalid input and all
        # later protocol/file plumbing as a transaction failure. The parent
        # Runner alone reports WORKER_CRASHED when the process truly exits
        # without a response.
        response = {
            "schemaVersion": "semacad.shadow.v1",
            "requestId": raw.get("requestId") if isinstance(raw, dict) else None,
            "ok": False,
            "error": {
                "code": unexpected_code.value,
                "message": unexpected_message,
                "details": {
                    "stage": stage,
                    "exceptionType": type(error).__name__,
                },
            },
        }
        exit_code = 2
    payload = canonical_bytes(response)
    view = memoryview(payload)
    while view:
        written = os.write(response_fd, view)
        view = view[written:]
    return exit_code
