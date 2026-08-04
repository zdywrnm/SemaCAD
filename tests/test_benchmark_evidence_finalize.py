from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.finalize_benchmark_evidence import finalize


class BenchmarkEvidenceFinalizeTests(unittest.TestCase):
    def test_finalizer_binds_state_to_commit_build_and_log(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state.json"
            log = root / "run.log"
            state.write_text(
                json.dumps(
                    {
                        "schemaVersion": "semacad.conversation-routing-result.v1",
                        "results": {},
                    }
                ),
                encoding="utf-8",
            )
            log.write_bytes(b"safe benchmark log\n")
            raw = finalize(
                state,
                log,
                release_commit="a" * 40,
                release_build="2026080401",
                release_profile="representative-9-v1",
                selected_runs=[{"caseId": "existing-01", "effort": "low"}],
            )
            self.assertEqual(raw["releaseCommit"], "a" * 40)
            self.assertEqual(raw["releaseBuild"], "2026080401")
            self.assertEqual(
                raw["testLogSha256"], hashlib.sha256(log.read_bytes()).hexdigest()
            )
            self.assertEqual(raw["releaseGateProfile"], "representative-9-v1")
            self.assertEqual(
                raw["selectedRuns"],
                [{"caseId": "existing-01", "effort": "low"}],
            )
            self.assertEqual(state.stat().st_mode & 0o777, 0o600)

    def test_finalizer_rejects_unknown_schema_and_invalid_binding(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state.json"
            log = root / "run.log"
            state.write_text('{"schemaVersion":"unknown"}', encoding="utf-8")
            log.write_text("log", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "commit"):
                finalize(state, log, release_commit="bad", release_build="2026080401")
            with self.assertRaisesRegex(ValueError, "schema"):
                finalize(
                    state,
                    log,
                    release_commit="a" * 40,
                    release_build="2026080401",
                )


if __name__ == "__main__":
    unittest.main()
