"""
FlowForge AI - AI Workflow Assistant.

Lets a user describe a workflow in plain English and get back a PROPOSED
workflow definition that uses ONLY registered node types. The AI never
invents executable code or unsupported integrations -- the registry is
included in the prompt as the exhaustive list of what's available, and
the proposal is validated with the same `validate_workflow()` used for
real workflows before it is ever shown as "ready to create". Nothing is
saved until the user explicitly clicks Create Workflow.
"""
from __future__ import annotations

import json
from typing import Any

from ai.base import SAFETY_PREAMBLE
from ai.router import call as ai_call
from engine.registry import registry
from engine.validator import validate_workflow
from schemas import WorkflowDefinition

GENERATOR_SCHEMA = {
    "workflow_name": "string",
    "reasoning": "string",
    "nodes": "array of {id, type, name, config} objects",
    "edges": "array of {id, source_node, source_port, target_node, target_port} objects",
    "unsupported_requirements": "array of strings describing anything requested that FlowForge cannot currently do",
}


def _registry_summary() -> str:
    lines = []
    for t in registry.all():
        ports_out = ", ".join(p.id for p in t.output_ports) or "(none)"
        lines.append(f"- type=\"{t.type}\" ({t.display_name}, category={t.category}): {t.description} Output ports: {ports_out}.")
    return "\n".join(lines)


async def generate_workflow(description: str) -> dict[str, Any]:
    system = (
        SAFETY_PREAMBLE
        + "\n\nYou are the FlowForge AI Workflow Assistant. You design workflow graphs for FlowForge AI, "
        "a visual workflow automation platform. You may ONLY use the following registered node types -- "
        "never invent a new node type, never propose writing/executing code, and never propose an "
        "integration that isn't listed below. If the user asks for something unsupported (e.g. Slack, "
        "Gmail, a database you don't have access to), list it under unsupported_requirements instead of "
        "inventing a node for it.\n\nAvailable node types:\n" + _registry_summary() + "\n\n"
        "Rules: every workflow must start with exactly one trigger node (manual_trigger, webhook_trigger, "
        "or schedule_trigger) with no incoming edges. condition nodes have output ports 'true' and 'false'. "
        "switch nodes have one output port per case, named 'case_<lowercase_case_with_underscores>', plus "
        "'default'. All other nodes have a single output port 'out' and a single input port 'in'. Respond "
        "ONLY with the requested JSON object."
    )

    outcome = await ai_call(
        provider="automatic",
        system=system,
        prompt=f"Design a FlowForge workflow for this request:\n\n{description}",
        structured_schema=GENERATOR_SCHEMA,
    )

    if not outcome.success:
        return {"success": False, "error": outcome.error or "AI provider failed."}

    structured = outcome.result.structured or {}
    nodes = structured.get("nodes", [])
    edges = structured.get("edges", [])

    # Normalize into our schema shape (position is required by NodeDef; the
    # AI doesn't need to think about canvas layout, so we lay nodes out in
    # a simple left-to-right line here).
    normalized_nodes = []
    for i, n in enumerate(nodes):
        if not isinstance(n, dict) or "id" not in n or "type" not in n:
            continue
        normalized_nodes.append(
            {
                "id": str(n["id"]),
                "type": str(n["type"]),
                "name": str(n.get("name", n["type"])),
                "position": {"x": 80 + i * 240, "y": 200},
                "config": n.get("config") or {},
            }
        )
    normalized_edges = []
    for i, e in enumerate(edges):
        if not isinstance(e, dict):
            continue
        if not all(k in e for k in ("source_node", "target_node")):
            continue
        normalized_edges.append(
            {
                "id": str(e.get("id", f"e{i}")),
                "source_node": str(e["source_node"]),
                "source_port": str(e.get("source_port", "out")),
                "target_node": str(e["target_node"]),
                "target_port": str(e.get("target_port", "in")),
            }
        )

    proposed_definition = {"nodes": normalized_nodes, "edges": normalized_edges, "variables": {}}

    try:
        parsed_definition = WorkflowDefinition(**proposed_definition)
        validation = validate_workflow(parsed_definition)
    except Exception as exc:
        validation = None
        validation_dict = {"valid": False, "errors": [f"AI proposal could not be parsed: {exc}"], "warnings": []}
    else:
        validation_dict = validation.to_dict()

    return {
        "success": True,
        "workflow_name": structured.get("workflow_name", "AI Generated Workflow"),
        "reasoning": structured.get("reasoning", ""),
        "unsupported_requirements": structured.get("unsupported_requirements", []),
        "definition": proposed_definition,
        "validation": validation_dict,
        "provider_used": outcome.provider_used,
        "fallback_used": outcome.fallback_used,
    }


async def review_workflow(definition: WorkflowDefinition, workflow_name: str) -> dict[str, Any]:
    system = (
        SAFETY_PREAMBLE
        + "\n\nYou are the FlowForge AI Workflow Reviewer. Review the given workflow definition (nodes + edges "
        "JSON) for a visual automation platform. Identify: missing error handling, redundant nodes, "
        "potentially inefficient calls, missing conditions, potential security concerns, and poor data "
        "mapping. Do not propose changes to the workflow yourself -- only describe issues and suggestions "
        "as a structured list. This is read-only feedback; nothing you say modifies the workflow."
    )
    definition_json = json.dumps({"nodes": [n.model_dump() for n in definition.nodes], "edges": [e.model_dump() for e in definition.edges]})

    outcome = await ai_call(
        provider="automatic",
        system=system,
        prompt=f"Workflow name: {workflow_name}\n\nWorkflow definition:\n{definition_json}",
        structured_schema={"summary": "string", "issues": "array of {severity, area, message} objects"},
    )
    if not outcome.success:
        return {"success": False, "error": outcome.error or "AI provider failed."}

    structured = outcome.result.structured or {}
    return {
        "success": True,
        "summary": structured.get("summary", ""),
        "issues": structured.get("issues", []),
        "provider_used": outcome.provider_used,
        "fallback_used": outcome.fallback_used,
    }
