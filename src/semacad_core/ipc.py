from __future__ import annotations

import json
import socket
import struct
from typing import Any, Mapping

from .canonical import canonical_bytes
from .errors import ErrorCode, SemaError
from .protocol import SCHEMA_VERSION
from .strict import reject_unknown, require_fields, require_mapping, require_string


MAX_FRAME_BYTES = 4 * 1024 * 1024


def encode_frame(value: Mapping[str, Any]) -> bytes:
    payload = canonical_bytes(dict(value))
    if len(payload) > MAX_FRAME_BYTES:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "IPC frame exceeds size limit")
    return struct.pack(">I", len(payload)) + payload


def _read_exact(connection: socket.socket, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining:
        chunk = connection.recv(remaining)
        if not chunk:
            raise EOFError("IPC connection closed during frame")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def receive_frame(connection: socket.socket) -> dict[str, Any]:
    length = struct.unpack(">I", _read_exact(connection, 4))[0]
    if length == 0 or length > MAX_FRAME_BYTES:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "invalid IPC frame length")
    try:
        value = json.loads(_read_exact(connection, length).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "invalid IPC JSON") from error
    return dict(require_mapping(value, "IPC frame"))


def send_frame(connection: socket.socket, value: Mapping[str, Any]) -> None:
    connection.sendall(encode_frame(value))


def validate_request(raw: Mapping[str, Any], expected_session_key: str) -> dict[str, Any]:
    value = require_mapping(raw, "IPC request")
    allowed = {"schemaVersion", "requestId", "sessionKey", "method", "params"}
    reject_unknown(value, allowed, "IPC request")
    require_fields(value, allowed, "IPC request")
    if value["schemaVersion"] != SCHEMA_VERSION:
        raise SemaError(ErrorCode.VERSION_MISMATCH, "IPC schema version mismatch")
    if require_string(value["sessionKey"], "IPC request.sessionKey") != expected_session_key:
        raise SemaError(ErrorCode.PERMISSION_DENIED, "invalid IPC session key")
    return {
        "schemaVersion": SCHEMA_VERSION,
        "requestId": require_string(value["requestId"], "IPC request.requestId"),
        "method": require_string(value["method"], "IPC request.method"),
        "params": dict(require_mapping(value["params"], "IPC request.params")),
    }


def response_ok(request_id: str, result: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "requestId": request_id,
        "ok": True,
        "result": dict(result),
    }


def response_error(request_id: str, error: Exception) -> dict[str, Any]:
    if isinstance(error, SemaError):
        code = error.code.value
        message = str(error)
    else:
        code = "internal_error"
        message = "Agent Runtime failed"
    return {
        "schemaVersion": SCHEMA_VERSION,
        "requestId": request_id,
        "ok": False,
        "error": {"code": code, "message": message},
    }
