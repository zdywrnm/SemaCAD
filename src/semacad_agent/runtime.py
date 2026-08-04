from __future__ import annotations

from typing import Any, Mapping

from semacad_core.conversation import AppHelpContext
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.protocol import ProviderContext, SemaRef, SCHEMA_VERSION
from semacad_core.strict import reject_unknown, require_fields, require_mapping, require_string

from .keychain import CredentialStore
from .providers import (
    DEFAULT_REASONING_EFFORT,
    SUPPORTED_REASONING_EFFORTS,
    DeepSeekProvider,
    PreviewMockProvider,
)


class AgentRuntimeService:
    ALLOWED_METHODS = frozenset(
        {
            "hello",
            "credential.put",
            "credential.status",
            "credential.delete",
            "provider.turn",
            "provider.plan",
        }
    )

    def __init__(self, credentials: CredentialStore, providers: Mapping[str, Any] | None = None) -> None:
        self.credentials = credentials
        self.providers = dict(
            providers
            or {
                "deepseek": DeepSeekProvider(),
                "openai": PreviewMockProvider("OpenAI"),
                "anthropic": PreviewMockProvider("Anthropic"),
            }
        )

    def dispatch(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        if method not in self.ALLOWED_METHODS:
            raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported Agent Runtime method: {method}")
        handler = getattr(self, "_" + method.replace(".", "_"))
        return handler(dict(params))

    @staticmethod
    def _hello(params: Mapping[str, Any]) -> dict[str, Any]:
        reject_unknown(params, {"clientVersion", "protocolVersion"}, "hello params")
        require_fields(params, {"clientVersion", "protocolVersion"}, "hello params")
        if params["protocolVersion"] != SCHEMA_VERSION:
            raise SemaError(ErrorCode.VERSION_MISMATCH, "Agent Runtime protocol mismatch")
        return {
            "agentRuntimeVersion": "0.2.0",
            "protocolVersion": SCHEMA_VERSION,
            "providerNetwork": ["deepseek"],
        }

    def _credential_put(self, params: Mapping[str, Any]) -> dict[str, Any]:
        reject_unknown(params, {"provider", "secret"}, "credential.put params")
        require_fields(params, {"provider", "secret"}, "credential.put params")
        provider = self._provider_name(params["provider"])
        secret = require_string(params["secret"], "credential.put.secret")
        self.credentials.put(provider, secret)
        return {"provider": provider, "configured": True}

    def _credential_status(self, params: Mapping[str, Any]) -> dict[str, Any]:
        reject_unknown(params, {"provider"}, "credential.status params")
        require_fields(params, {"provider"}, "credential.status params")
        provider = self._provider_name(params["provider"])
        return {"provider": provider, "configured": self.credentials.get(provider) is not None}

    def _credential_delete(self, params: Mapping[str, Any]) -> dict[str, Any]:
        reject_unknown(params, {"provider"}, "credential.delete params")
        require_fields(params, {"provider"}, "credential.delete params")
        provider = self._provider_name(params["provider"])
        self.credentials.delete(provider)
        return {"provider": provider, "configured": False}

    def _provider_plan(self, params: Mapping[str, Any]) -> dict[str, Any]:
        allowed = {"provider", "prompt", "context", "thinking", "reasoningEffort"}
        reject_unknown(params, allowed, "provider.plan params")
        require_fields(params, {"provider", "prompt", "context"}, "provider.plan params")
        provider_name = self._provider_name(params["provider"])
        context = self._provider_context(require_mapping(params["context"], "provider.plan.context"))
        thinking = params.get("thinking", True)
        if thinking is not True:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "provider.plan Thinking must be enabled")
        reasoning_effort = params.get("reasoningEffort", DEFAULT_REASONING_EFFORT)
        if not isinstance(reasoning_effort, str) or reasoning_effort not in SUPPORTED_REASONING_EFFORTS:
            raise SemaError(
                ErrorCode.INVALID_SCHEMA,
                "provider.plan.reasoningEffort must be low, high, or max",
            )
        reply = self.providers[provider_name].plan(
            api_key=self.credentials.get(provider_name) or "",
            prompt=require_string(params["prompt"], "provider.plan.prompt"),
            context=context,
            thinking=thinking,
            reasoning_effort=reasoning_effort,
        )
        return {
            "candidatePlan": reply.candidate_plan.to_dict(),
            "model": reply.model,
        }

    def _provider_turn(self, params: Mapping[str, Any]) -> dict[str, Any]:
        allowed = {
            "provider",
            "prompt",
            "history",
            "appHelpContext",
            "reasoningEffort",
        }
        reject_unknown(params, allowed, "provider.turn params")
        require_fields(
            params,
            {"provider", "prompt", "history", "appHelpContext", "reasoningEffort"},
            "provider.turn params",
        )
        provider_name = self._provider_name(params["provider"])
        history = params["history"]
        if not isinstance(history, list) or not all(isinstance(item, dict) for item in history):
            raise SemaError(
                ErrorCode.INVALID_SCHEMA,
                "provider.turn.history must be an array of visible messages",
            )
        reasoning_effort = params["reasoningEffort"]
        if not isinstance(reasoning_effort, str) or reasoning_effort not in SUPPORTED_REASONING_EFFORTS:
            raise SemaError(
                ErrorCode.INVALID_SCHEMA,
                "provider.turn.reasoningEffort must be low, high, or max",
            )
        app_help_context = AppHelpContext.from_dict(params["appHelpContext"])
        reply = self.providers[provider_name].turn(
            api_key=self.credentials.get(provider_name) or "",
            prompt=require_string(params["prompt"], "provider.turn.prompt"),
            app_help_context=app_help_context,
            messages=history,
            reasoning_effort=reasoning_effort,
        )
        return {"result": reply.result.to_dict(), "model": reply.model}

    def _provider_name(self, value: Any) -> str:
        name = require_string(value, "provider")
        if name not in self.providers:
            raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported provider: {name}")
        return name

    @staticmethod
    def _provider_context(value: Mapping[str, Any]) -> ProviderContext:
        allowed = {
            "schemaVersion", "taskId", "documentInstanceId", "baseRevision", "objects",
            "boundRefs", "capabilities", "disclosureCategories",
        }
        reject_unknown(value, allowed, "ProviderContext")
        require_fields(value, allowed, "ProviderContext")
        if value["schemaVersion"] != SCHEMA_VERSION:
            raise SemaError(ErrorCode.VERSION_MISMATCH, "ProviderContext schema mismatch")
        objects = value["objects"]
        refs = value["boundRefs"]
        capabilities = value["capabilities"]
        categories = value["disclosureCategories"]
        if not isinstance(objects, list) or not all(isinstance(item, dict) for item in objects):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "ProviderContext.objects must be objects")
        if not isinstance(refs, list) or not isinstance(capabilities, list) or not isinstance(categories, list):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "ProviderContext arrays are invalid")
        revision = value["baseRevision"]
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "ProviderContext.baseRevision is invalid")
        return ProviderContext(
            task_id=require_string(value["taskId"], "ProviderContext.taskId"),
            document_instance_id=require_string(value["documentInstanceId"], "ProviderContext.documentInstanceId"),
            base_revision=revision,
            objects=tuple(objects),
            bound_refs=tuple(SemaRef.from_dict(item) for item in refs),
            capabilities=tuple(require_string(item, "ProviderContext.capability") for item in capabilities),
            disclosure_categories=tuple(require_string(item, "ProviderContext.disclosureCategory") for item in categories),
        )
