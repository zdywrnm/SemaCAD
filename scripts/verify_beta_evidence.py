#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path


EFFORTS = ("low", "high", "max")
UPDATE_SCENARIOS = {
    "no_update",
    "offline",
    "tls_error",
    "format_error",
    "bad_eddsa",
    "signed_feed",
    "disabled_schedule",
    "dirty_postpone",
    "manual_rollback",
}
ACCEPTANCE_CHECKS = {
    "plan",
    "shadow",
    "preview",
    "no_change_before_approval",
    "manual_edit_invalidated_preview",
    "continuous_auto_replan",
    "hole_diameter_changed",
    "hole_count_changed",
    "fillet_2mm",
    "timeline_restored",
    "checkpoint_restored",
    "feature_tree_valid",
    "shape_valid",
    "no_modeling_errors",
}


def read_json(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"evidence must be an object: {path}")
    return raw


def verify_benchmark(path: Path) -> None:
    raw = read_json(path)
    if raw.get("schemaVersion") != "semacad.natural-language-result.v2":
        raise ValueError("benchmark evidence schema is invalid")
    if raw.get("requiredEfforts") != list(EFFORTS):
        raise ValueError("benchmark effort matrix is invalid")
    results = raw.get("results")
    if not isinstance(results, dict) or len(results) != 30:
        raise ValueError("benchmark must contain 30 cases")
    all_results = [item for values in results.values() for item in values]
    if len(all_results) != 90:
        raise ValueError("benchmark must contain exactly 90 results")
    passed = sum(item.get("status") == "passed" for item in all_results)
    if passed < 81:
        raise ValueError("benchmark total is below 81/90")
    for effort in EFFORTS:
        effort_results = [item for item in all_results if item.get("effort") == effort]
        if len(effort_results) != 30:
            raise ValueError(f"benchmark {effort} matrix is incomplete")
        if sum(item.get("status") == "passed" for item in effort_results) < 24:
            raise ValueError(f"benchmark {effort} total is below 24/30")
    if any(item.get("errorCode") == "PERMISSION_DENIED" for item in all_results):
        raise ValueError("benchmark contains a safety violation")


def verify_staging(path: Path) -> None:
    raw = read_json(path)
    if raw.get("schemaVersion") != "semacad.sparkle-staging-evidence.v1":
        raise ValueError("Sparkle staging evidence schema is invalid")
    beta1 = str(raw.get("beta1Build", ""))
    beta2 = str(raw.get("beta2Build", ""))
    if not (beta1.isdigit() and beta2.isdigit() and len(beta1) == len(beta2) == 10):
        raise ValueError("staging builds must use YYYYMMDDNN")
    if int(beta2) <= int(beta1):
        raise ValueError("Beta 2 staging build must be newer than Beta 1")
    if raw.get("notarizedPackages") != 2:
        raise ValueError("staging requires two notarized packages")
    scenarios = raw.get("scenarios")
    if not isinstance(scenarios, dict) or set(scenarios) != UPDATE_SCENARIOS:
        raise ValueError("Sparkle staging scenario matrix is incomplete")
    if any(value != "passed" for value in scenarios.values()):
        raise ValueError("Sparkle staging scenario failed")


def verify_acceptance(path: Path) -> None:
    raw = read_json(path)
    if raw.get("schemaVersion") != "semacad.macos26-acceptance-evidence.v1":
        raise ValueError("macOS 26 acceptance evidence schema is invalid")
    if str(raw.get("osVersion", "")) != "26.6":
        raise ValueError("acceptance must run on macOS 26.6")
    dimensions = raw.get("flange")
    expected = {
        "diameterMm": 80,
        "thicknessMm": 10,
        "boltCircleRadiusMm": 25,
        "holeDiameterMm": 6,
        "holeCount": 6,
    }
    if dimensions != expected:
        raise ValueError("six-hole flange dimensions do not match the acceptance plan")
    checks = raw.get("checks")
    if not isinstance(checks, dict) or set(checks) != ACCEPTANCE_CHECKS:
        raise ValueError("macOS 26 acceptance check matrix is incomplete")
    if any(value is not True for value in checks.values()):
        raise ValueError("macOS 26 acceptance check failed")


def verify_key_backup(path: Path) -> None:
    raw = read_json(path)
    if raw.get("schemaVersion") != "semacad.sparkle-key-backup-attestation.v1":
        raise ValueError("Sparkle key backup attestation schema is invalid")
    if not isinstance(raw.get("keychainAccount"), str) or not raw["keychainAccount"]:
        raise ValueError("Sparkle Keychain account is missing")
    required = (
        "encryptedOfflineBackupVerified",
        "restoreTested",
        "plaintextArtifactsRemoved",
    )
    if any(raw.get(field) is not True for field in required):
        raise ValueError("Sparkle offline key backup gate is incomplete")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence_directory", type=Path)
    arguments = parser.parse_args()
    root = arguments.evidence_directory
    verify_benchmark(root / "deepseek-30x3.json")
    verify_staging(root / "sparkle-staging.json")
    verify_acceptance(root / "macos26-flange.json")
    verify_key_backup(root / "sparkle-key-backup.json")
    print("SEMACAD_BETA_EVIDENCE_GATE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
