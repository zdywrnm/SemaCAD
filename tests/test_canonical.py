from __future__ import annotations

import unittest

from semacad_core.canonical import canonical_bytes, canonical_hash, normalize_quantity
from semacad_core.errors import ErrorCode, SemaError
from semacad_freecad.units import millimetres_to_metres


class CanonicalTests(unittest.TestCase):
    def test_dictionary_order_does_not_change_hash(self) -> None:
        left = {"b": ["2", "1"], "a": {"value": "0.01"}}
        right = {"a": {"value": "0.01"}, "b": ["2", "1"]}
        self.assertEqual(canonical_hash(left), canonical_hash(right))
        self.assertEqual(canonical_bytes(left), canonical_bytes(right))

    def test_binary_float_is_rejected(self) -> None:
        with self.assertRaises(SemaError) as caught:
            canonical_hash({"length": 0.1})
        self.assertEqual(caught.exception.code, ErrorCode.INVALID_SCHEMA)

    def test_quantity_uses_si_decimal_string(self) -> None:
        self.assertEqual(
            normalize_quantity("0.0100", "length"),
            {"dimension": "length", "siValue": "0.01"},
        )

    def test_freecad_derived_geometry_noise_is_quantized_in_si(self) -> None:
        self.assertEqual(
            millimetres_to_metres(10.000000000000007),
            millimetres_to_metres(10.000000000000005),
        )
        self.assertEqual(millimetres_to_metres(10.000000000000007), "0.01")


if __name__ == "__main__":
    unittest.main()
