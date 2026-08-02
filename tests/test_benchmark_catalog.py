from __future__ import annotations

import json
from pathlib import Path
import unittest


class BenchmarkCatalogTests(unittest.TestCase):
    def test_v1_catalog_has_exact_acceptance_shape(self) -> None:
        root = Path(__file__).resolve().parents[1]
        catalog = json.loads((root / "benchmarks/catalog.v1.json").read_text(encoding="utf-8"))
        cases = catalog["cases"]
        self.assertEqual(len(cases), 40)
        self.assertEqual(catalog["positiveRuns"], 3)
        self.assertEqual(sum(item["group"] == "existing_fcstd" for item in cases), 20)
        self.assertEqual(sum(item["group"] == "new_part" for item in cases), 10)
        self.assertEqual(sum(item["group"] == "negative" for item in cases), 10)
        self.assertEqual(len({item["id"] for item in cases}), 40)

    def test_catalog_does_not_claim_planned_fixtures_passed(self) -> None:
        root = Path(__file__).resolve().parents[1]
        catalog = json.loads((root / "benchmarks/catalog.v1.json").read_text(encoding="utf-8"))
        self.assertTrue(any(item["fixtureStatus"] == "planned" for item in catalog["cases"]))
        self.assertFalse(any(item.get("result") == "passed" for item in catalog["cases"]))
