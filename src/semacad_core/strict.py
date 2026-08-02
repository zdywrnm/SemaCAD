from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Iterable

from .errors import ErrorCode, SemaError


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def require_mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} must be an object")
    if any(not isinstance(key, str) for key in value):
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} keys must be strings")
    return value


def reject_unknown(value: Mapping[str, Any], allowed: Iterable[str], name: str) -> None:
    unknown = set(value).difference(allowed)
    if unknown:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            f"{name} contains unknown fields",
            {"unknown": sorted(unknown)},
        )


def require_fields(value: Mapping[str, Any], required: Iterable[str], name: str) -> None:
    missing = set(required).difference(value)
    if missing:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            f"{name} is missing required fields",
            {"missing": sorted(missing)},
        )


def require_string(value: Any, name: str, *, nonempty: bool = True) -> str:
    if not isinstance(value, str) or (nonempty and not value):
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} must be a string")
    return value


def require_string_list(value: Any, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} must be an array of strings")
    return tuple(value)


def require_sha256(value: Any, name: str) -> str:
    result = require_string(value, name)
    if not SHA256_RE.fullmatch(result):
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} must be a lowercase SHA-256 hex string")
    return result
