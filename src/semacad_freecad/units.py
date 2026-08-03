from __future__ import annotations

import math
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from typing import Any

from semacad_core.canonical import normalize_decimal
from semacad_core.errors import ErrorCode, SemaError


DERIVED_FRACTIONAL_DIGITS = {
    "length": 12,
    "angle": 12,
    "area": 15,
    "volume": 18,
    "dimensionless": 12,
}


def derived_decimal(value: float | int | str | Decimal, dimension: str) -> str:
    digits = DERIVED_FRACTIONAL_DIGITS[dimension]
    quantum = Decimal(1).scaleb(-digits)
    decimal_value = Decimal(str(value))
    if not decimal_value.is_finite():
        raise ValueError("derived CAD measurement must be finite")
    with localcontext() as context:
        context.prec = max(50, abs(decimal_value.adjusted()) + digits + 10)
        rounded = decimal_value.quantize(quantum, rounding=ROUND_HALF_EVEN)
    return normalize_decimal(format(rounded, "f"))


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
        return {"dimension": dimension, "siValue": derived_decimal(converted.Value, dimension)}
    try:
        return {
            "dimension": "dimensionless",
            "siValue": derived_decimal(value.Value, "dimensionless"),
        }
    except Exception:
        return None


def millimetres_to_metres(value: float) -> str:
    return derived_decimal(Decimal(str(value)) / Decimal(1000), "length")


def square_millimetres_to_square_metres(value: float) -> str:
    return derived_decimal(Decimal(str(value)) / Decimal(1_000_000), "area")


def cubic_millimetres_to_cubic_metres(value: float) -> str:
    return derived_decimal(Decimal(str(value)) / Decimal(1_000_000_000), "volume")
