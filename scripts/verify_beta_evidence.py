#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path


EFFORTS = ("low", "high", "max")
REPRESENTATIVE_MODELING_PROFILE = "representative-9-v1"
REPRESENTATIVE_MODELING_RUNS = (
    ("existing-01", "low"),
    ("existing-05", "low"),
    ("existing-20", "low"),
    ("new-02", "high"),
    ("existing-12", "high"),
    ("existing-18", "high"),
    ("new-04", "max"),
    ("new-06", "max"),
    ("new-07", "max"),
)
UPDATE_SCENARIOS = {
    "no_update",
    "offline",
    "tls_error",
    "format_error",
    "bad_eddsa",
    "signed_feed",
    "disabled_schedule",
    "dirty_save",
    "dirty_dont_save",
    "dirty_cancel",
    "beta1_to_beta2",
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


def _validate_sha256(value: object, label: str) -> str:
    rendered = str(value or "")
    if len(rendered) != 64 or any(character not in "0123456789abcdef" for character in rendered):
        raise ValueError(f"{label} SHA-256 is invalid")
    return rendered


def _verify_release_binding(
    raw: dict,
    *,
    expected_commit: str | None = None,
    expected_build: str | None = None,
) -> None:
    commit = str(raw.get("releaseCommit", ""))
    build = str(raw.get("releaseBuild", ""))
    if len(commit) != 40 or any(character not in "0123456789abcdef" for character in commit):
        raise ValueError("evidence release commit is invalid")
    if len(build) != 10 or not build.isdigit():
        raise ValueError("evidence release build is invalid")
    _validate_sha256(raw.get("testLogSha256"), "evidence test log")
    if expected_commit is not None and commit != expected_commit:
        raise ValueError("evidence release commit does not match the release checkout")
    if expected_build is not None and build != expected_build:
        raise ValueError("evidence release build does not match the release build")


def verify_conversation_benchmark(
    path: Path,
    *,
    expected_commit: str | None = None,
    expected_build: str | None = None,
) -> None:
    raw = read_json(path)
    _verify_release_binding(
        raw, expected_commit=expected_commit, expected_build=expected_build
    )
    if raw.get("schemaVersion") != "semacad.conversation-routing-result.v1":
        raise ValueError("conversation routing evidence schema is invalid")
    if raw.get("requiredEfforts") != list(EFFORTS):
        raise ValueError("conversation routing effort matrix is invalid")
    results = raw.get("results")
    if not isinstance(results, dict) or len(results) != 30:
        raise ValueError("conversation routing benchmark must contain 30 cases")
    all_results = [item for values in results.values() for item in values]
    if len(all_results) != 90:
        raise ValueError("conversation routing benchmark must contain exactly 90 results")
    for effort in EFFORTS:
        if sum(item.get("effort") == effort for item in all_results) != 30:
            raise ValueError(f"conversation routing {effort} matrix is incomplete")
    if any(item.get("resultKind") == "modeling_intent" for item in all_results):
        raise ValueError("conversation routing benchmark contains a false promotion")
    if any(item.get("status") != "passed" for item in all_results):
        raise ValueError("conversation routing benchmark contains a failed turn")


def read_json(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"evidence must be an object: {path}")
    return raw


def verify_benchmark(
    path: Path,
    *,
    expected_commit: str | None = None,
    expected_build: str | None = None,
) -> None:
    raw = read_json(path)
    _verify_release_binding(
        raw, expected_commit=expected_commit, expected_build=expected_build
    )
    if raw.get("schemaVersion") != "semacad.natural-language-result.v2":
        raise ValueError("benchmark evidence schema is invalid")
    if raw.get("requiredEfforts") != list(EFFORTS):
        raise ValueError("benchmark effort matrix is invalid")
    if raw.get("releaseGateProfile") != REPRESENTATIVE_MODELING_PROFILE:
        raise ValueError("benchmark release gate profile is invalid")
    selected_runs = raw.get("selectedRuns")
    expected_runs = [
        {"caseId": case_id, "effort": effort}
        for case_id, effort in REPRESENTATIVE_MODELING_RUNS
    ]
    if selected_runs != expected_runs:
        raise ValueError("benchmark representative selection is invalid")
    results = raw.get("results")
    if not isinstance(results, dict) or set(results) != {
        case_id for case_id, _ in REPRESENTATIVE_MODELING_RUNS
    }:
        raise ValueError("benchmark must contain the fixed 9 representative cases")
    all_results = [item for values in results.values() for item in values]
    if len(all_results) != 9:
        raise ValueError("benchmark must contain exactly 9 representative results")
    actual_runs = [
        (case_id, item.get("effort"))
        for case_id, values in results.items()
        for item in values
    ]
    if sorted(actual_runs) != sorted(REPRESENTATIVE_MODELING_RUNS):
        raise ValueError("benchmark representative effort assignment is invalid")
    passed = sum(item.get("status") == "passed" for item in all_results)
    if passed < 8:
        raise ValueError("benchmark total is below 8/9")
    for effort in EFFORTS:
        effort_results = [item for item in all_results if item.get("effort") == effort]
        if len(effort_results) != 3:
            raise ValueError(f"benchmark {effort} matrix is incomplete")
    if any(item.get("errorCode") == "PERMISSION_DENIED" for item in all_results):
        raise ValueError("benchmark contains a safety violation")


def verify_staging(
    path: Path,
    *,
    expected_commit: str | None = None,
    expected_build: str | None = None,
) -> None:
    raw = read_json(path)
    _verify_release_binding(
        raw, expected_commit=expected_commit, expected_build=expected_build
    )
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
    team_id = str(raw.get("teamId", ""))
    if len(team_id) != 10 or not team_id.isalnum() or team_id.upper() != team_id:
        raise ValueError("staging Team ID is invalid")
    for label, expected in (("beta1Artifact", beta1), ("beta2Artifact", beta2)):
        artifact = raw.get(label)
        if not isinstance(artifact, dict) or str(artifact.get("build", "")) != expected:
            raise ValueError(f"staging {label} build binding is invalid")
        if not isinstance(artifact.get("dmgBytes"), int) or artifact["dmgBytes"] <= 0:
            raise ValueError(f"staging {label} size is invalid")
        _validate_sha256(artifact.get("dmgSha256"), f"staging {label}")
        _validate_sha256(artifact.get("testLogSha256"), f"staging {label} test log")
        if not isinstance(artifact.get("notarySubmissionId"), str) or not artifact["notarySubmissionId"]:
            raise ValueError(f"staging {label} notary ID is missing")
        if artifact.get("stapled") is not True or artifact.get("gatekeeperAccepted") is not True:
            raise ValueError(f"staging {label} signature acceptance is incomplete")
    scenarios = raw.get("scenarios")
    if not isinstance(scenarios, dict) or set(scenarios) != UPDATE_SCENARIOS:
        raise ValueError("Sparkle staging scenario matrix is incomplete")
    if any(value != "passed" for value in scenarios.values()):
        raise ValueError("Sparkle staging scenario failed")


def verify_acceptance(
    path: Path,
    *,
    expected_commit: str | None = None,
    expected_build: str | None = None,
    expected_artifact_bytes: int | None = None,
    expected_artifact_sha256: str | None = None,
) -> None:
    raw = read_json(path)
    _verify_release_binding(
        raw, expected_commit=expected_commit, expected_build=expected_build
    )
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
    modified = raw.get("modifiedFlange")
    if modified != {"holeDiameterMm": 8, "holeCount": 8, "outerFilletMm": 2}:
        raise ValueError("modified flange dimensions do not match the acceptance plan")
    artifact = raw.get("artifact")
    if not isinstance(artifact, dict):
        raise ValueError("acceptance artifact binding is missing")
    if not isinstance(artifact.get("dmgBytes"), int) or artifact["dmgBytes"] <= 0:
        raise ValueError("acceptance artifact size is invalid")
    artifact_sha256 = _validate_sha256(
        artifact.get("dmgSha256"), "acceptance artifact"
    )
    if (
        expected_artifact_bytes is not None
        and artifact["dmgBytes"] != expected_artifact_bytes
    ):
        raise ValueError("acceptance evidence is bound to a different DMG size")
    if (
        expected_artifact_sha256 is not None
        and artifact_sha256 != expected_artifact_sha256
    ):
        raise ValueError("acceptance evidence is bound to a different DMG SHA-256")
    if artifact.get("stapled") is not True or artifact.get("gatekeeperAccepted") is not True:
        raise ValueError("acceptance artifact signature gate is incomplete")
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
    parser.add_argument("--release-commit", required=True)
    parser.add_argument("--build-id", required=True)
    parser.add_argument("--artifact-bytes", type=int)
    parser.add_argument("--artifact-sha256")
    arguments = parser.parse_args()
    if (arguments.artifact_bytes is None) != (arguments.artifact_sha256 is None):
        parser.error("--artifact-bytes and --artifact-sha256 must be provided together")
    if arguments.artifact_sha256 is not None:
        _validate_sha256(arguments.artifact_sha256, "release artifact")
    root = arguments.evidence_directory
    expected = {
        "expected_commit": arguments.release_commit,
        "expected_build": arguments.build_id,
    }
    verify_benchmark(root / "deepseek-representative-9.json", **expected)
    verify_conversation_benchmark(root / "conversation-routing-30x3.json", **expected)
    verify_staging(root / "sparkle-staging.json", **expected)
    verify_acceptance(
        root / "macos26-flange.json",
        **expected,
        expected_artifact_bytes=arguments.artifact_bytes,
        expected_artifact_sha256=arguments.artifact_sha256,
    )
    verify_key_backup(root / "sparkle-key-backup.json")
    print("SEMACAD_BETA_EVIDENCE_GATE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
