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
    verify_conversation_benchmark,
    verify_key_backup,
    verify_staging,
)


class BetaEvidenceTests(unittest.TestCase):
    def test_complete_evidence_passes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binding = {
                "releaseCommit": "a" * 40,
                "releaseBuild": "2026080303",
                "testLogSha256": "b" * 64,
            }
            benchmark = {
                **binding,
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

            conversation = {
                **binding,
                "schemaVersion": "semacad.conversation-routing-result.v1",
                "requiredEfforts": list(EFFORTS),
                "results": {
                    f"case-{case}": [
                        {
                            "effort": effort,
                            "status": "passed",
                            "resultKind": "assistant_reply",
                            "errorCode": None,
                        }
                        for effort in EFFORTS
                    ]
                    for case in range(30)
                },
            }
            conversation_path = root / "conversation.json"
            conversation_path.write_text(json.dumps(conversation), encoding="utf-8")
            verify_conversation_benchmark(conversation_path)

            staging = {
                **binding,
                "schemaVersion": "semacad.sparkle-staging-evidence.v1",
                "beta1Build": "2026080301",
                "beta2Build": "2026080302",
                "notarizedPackages": 2,
                "teamId": "ABCDE12345",
                "beta1Artifact": {
                    "build": "2026080301",
                    "dmgBytes": 123,
                    "dmgSha256": "c" * 64,
                    "notarySubmissionId": "notary-beta-1",
                    "stapled": True,
                    "gatekeeperAccepted": True,
                    "testLogSha256": "d" * 64,
                },
                "beta2Artifact": {
                    "build": "2026080302",
                    "dmgBytes": 124,
                    "dmgSha256": "e" * 64,
                    "notarySubmissionId": "notary-beta-2",
                    "stapled": True,
                    "gatekeeperAccepted": True,
                    "testLogSha256": "f" * 64,
                },
                "scenarios": {name: "passed" for name in UPDATE_SCENARIOS},
            }
            staging_path = root / "staging.json"
            staging_path.write_text(json.dumps(staging), encoding="utf-8")
            verify_staging(staging_path)

            acceptance = {
                **binding,
                "schemaVersion": "semacad.macos26-acceptance-evidence.v1",
                "osVersion": "26.6",
                "flange": {
                    "diameterMm": 80,
                    "thicknessMm": 10,
                    "boltCircleRadiusMm": 25,
                    "holeDiameterMm": 6,
                    "holeCount": 6,
                },
                "modifiedFlange": {
                    "holeDiameterMm": 8,
                    "holeCount": 8,
                    "outerFilletMm": 2,
                },
                "artifact": {
                    "dmgBytes": 456,
                    "dmgSha256": "1" * 64,
                    "stapled": True,
                    "gatekeeperAccepted": True,
                },
                "checks": {name: True for name in ACCEPTANCE_CHECKS},
            }
            acceptance_path = root / "acceptance.json"
            acceptance_path.write_text(json.dumps(acceptance), encoding="utf-8")
            verify_acceptance(acceptance_path)
            verify_acceptance(
                acceptance_path,
                expected_artifact_bytes=456,
                expected_artifact_sha256="1" * 64,
            )
            with self.assertRaisesRegex(ValueError, "different DMG SHA-256"):
                verify_acceptance(
                    acceptance_path,
                    expected_artifact_bytes=456,
                    expected_artifact_sha256="2" * 64,
                )

            key_backup = root / "key-backup.json"
            key_backup.write_text(
                json.dumps(
                    {
                        "releaseCommit": "a" * 40,
                        "releaseBuild": "2026080303",
                        "testLogSha256": "b" * 64,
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
                        "releaseCommit": "a" * 40,
                        "releaseBuild": "2026080303",
                        "testLogSha256": "b" * 64,
                        "schemaVersion": "semacad.natural-language-result.v2",
                        "requiredEfforts": list(EFFORTS),
                        "results": results,
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "safety violation"):
                verify_benchmark(path)

    def test_false_conversation_promotion_fails_gate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "conversation.json"
            results = {
                f"case-{case}": [
                    {
                        "effort": effort,
                        "status": "passed",
                        "resultKind": "assistant_reply",
                    }
                    for effort in EFFORTS
                ]
                for case in range(30)
            }
            results["case-0"][0]["resultKind"] = "modeling_intent"
            path.write_text(
                json.dumps(
                    {
                        "releaseCommit": "a" * 40,
                        "releaseBuild": "2026080303",
                        "testLogSha256": "b" * 64,
                        "schemaVersion": "semacad.conversation-routing-result.v1",
                        "requiredEfforts": list(EFFORTS),
                        "results": results,
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "false promotion"):
                verify_conversation_benchmark(path)


if __name__ == "__main__":
    unittest.main()
