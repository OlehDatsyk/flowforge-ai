"""
FlowForge AI - Workflow validation.

Runs entirely statically (no execution) before a workflow is allowed to
run. Checks structural graph validity, per-node configuration, edge
legality, and that every expression referenced in the workflow points at
a node/variable that actually exists.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from engine.expressions import find_expressions
from engine.graph import WorkflowGraph
from engine.registry import registry
from schemas import WorkflowDefinition


@dataclass
class ValidationResult:
    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"valid": self.valid, "errors": self.errors, "warnings": self.warnings}


def validate_workflow(definition: WorkflowDefinition) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    nodes = definition.nodes
    edges = definition.edges

    if not nodes:
        errors.append("Workflow has no nodes.")
        return ValidationResult(False, errors, warnings)

    node_ids = [n.id for n in nodes]
    if len(node_ids) != len(set(node_ids)):
        errors.append("Duplicate node IDs found in workflow.")

    node_by_id = {n.id: n for n in nodes}

    # 1. Every node type must be registered
    trigger_nodes = []
    for n in nodes:
        type_def = registry.get(n.type)
        if type_def is None:
            errors.append(f"Node '{n.id}' has unknown type '{n.type}'.")
            continue
        if type_def.is_trigger:
            trigger_nodes.append(n.id)
        # per-node config validation
        executor = type_def.executor_cls() if type_def.executor_cls else None
        if executor:
            for err in executor.validate_config(n.config):
                errors.append(f"Node '{n.name or n.id}' ({n.type}): {err}")

    if not trigger_nodes:
        errors.append("Workflow must contain at least one trigger node.")

    # 2. Edge validation
    seen_edges: set[tuple] = set()
    for e in edges:
        if e.source_node not in node_by_id:
            errors.append(f"Edge '{e.id}' references unknown source node '{e.source_node}'.")
            continue
        if e.target_node not in node_by_id:
            errors.append(f"Edge '{e.id}' references unknown target node '{e.target_node}'.")
            continue
        if e.source_node == e.target_node:
            errors.append(f"Node '{e.source_node}' cannot connect to itself.")
        target_type = registry.get(node_by_id[e.target_node].type)
        if target_type and target_type.is_trigger:
            errors.append(f"Trigger node '{e.target_node}' cannot have an incoming connection.")
        key = (e.source_node, e.source_port, e.target_node, e.target_port)
        if key in seen_edges:
            errors.append(
                f"Duplicate edge from '{e.source_node}:{e.source_port}' to '{e.target_node}:{e.target_port}'."
            )
        seen_edges.add(key)

        # Validate ports exist on the registered node types
        source_type = registry.get(node_by_id[e.source_node].type)
        if source_type:
            valid_out = {p.id for p in source_type.output_ports}
            if e.source_port not in valid_out and not valid_out == set():
                # allow dynamic ports for switch (case_*) - only warn otherwise
                if source_type.type != "switch":
                    errors.append(
                        f"Edge '{e.id}': node '{e.source_node}' has no output port '{e.source_port}'."
                    )
        if target_type:
            valid_in = {p.id for p in target_type.input_ports}
            if e.target_port not in valid_in:
                errors.append(f"Edge '{e.id}': node '{e.target_node}' has no input port '{e.target_port}'.")

    # 3. Cycle detection
    try:
        graph = WorkflowGraph(nodes, edges)
    except Exception as exc:  # pragma: no cover
        errors.append(f"Could not build graph: {exc}")
        return ValidationResult(False, errors, warnings)

    cycle = graph.detect_cycle()
    if cycle:
        errors.append("Workflow contains a circular dependency: " + " -> ".join(cycle))

    # 4. Expression reference validation - every {{nodes.X...}} must refer
    # to a node id that exists in this workflow.
    for n in nodes:
        exprs = find_expressions(n.config)
        for path in exprs:
            parts = path.split(".")
            root = parts[0]
            if root not in {"trigger", "nodes", "variables", "workflow", "secrets"}:
                errors.append(f"Node '{n.id}': expression root '{root}' is not permitted ({{{{{path}}}}}).")
                continue
            if root == "nodes":
                if len(parts) < 2:
                    errors.append(f"Node '{n.id}': expression '{{{{{path}}}}}' is missing a node id.")
                elif parts[1] not in node_by_id:
                    errors.append(
                        f"Node '{n.id}': expression references unknown node '{parts[1]}' ({{{{{path}}}}})."
                    )

    # 5. Orphaned non-trigger nodes (warning only)
    for n in nodes:
        type_def = registry.get(n.type)
        if type_def and not type_def.is_trigger and not graph.dependencies(n.id):
            warnings.append(f"Node '{n.name or n.id}' has no incoming connection and will never run.")

    valid = len(errors) == 0
    return ValidationResult(valid, errors, warnings)
