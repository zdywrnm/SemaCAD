from __future__ import annotations

import socket
import unittest

from semacad_core.errors import ErrorCode, SemaError
from semacad_core.ipc import encode_frame, receive_frame, validate_request
from semacad_core.protocol import SCHEMA_VERSION


class IpcTests(unittest.TestCase):
    def test_length_framed_json_round_trip(self) -> None:
        left, right = socket.socketpair()
        try:
            left.sendall(encode_frame({"message": "中文", "count": 3}))
            self.assertEqual(receive_frame(right), {"count": 3, "message": "中文"})
        finally:
            left.close()
            right.close()

    def test_session_key_is_mandatory(self) -> None:
        request = {
            "schemaVersion": SCHEMA_VERSION,
            "requestId": "request-1",
            "sessionKey": "wrong",
            "method": "hello",
            "params": {},
        }
        with self.assertRaises(SemaError) as caught:
            validate_request(request, "expected")
        self.assertEqual(caught.exception.code, ErrorCode.PERMISSION_DENIED)

    def test_unknown_request_field_is_rejected(self) -> None:
        request = {
            "schemaVersion": SCHEMA_VERSION,
            "requestId": "request-1",
            "sessionKey": "secret",
            "method": "hello",
            "params": {},
            "extra": True,
        }
        with self.assertRaises(SemaError) as caught:
            validate_request(request, "secret")
        self.assertEqual(caught.exception.code, ErrorCode.INVALID_SCHEMA)
