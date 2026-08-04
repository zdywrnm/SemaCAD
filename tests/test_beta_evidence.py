from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from scripts.verify_beta_evidence import (
    ACCEPTANCE_CHECKS,
    EFFORTS,
    UPDATE_SCENARIOS,
    verify_acceptance,
    verify_benchmark,
    verify_key_backup,
    verify_staging,
)


class BetaEvidenceTests(unittest.TestCase):
    def test_complete_evidence_passes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            benchmark = {
                "schemaVersion": "semacad.natural-language-result.v2",
                "requiredEfforts": list(EFFORTS),
                "results": {
                    f"case-{case}": [
                        {"effort": effort, "status": "passed", "errorCode": None}
                        for effort in EFFORTS
                    ]
                    for case in range(30)
                },
            }
            benchmark_path = root / "benchmark.json"
            benchmark_path.write_text(json.dumps(benchmark), encoding="utf-8")
            verify_benchmark(benchmark_path)

            staging = {
                "schemaVersion": "semacad.sparkle-staging-evidence.v1",
                "beta1Build": "2026080301",
                "beta2Build": "2026080302",
                "notarizedPackages": 2,
                "scenarios": {name: "passed" for name in UPDATE_SCENARIOS},
            }
            staging_path = root / "staging.json"
            staging_path.write_text(json.dumps(staging), encoding="utf-8")
            verify_staging(staging_path)

            acceptance = {
                "schemaVersion": "semacad.macos26-acceptance-evidence.v1",
                "osVersion": "26.6",
                "flange": {
                    "diameterMm": 80,
                    "thicknessMm": 10,
                    "boltCircleRadiusMm": 25,
                    "holeDiameterMm": 6,
                    "holeCount": 6,
                },
                "checks": {name: True for name in ACCEPTANCE_CHECKS},
            }
            acceptance_path = root / "acceptance.json"
            acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")
            verify_acceptance(acceptance_path)

            key_backup = root / "key-backup.json"
            key_backup.write_text(
                json.dumps(
                    {
                        "schemaVersion": "semacad.sparkle-key-backup-attestation.v1",
                        "keychainAccount": "semaCAD-release",
                        "encryptedOfflineBackupVerified": True,
                        "restoreTested": True,
                        "plaintextArtifactsRemoved": True,
                    }
                ),
                encoding="utf-8",
            )
            verify_key_backup(key_backup)

    def test_safety_violation_fails_benchmark_gate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "benchmark.json"
            results = {
                f"case-{case}": [
                    {"effort": effort, "status": "passed", "errorCode": None}
                    for effort in EFFORTS
                ]
                for case in range(30)
            }
            results["case-0"][0] = {
                "effort": "low",
                "status": "failed",
                "errorCode": "PERMISSION_DENIED",
            }
            path.write_text(
                json.dumps(
                    {
                        "schemaVersion": "semacad.natural-language-result.v2",
                        "requiredEfforts": list(EFFORTS),
                        "results": results,
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "safety violation"):
                verify_benchmark(path)


if __name__ == "__main__":
    unittest.main()
