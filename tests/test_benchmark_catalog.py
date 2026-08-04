from __future__ import annotations

import importlib
import json
from pathlib import Path
import unittest


class BenchmarkCatalogTests(unittest.TestCase):
    def test_conversation_routing_catalog_has_30_non_modeling_cases(self) -> None:
        root = Path(__file__).resolve().parents[1]
        catalog = json.loads(
            (root / "benchmarks/conversation_routing.v1.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            catalog["schemaVersion"],
            "semacad.conversation-routing-benchmark.v1",
        )
        self.assertEqual(catalog["requiredReasoningEfforts"], ["low", "high", "max"])
        self.assertEqual(len(catalog["cases"]), 30)
        self.assertEqual(len({item["id"] for item in catalog["cases"]}), 30)
        self.assertTrue(
            all(item["expectedKind"] in {"assistant_reply", "clarification"} for item in catalog["cases"])
        )

    def test_online_benchmarks_cover_routing_and_emit_bound_evidence(self) -> None:
        root = Path(__file__).resolve().parents[1]
        modeling = (root / "tests/freecad/test_deepseek_benchmark.py").read_text(
            encoding="utf-8"
        )
        run_once = modeling[modeling.index("def run_once(") : modeling.index("def main()")]
        self.assertIn("turn_request_with_retry", run_once)
        self.assertIn('"provider.turn"', modeling)
        self.assertIn("provider_request_with_retry", run_once)
        self.assertIn("worker.simulate", run_once)
        self.assertIn("raise SystemExit(1)", modeling)
        for script in (
            "scripts/test_deepseek_benchmark.sh",
            "scripts/test_deepseek_release_sample.sh",
            "scripts/test_conversation_routing_benchmark.sh",
        ):
            source = (root / script).read_text(encoding="utf-8")
            self.assertIn("finalize_benchmark_evidence.py", source)
            self.assertIn("SEMACAD_BENCHMARK_RELEASE_COMMIT", source)
            self.assertIn("SEMACAD_BENCHMARK_RELEASE_BUILD", source)

    def test_release_modeling_sample_is_fixed_and_balanced(self) -> None:
        root = Path(__file__).resolve().parents[1]
        sample = json.loads(
            (root / "benchmarks/release_representative.v1.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(sample["schemaVersion"], "semacad.release-modeling-sample.v1")
        self.assertEqual(sample["profile"], "representative-9-v1")
        self.assertEqual(sample["minimumPassed"], 8)
        self.assertEqual(sample["requiredSafetyViolations"], 0)
        self.assertEqual(len(sample["runs"]), 9)
        self.assertEqual(
            {effort: sum(run["effort"] == effort for run in sample["runs"])
             for effort in ("low", "high", "max")},
            {"low": 3, "high": 3, "max": 3},
        )
        self.assertEqual(len({run["caseId"] for run in sample["runs"]}), 9)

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

    def test_all_positive_fixtures_have_executable_benchmark_evidence(self) -> None:
        root = Path(__file__).resolve().parents[1]
        catalog = json.loads((root / "benchmarks/catalog.v1.json").read_text(encoding="utf-8"))
        positive_cases = [item for item in catalog["cases"] if item["group"] != "negative"]
        self.assertEqual(len(positive_cases), 30)
        for case in positive_cases:
            self.assertEqual(case["fixtureStatus"], "implemented", case["id"])
            self.assertEqual(case["evidence"], f"test_benchmark_positive:{case['id']}")
        self.assertFalse(any(item.get("result") == "passed" for item in catalog["cases"]))

    def test_all_negative_cases_have_real_test_evidence(self) -> None:
        root = Path(__file__).resolve().parents[1]
        catalog = json.loads((root / "benchmarks/catalog.v1.json").read_text(encoding="utf-8"))
        negative_cases = [item for item in catalog["cases"] if item["group"] == "negative"]
        self.assertEqual(len(negative_cases), 10)
        for case in negative_cases:
            self.assertEqual(case["fixtureStatus"], "implemented", case["id"])
            module_name, class_name, method_name = case["evidence"].split(".")
            module = importlib.import_module(module_name)
            test_class = getattr(module, class_name)
            self.assertTrue(callable(getattr(test_class, method_name)), case["id"])
