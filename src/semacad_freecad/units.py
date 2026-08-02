from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

from semacad_core.canonical import normalize_decimal
from semacad_core.errors import ErrorCode, SemaError


def _decimal_string(value: float | int | str | Decimal) -> str:
    return normalize_decimal(format(Decimal(str(value)), "f"))


def quantity_to_freecad_number(raw: Any) -> float:
    if not isinstance(raw, dict) or set(raw) != {"dimension", "siValue"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "expected canonical quantity")
    value = Decimal(raw["siValue"])
    dimension = raw["dimension"]
    if dimension == "length":
        return float(value * Decimal(1000))
    if dimension == "angle":
        return float(value * Decimal(str(180 / math.pi)))
    if dimension == "dimensionless":
        return float(value)
    raise SemaError(ErrorCode.INVALID_SCHEMA, f"unsupported operation quantity dimension: {dimension}")


def freecad_quantity_to_protocol(value: Any) -> dict[str, str] | None:
    conversions = (
        ("length", "m"),
        ("angle", "rad"),
        ("area", "m^2"),
        ("volume", "m^3"),
    )
    for dimension, unit in conversions:
        try:
            converted = value.getValueAs(unit)
        except Exception:
            continue
        return {"dimension": dimension, "siValue": _decimal_string(converted.Value)}
    try:
        return {"dimension": "dimensionless", "siValue": _decimal_string(value.Value)}
    except Exception:
        return None


def millimetres_to_metres(value: float) -> str:
    return _decimal_string(Decimal(str(value)) / Decimal(1000))


def square_millimetres_to_square_metres(value: float) -> str:
    return _decimal_string(Decimal(str(value)) / Decimal(1_000_000))


def cubic_millimetres_to_cubic_metres(value: float) -> str:
    return _decimal_string(Decimal(str(value)) / Decimal(1_000_000_000))
