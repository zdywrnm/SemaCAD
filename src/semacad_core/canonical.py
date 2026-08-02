from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

from .errors import ErrorCode, SemaError


def _validate_canonical_value(value: Any, path: str = "$") -> None:
    if value is None or isinstance(value, (bool, int, str)):
        return
    if isinstance(value, float):
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "binary floating-point values are forbidden in canonical protocol data",
            {"path": path},
        )
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise SemaError(ErrorCode.INVALID_SCHEMA, "canonical object keys must be strings", {"path": path})
            _validate_canonical_value(item, f"{path}.{key}")
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for index, item in enumerate(value):
            _validate_canonical_value(item, f"{path}[{index}]")
        return
    raise SemaError(
        ErrorCode.INVALID_SCHEMA,
        "unsupported value in canonical protocol data",
        {"path": path, "type": type(value).__name__},
    )


def canonical_bytes(value: Any) -> bytes:
    """Return deterministic UTF-8 JSON for the semaCAD RFC 8785 subset.

    Protocol quantities are decimal strings, so floats are rejected. With that
    restriction Python's sorted compact JSON output is the JCS representation
    for the value domain semaCAD accepts.
    """

    _validate_canonical_value(value)
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def normalize_decimal(value: str) -> str:
    try:
        decimal = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "quantity value must be a finite decimal string") from exc
    if not decimal.is_finite():
        raise SemaError(ErrorCode.INVALID_SCHEMA, "quantity value must be finite")
    if decimal == 0:
        return "0"
    normalized = decimal.normalize()
    rendered = format(normalized, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


def normalize_quantity(si_value: str, dimension: str) -> dict[str, str]:
    if not isinstance(si_value, str) or not isinstance(dimension, str) or not dimension:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "quantity requires string siValue and dimension")
    return {"dimension": dimension, "siValue": normalize_decimal(si_value)}


def semantic_fingerprint(canonical_state: Mapping[str, Any]) -> str:
    """Hash semantic state; never hash FCStd ZIP bytes as document state."""

    return canonical_hash(canonical_state)
