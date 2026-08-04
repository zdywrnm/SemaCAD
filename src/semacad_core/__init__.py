"""Trusted local protocol and commit core for semaCAD."""

from .approval import ApprovalService
from .agent_service import AgentApplicationService
from .agent_state import AgentMode, AgentPhase, AgentRunState, ReasoningEffort, SafeAgentEvent
from .canonical import canonical_bytes, canonical_hash, semantic_fingerprint
from .conversation import (
    APP_HELP_CONTEXT_VERSION,
    AppHelpContext,
    AssistantReply,
    Clarification,
    ConversationApplicationService,
    ConversationPhase,
    ConversationResult,
    ConversationTurnState,
    InteractionMode,
    ModelingIntent,
    conversation_result_from_dict,
    sanitize_visible_message,
)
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
    "APP_HELP_CONTEXT_VERSION",
    "AgentApplicationService",
    "AgentMode",
    "AgentPhase",
    "AgentRunState",
    "CandidatePlan",
    "AssistantReply",
    "AppHelpContext",
    "Clarification",
    "CommitResult",
    "ConversationApplicationService",
    "ConversationPhase",
    "ConversationResult",
    "ConversationTurnState",
    "ErrorCode",
    "Operation",
    "OperationManifest",
    "InteractionMode",
    "ModelingIntent",
    "PreviewBundle",
    "ProviderContext",
    "ReasoningEffort",
    "SemaError",
    "SemaRef",
    "SemaSnapshot",
    "SafeAgentEvent",
    "SnapshotObject",
    "canonical_bytes",
    "canonical_hash",
    "conversation_result_from_dict",
    "sanitize_visible_message",
    "semantic_fingerprint",
]
