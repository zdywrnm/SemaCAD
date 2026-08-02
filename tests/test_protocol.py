from __future__ import annotations

import unittest

from semacad_core.context import DisclosurePolicy, build_provider_context
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import compile_manifest
from semacad_core.protocol import (
    CandidatePlan,
    Operation,
    SemaRef,
    SemaSnapshot,
    SnapshotObject,
)


def make_snapshot() -> SemaSnapshot:
    body = SnapshotObject(
        name="Body",
        label="主体",
        type_id="PartDesign::Body",
        body_name="Body",
        dependencies=(),
        properties={"Tip": "Pad", "Secret": "must-not-leak"},
        expressions={},
        supported_for_write=True,
    )
    pad = SnapshotObject(
        name="Pad",
        label="凸台",
        type_id="PartDesign::Feature",
        body_name="Body",
        dependencies=("Body",),
        properties={"Length": {"dimension": "length", "siValue": "0.01"}},
        expressions={},
        shape_summary={"solidCount": 1, "valid": True},
        supported_for_write=True,
    )
    return SemaSnapshot(
        document_instance_id="doc-1",
        base_revision=3,
        objects=(body, pad),
        selection=(),
        active_body="Body",
        diagnostics=(),
        version_matrix={"freecad": "1.1.3", "occt": "7.8.1", "semaCore": "0.1.0"},
    )


class ProtocolTests(unittest.TestCase):
    def test_unknown_reference_field_is_rejected(self) -> None:
        with self.assertRaises(SemaError) as caught:
            SemaRef.from_dict(
                {
                    "kind": "identity",
                    "documentInstanceId": "doc-1",
                    "baseRevision": 3,
                    "objectName": "Pad",
                    "unexpected": True,
                }
            )
        self.assertEqual(caught.exception.code, ErrorCode.INVALID_SCHEMA)

    def test_provider_context_discloses_only_allowed_properties(self) -> None:
        snapshot = make_snapshot()
        reference = SemaRef(
            kind="identity",
            document_instance_id="doc-1",
            base_revision=3,
            object_name="Pad",
        )
        context = build_provider_context(
            snapshot,
            "task-1",
            (reference,),
            ("inspect_document", "set_parameter"),
            DisclosurePolicy(
                object_names=frozenset({"Pad"}),
                property_names={"Pad": frozenset({"Length"})},
            ),
        )
        raw = context.to_dict()
        by_name = {item["name"]: item for item in raw["objects"]}
        self.assertEqual(by_name["Pad"]["properties"], {"Length": {"dimension": "length", "siValue": "0.01"}})
        self.assertNotIn("properties", by_name["Body"])
        self.assertNotIn("Secret", str(raw))

    def test_manifest_is_one_body_and_semantically_fingerprinted(self) -> None:
        snapshot = make_snapshot()
        operation = Operation(
            kind="set_parameter",
            target_body="Body",
            arguments={
                "object": "Pad",
                "property": "Length",
                "value": {"dimension": "length", "siValue": "0.02"},
            },
            write_names=("Pad",),
        )
        manifest = compile_manifest(
            snapshot,
            CandidatePlan(task_id="task-1", summary="将凸台高度改为 20 mm", proposed_operations=(operation,)),
        )
        self.assertEqual(len(manifest.base_fingerprint), 64)
        self.assertEqual(len(manifest.manifest_hash), 64)
        self.assertEqual(manifest.write_set, ("Body", "Pad"))

    def test_manifest_with_questions_does_not_compile(self) -> None:
        with self.assertRaises(SemaError) as caught:
            compile_manifest(
                make_snapshot(),
                CandidatePlan(
                    task_id="task-1",
                    summary="尺寸不完整",
                    proposed_operations=(),
                    clarification_questions=("凸台高度是多少？",),
                ),
            )
        self.assertEqual(caught.exception.code, ErrorCode.NEEDS_CLARIFICATION)

    def test_undisclosed_object_name_cannot_be_guessed_by_model(self) -> None:
        operation = Operation(
            kind="set_parameter",
            target_body="Body",
            arguments={
                "object": "Pad",
                "property": "Length",
                "value": {"dimension": "length", "siValue": "0.02"},
            },
            write_names=("Pad",),
        )
        with self.assertRaises(SemaError) as caught:
            compile_manifest(
                make_snapshot(),
                CandidatePlan(task_id="task-1", summary="guess Pad", proposed_operations=(operation,)),
                disclosed_names=frozenset({"Body"}),
            )
        self.assertEqual(caught.exception.code, ErrorCode.PERMISSION_DENIED)

    def test_write_names_must_cover_real_write_target(self) -> None:
        operation = Operation(
            kind="set_parameter",
            target_body="Body",
            arguments={
                "object": "Pad",
                "property": "Length",
                "value": {"dimension": "length", "siValue": "0.02"},
            },
            write_names=(),
        )
        with self.assertRaises(SemaError) as caught:
            compile_manifest(
                make_snapshot(),
                CandidatePlan(task_id="task-1", summary="missing write", proposed_operations=(operation,)),
            )
        self.assertEqual(caught.exception.code, ErrorCode.INVALID_SCHEMA)


if __name__ == "__main__":
    unittest.main()
