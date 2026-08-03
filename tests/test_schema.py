from __future__ import annotations

import json
import unittest
from pathlib import Path

try:
    from jsonschema import Draft202012Validator
except ImportError:  # FreeCAD runtime intentionally has no jsonschema dependency.
    Draft202012Validator = None


@unittest.skipIf(Draft202012Validator is None, "jsonschema is an optional development dependency")
class JsonSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root = Path(__file__).resolve().parents[1]
        cls.schema = json.loads((root / "schemas/semacad.protocol.v1.schema.json").read_text())
        cls.validator = Draft202012Validator(cls.schema)

    def test_set_parameter_operation_is_strict(self) -> None:
        operation = {
            "kind": "set_parameter",
            "targetBody": "Body",
            "arguments": {
                "object": "Pad",
                "property": "Length",
                "value": {"dimension": "length", "siValue": "0.02"},
                "unexpected": True
            },
            "readRefs": [],
            "writeNames": ["Pad"]
        }
        candidate = {
            "schemaVersion": "semacad.protocol.v1",
            "taskId": "task",
            "summary": "set length",
            "proposedOperations": [operation],
            "clarificationQuestions": []
        }
        errors = list(self.validator.iter_errors(candidate))
        self.assertTrue(errors)

    def test_set_parameter_accepts_boolean_integer_and_short_label(self) -> None:
        for value in (True, 4, "重命名凸台"):
            candidate = {
                "schemaVersion": "semacad.protocol.v1",
                "taskId": "task",
                "summary": "set typed parameter",
                "proposedOperations": [{
                    "kind": "set_parameter",
                    "targetBody": "Body",
                    "arguments": {"object": "Pad", "property": "Label", "value": value},
                    "readRefs": [],
                    "writeNames": ["Pad"],
                }],
                "clarificationQuestions": [],
            }
            self.assertEqual(list(self.validator.iter_errors(candidate)), [])

    def test_candidate_plan_matches_schema(self) -> None:
        candidate = {
            "schemaVersion": "semacad.protocol.v1",
            "taskId": "task",
            "summary": "create body",
            "proposedOperations": [
                {
                    "kind": "create_body",
                    "targetBody": "Body",
                    "arguments": {"nameHint": "Body", "label": "主体"},
                    "readRefs": [],
                    "writeNames": ["Body"]
                }
            ],
            "clarificationQuestions": []
        }
        errors = list(self.validator.iter_errors(candidate))
        self.assertEqual(errors, [])

    def test_all_process_protocol_schemas_are_strict_at_envelope(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for name in ("semacad.ipc.v1.schema.json", "semacad.shadow.v1.schema.json"):
            schema = json.loads((root / "schemas" / name).read_text(encoding="utf-8"))
            for definition in ("Request", "Success", "Failure"):
                self.assertFalse(schema["$defs"][definition]["additionalProperties"], name)

    def test_shadow_request_contains_no_parent_filesystem_paths(self) -> None:
        root = Path(__file__).resolve().parents[1]
        schema = json.loads(
            (root / "schemas/semacad.shadow.v1.schema.json").read_text(encoding="utf-8")
        )
        properties = schema["$defs"]["Request"]["properties"]
        self.assertNotIn("baseCheckpoint", properties)
        self.assertNotIn("outputDirectory", properties)


if __name__ == "__main__":
    unittest.main()
