from __future__ import annotations

import json
from typing import Mapping

from .conversation import sanitize_visible_message
from .protocol import CandidatePlan


def _revision_prompt(
    *,
    task_id: str,
    original_prompt: str,
    previous_plan: CandidatePlan | None,
    revision: Mapping[str, object],
) -> str:
    """Build a provider-visible revision request without private model state."""

    payload = {
        "instruction": (
            "Revise the candidate plan for the same task. Re-read the complete original "
            "request and the previous safe candidate before applying this revision. Do not "
            "claim that local Shadow, approval, commit, save, or export has happened."
        ),
        "taskId": task_id,
        "originalRequest": sanitize_visible_message(original_prompt),
        "previousCandidatePlan": previous_plan.to_dict() if previous_plan is not None else None,
        "revision": {
            str(key): sanitize_visible_message(value) if isinstance(value, str) else value
            for key, value in revision.items()
        },
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def build_user_plan_revision_prompt(
    *,
    task_id: str,
    original_prompt: str,
    previous_plan: CandidatePlan | None,
    feedback: str,
) -> str:
    if not feedback.strip():
        raise ValueError("revision feedback must not be empty")
    return _revision_prompt(
        task_id=task_id,
        original_prompt=original_prompt,
        previous_plan=previous_plan,
        revision={"kind": "user_feedback", "feedback": feedback},
    )


def build_harness_plan_revision_prompt(
    *,
    task_id: str,
    original_prompt: str,
    previous_plan: CandidatePlan,
    phase: str,
    code: str,
    message: str,
    revision: int,
    maximum_revisions: int,
) -> str:
    return _revision_prompt(
        task_id=task_id,
        original_prompt=original_prompt,
        previous_plan=previous_plan,
        revision={
            "kind": "harness_diagnostic",
            "phase": phase,
            "code": code,
            "message": message,
            "revision": revision,
            "maximumRevisions": maximum_revisions,
        },
    )
