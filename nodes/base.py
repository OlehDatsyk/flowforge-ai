"""
FlowForge AI - Base node interface.

Every node executor implements this common interface. The workflow engine
never contains type-specific logic -- it only calls `validate_config()` and
`execute()` on whatever executor the NodeRegistry resolves for a node's
`type`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from engine.context import WorkflowExecutionContext


@dataclass
class NodeError:
    code: str
    message: str
    node_id: str = ""
    retryable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "node_id": self.node_id, "retryable": self.retryable}


class NodeExecutionError(Exception):
    def __init__(self, code: str, message: str, retryable: bool = False):
        self.code = code
        self.message = message
        self.retryable = retryable
        super().__init__(message)


@dataclass
class NodeResult:
    status: str  # success | failed
    output: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    error: NodeError | None = None
    # which output ports are "active" for downstream branch resolution.
    # Defaults to the single "out" port; branching nodes (condition/switch)
    # override this to e.g. {"true"} or {"false"} or {"case_sales"}.
    active_ports: set[str] = field(default_factory=lambda: {"out"})


class BaseNode:
    """Subclass and register an instance/class via NodeRegistry."""

    async def execute(
        self,
        context: WorkflowExecutionContext,
        node_id: str,
        config: dict[str, Any],
        raw_config: dict[str, Any],
        inputs: dict[str, Any],
    ) -> NodeResult:
        raise NotImplementedError

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        """Static validation of a node's configuration. Returns a list of
        human-readable error strings (empty list = valid)."""
        return []
