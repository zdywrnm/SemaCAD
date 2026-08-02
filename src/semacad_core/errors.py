from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Mapping


class ErrorCode(StrEnum):
    INVALID_SCHEMA = "INVALID_SCHEMA"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    AMBIGUOUS_REF = "AMBIGUOUS_REF"
    REF_NOT_FOUND = "REF_NOT_FOUND"
    STALE_BASE = "STALE_BASE"
    UNSUPPORTED_OBJECT = "UNSUPPORTED_OBJECT"
    UNSUPPORTED_OPERATION = "UNSUPPORTED_OPERATION"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    SHADOW_MISMATCH = "SHADOW_MISMATCH"
    WORKER_TIMEOUT = "WORKER_TIMEOUT"
    WORKER_CRASHED = "WORKER_CRASHED"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
    APPROVAL_REUSED = "APPROVAL_REUSED"
    APPROVAL_MISMATCH = "APPROVAL_MISMATCH"
    VERSION_MISMATCH = "VERSION_MISMATCH"
    TRANSACTION_FAILED = "TRANSACTION_FAILED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"


@dataclass(slots=True)
class SemaError(Exception):
    code: ErrorCode
    message: str
    details: Mapping[str, Any] | None = None

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"code": self.code.value, "message": self.message}
        if self.details:
            result["details"] = dict(self.details)
        return result
