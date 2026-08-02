from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable
from typing import Any

from .canonical import canonical_bytes
from .errors import ErrorCode, SemaError
from .protocol import ApprovalClaims, OperationManifest, PreviewBundle, SCHEMA_VERSION
from .strict import reject_unknown, require_fields, require_mapping, require_sha256, require_string


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode(value + padding)
    except (ValueError, TypeError) as exc:
        raise SemaError(ErrorCode.PERMISSION_DENIED, "malformed approval token") from exc


class ApprovalService:
    """Session-local approval issuer. The provider never receives the secret."""

    def __init__(
        self,
        secret: bytes | None = None,
        *,
        ttl_seconds: int = 60,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be positive")
        self._secret = secret or secrets.token_bytes(32)
        if len(self._secret) < 32:
            raise ValueError("approval secret must be at least 256 bits")
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._consumed_nonces: set[str] = set()

    def mint(self, manifest: OperationManifest, preview: PreviewBundle) -> str:
        if preview.operation_id != manifest.operation_id:
            raise SemaError(ErrorCode.APPROVAL_MISMATCH, "preview operation does not match manifest")
        if preview.manifest_hash != manifest.manifest_hash:
            raise SemaError(ErrorCode.APPROVAL_MISMATCH, "preview manifest hash does not match manifest")
        if preview.base_fingerprint != manifest.base_fingerprint:
            raise SemaError(ErrorCode.APPROVAL_MISMATCH, "preview base does not match manifest")
        issued_at = int(self._clock())
        claims = ApprovalClaims(
            document_instance_id=manifest.document_instance_id,
            operation_id=manifest.operation_id,
            base_fingerprint=manifest.base_fingerprint,
            manifest_hash=manifest.manifest_hash,
            preview_result_fingerprint=preview.preview_result_fingerprint,
            nonce=secrets.token_urlsafe(24),
            issued_at=issued_at,
            expires_at=issued_at + self._ttl_seconds,
        )
        payload = canonical_bytes(claims.to_dict())
        signature = hmac.new(self._secret, payload, hashlib.sha256).digest()
        return f"{_b64encode(payload)}.{_b64encode(signature)}"

    def verify_and_consume(
        self,
        token: str,
        manifest: OperationManifest,
        preview: PreviewBundle,
    ) -> ApprovalClaims:
        claims = self._decode_and_verify(token)
        expected = {
            "documentInstanceId": manifest.document_instance_id,
            "operationId": manifest.operation_id,
            "baseFingerprint": manifest.base_fingerprint,
            "manifestHash": manifest.manifest_hash,
            "previewResultFingerprint": preview.preview_result_fingerprint,
        }
        actual = claims.to_dict()
        mismatched = sorted(key for key, value in expected.items() if actual.get(key) != value)
        if mismatched:
            raise SemaError(
                ErrorCode.APPROVAL_MISMATCH,
                "approval token is not bound to this commit",
                {"fields": mismatched},
            )
        now = int(self._clock())
        if claims.expires_at < now:
            raise SemaError(ErrorCode.APPROVAL_EXPIRED, "approval token has expired")
        if claims.nonce in self._consumed_nonces:
            raise SemaError(ErrorCode.APPROVAL_REUSED, "approval token has already been used")
        self._consumed_nonces.add(claims.nonce)
        return claims

    def _decode_and_verify(self, token: str) -> ApprovalClaims:
        if not isinstance(token, str) or token.count(".") != 1:
            raise SemaError(ErrorCode.PERMISSION_DENIED, "malformed approval token")
        payload_text, signature_text = token.split(".", 1)
        payload = _b64decode(payload_text)
        signature = _b64decode(signature_text)
        expected_signature = hmac.new(self._secret, payload, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected_signature):
            raise SemaError(ErrorCode.PERMISSION_DENIED, "approval token signature is invalid")
        try:
            raw: Any = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SemaError(ErrorCode.PERMISSION_DENIED, "approval token payload is invalid") from exc
        value = require_mapping(raw, "ApprovalClaims")
        allowed = {
            "schemaVersion",
            "documentInstanceId",
            "operationId",
            "baseFingerprint",
            "manifestHash",
            "previewResultFingerprint",
            "nonce",
            "issuedAt",
            "expiresAt",
        }
        reject_unknown(value, allowed, "ApprovalClaims")
        require_fields(value, allowed, "ApprovalClaims")
        if value["schemaVersion"] != SCHEMA_VERSION:
            raise SemaError(ErrorCode.VERSION_MISMATCH, "approval token schema is incompatible")
        if not isinstance(value["issuedAt"], int) or not isinstance(value["expiresAt"], int):
            raise SemaError(ErrorCode.PERMISSION_DENIED, "approval token timestamps are invalid")
        return ApprovalClaims(
            document_instance_id=require_string(value["documentInstanceId"], "documentInstanceId"),
            operation_id=require_string(value["operationId"], "operationId"),
            base_fingerprint=require_sha256(value["baseFingerprint"], "baseFingerprint"),
            manifest_hash=require_sha256(value["manifestHash"], "manifestHash"),
            preview_result_fingerprint=require_sha256(
                value["previewResultFingerprint"], "previewResultFingerprint"
            ),
            nonce=require_string(value["nonce"], "nonce"),
            issued_at=value["issuedAt"],
            expires_at=value["expiresAt"],
        )
