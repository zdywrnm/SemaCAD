from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .errors import ErrorCode, SemaError
from .protocol import ProviderContext, SemaRef, SemaSnapshot


@dataclass(frozen=True, slots=True)
class DisclosurePolicy:
    object_names: frozenset[str]
    property_names: Mapping[str, frozenset[str]]
    include_expressions: bool = False
    include_shape_summary: bool = False
    include_operation_contracts: bool = False


def build_provider_context(
    snapshot: SemaSnapshot,
    task_id: str,
    bound_refs: tuple[SemaRef, ...],
    capabilities: tuple[str, ...],
    policy: DisclosurePolicy,
) -> ProviderContext:
    by_name = {item.name: item for item in snapshot.objects}
    requested = set(policy.object_names)
    for reference in bound_refs:
        if reference.document_instance_id != snapshot.document_instance_id:
            raise SemaError(ErrorCode.STALE_BASE, "reference belongs to another document")
        if reference.base_revision != snapshot.base_revision:
            raise SemaError(ErrorCode.STALE_BASE, "reference belongs to another revision")
        if reference.object_name:
            requested.add(reference.object_name)

    # Identity and dependencies may be disclosed, but parameter values require
    # explicit per-object property allowlists.
    queue = list(requested)
    while queue:
        name = queue.pop()
        item = by_name.get(name)
        if item is None:
            raise SemaError(ErrorCode.REF_NOT_FOUND, f"provider context object not found: {name}")
        for dependency in item.dependencies:
            if dependency not in requested:
                requested.add(dependency)
                queue.append(dependency)

    objects: list[dict[str, object]] = []
    categories = {"object.identity"}
    if policy.include_operation_contracts:
        categories.add("capability.operationContracts")
    if bound_refs:
        categories.add("selection.references")
    for name in sorted(requested):
        item = by_name[name]
        allowed_properties = policy.property_names.get(name, frozenset())
        disclosed: dict[str, object] = {
            "bodyName": item.body_name,
            "dependencies": list(item.dependencies),
            "label": item.label,
            "name": item.name,
            "typeId": item.type_id,
        }
        properties = {
            key: value for key, value in item.properties.items() if key in allowed_properties
        }
        if properties:
            disclosed["properties"] = properties
            categories.add("parameters")
        if policy.include_expressions and item.expressions:
            disclosed["expressions"] = dict(item.expressions)
            categories.add("expressions")
        if policy.include_shape_summary and item.shape_summary is not None:
            disclosed["shapeSummary"] = dict(item.shape_summary)
            categories.add("shape.summary")
        if item.diagnostics:
            disclosed["diagnostics"] = list(item.diagnostics)
            categories.add("diagnostics")
        objects.append(disclosed)

    return ProviderContext(
        task_id=task_id,
        document_instance_id=snapshot.document_instance_id,
        base_revision=snapshot.base_revision,
        objects=tuple(objects),
        bound_refs=bound_refs,
        capabilities=capabilities,
        disclosure_categories=tuple(sorted(categories)),
    )
