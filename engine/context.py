"""
FlowForge AI - Per-execution workflow context.

A fresh WorkflowExecutionContext is created for every workflow run. There
is deliberately no global/module-level execution state anywhere in the
engine -- everything a running workflow needs lives on its own context
instance, which makes concurrent executions of the same (or different)
workflows safe.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from timeutil import utcnow


@dataclass
class WorkflowExecutionContext:
    execution_id: str
    workflow_id: str
    workflow_name: str
    trigger_type: str
    trigger_input: dict[str, Any] = field(default_factory=dict)
    variables: dict[str, Any] = field(default_factory=dict)
    node_outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    node_status: dict[str, str] = field(default_factory=dict)
    active_output_ports: dict[str, set[str]] = field(default_factory=dict)
    status: str = "queued"
    started_at: dt.datetime = field(default_factory=utcnow)
    chain_depth: int = 0
    cancel_requested: bool = False
    secrets: dict[str, str] = field(default_factory=dict)

    def set_node_output(self, node_id: str, output: dict[str, Any]) -> None:
        self.node_outputs[node_id] = output

    def get_node_output(self, node_id: str) -> dict[str, Any] | None:
        return self.node_outputs.get(node_id)

    def to_expression_scope(self) -> dict[str, Any]:
        return {
            "trigger": self.trigger_input,
            "nodes": self.node_outputs,
            "variables": self.variables,
            "workflow": {"id": self.workflow_id, "name": self.workflow_name},
            "secrets": self.secrets,
        }
