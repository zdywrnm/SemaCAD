#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile


SCHEMAS = {
    "semacad.conversation-routing-result.v1",
    "semacad.natural-language-result.v2",
}


def finalize(
    state_path: Path,
    log_path: Path,
    *,
    release_commit: str,
    release_build: str,
) -> dict:
    if len(release_commit) != 40 or any(
        character not in "0123456789abcdef" for character in release_commit
    ):
        raise ValueError("release commit must be 40 lowercase hexadecimal characters")
    if len(release_build) != 10 or not release_build.isdigit():
        raise ValueError("release build must use YYYYMMDDNN")
    raw = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schemaVersion") not in SCHEMAS:
        raise ValueError("benchmark state schema cannot become release evidence")
    digest = hashlib.sha256(log_path.read_bytes()).hexdigest()
    raw["releaseCommit"] = release_commit
    raw["releaseBuild"] = release_build
    raw["testLogSha256"] = digest
    state_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{state_path.name}.", dir=state_path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(raw, stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.write("\n")
        os.chmod(temporary, 0o600)
        temporary.replace(state_path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
    return raw


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("state", type=Path)
    parser.add_argument("log", type=Path)
    parser.add_argument("--release-commit", required=True)
    parser.add_argument("--release-build", required=True)
    arguments = parser.parse_args()
    raw = finalize(
        arguments.state,
        arguments.log,
        release_commit=arguments.release_commit,
        release_build=arguments.release_build,
    )
    print(
        "SEMACAD_BENCHMARK_EVIDENCE_FINALIZED "
        f"schema={raw['schemaVersion']} logSha256={raw['testLogSha256']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
