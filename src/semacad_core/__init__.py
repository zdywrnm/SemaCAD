"""Trusted local protocol and commit core for semaCAD."""

from .approval import ApprovalService
from .canonical import canonical_bytes, canonical_hash, semantic_fingerprint
from .errors import ErrorCode, SemaError
from .protocol import (
    ApprovalClaims,
    CandidatePlan,
    CommitResult,
    Operation,
    OperationManifest,
    PreviewBundle,
    ProviderContext,
    SemaRef,
    SemaSnapshot,
    SnapshotObject,
)

__all__ = [
    "ApprovalClaims",
    "ApprovalService",
    "CandidatePlan",
    "CommitResult",
    "ErrorCode",
    "Operation",
    "OperationManifest",
    "PreviewBundle",
    "ProviderContext",
    "SemaError",
    "SemaRef",
    "SemaSnapshot",
    "SnapshotObject",
    "canonical_bytes",
    "canonical_hash",
    "semantic_fingerprint",
]
