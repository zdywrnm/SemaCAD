from __future__ import annotations

import unittest

from semacad_core.approval import ApprovalService
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import compile_manifest
from semacad_core.protocol import CandidatePlan, Operation, PreviewBundle, SemaSnapshot


def make_manifest_and_preview():
    snapshot = SemaSnapshot(
        document_instance_id="doc-approval",
        base_revision=0,
        objects=(),
        selection=(),
        active_body=None,
        diagnostics=(),
        version_matrix={"freecad": "1.1.3", "occt": "7.8.1"},
    )
    manifest = compile_manifest(
        snapshot,
        CandidatePlan(
            task_id="new-part",
            summary="创建主体",
            proposed_operations=(
                Operation(
                    kind="create_body",
                    target_body="Body",
                    arguments={"nameHint": "Body", "label": "主体"},
                    write_names=("Body",),
                ),
            ),
        ),
    )
    preview = PreviewBundle(
        operation_id=manifest.operation_id,
        manifest_hash=manifest.manifest_hash,
        base_fingerprint=manifest.base_fingerprint,
        preview_result_fingerprint="b" * 64,
        feature_diff=(),
        parameter_diff=(),
        diagnostics=(),
        postconditions=({"check": "shape.valid", "passed": True},),
    )
    return manifest, preview


class ApprovalTests(unittest.TestCase):
    def test_token_is_bound_and_one_time(self) -> None:
        manifest, preview = make_manifest_and_preview()
        service = ApprovalService(secret=b"a" * 32)
        token = service.mint(manifest, preview)
        claims = service.verify_and_consume(token, manifest, preview)
        self.assertEqual(claims.manifest_hash, manifest.manifest_hash)
        with self.assertRaises(SemaError) as caught:
            service.verify_and_consume(token, manifest, preview)
        self.assertEqual(caught.exception.code, ErrorCode.APPROVAL_REUSED)

    def test_tampered_token_is_rejected(self) -> None:
        manifest, preview = make_manifest_and_preview()
        service = ApprovalService(secret=b"a" * 32)
        token = service.mint(manifest, preview)
        tampered = ("A" if token[0] != "A" else "B") + token[1:]
        with self.assertRaises(SemaError) as caught:
            service.verify_and_consume(tampered, manifest, preview)
        self.assertEqual(caught.exception.code, ErrorCode.PERMISSION_DENIED)

    def test_expired_token_is_rejected(self) -> None:
        manifest, preview = make_manifest_and_preview()
        now = [100]
        service = ApprovalService(secret=b"a" * 32, ttl_seconds=60, clock=lambda: now[0])
        token = service.mint(manifest, preview)
        now[0] = 161
        with self.assertRaises(SemaError) as caught:
            service.verify_and_consume(token, manifest, preview)
        self.assertEqual(caught.exception.code, ErrorCode.APPROVAL_EXPIRED)


if __name__ == "__main__":
    unittest.main()
