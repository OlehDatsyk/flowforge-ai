"""
FlowForge AI - Node Registry

Central registry mapping node "type" strings to their metadata and
executor implementation. The workflow engine resolves node behaviour
exclusively through this registry -- there is no giant if/elif chain
anywhere in the execution path.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Type


@dataclass
class PortDef:
    id: str
    label: str


@dataclass
class NodeTypeDef:
    type: str
    display_name: str
    category: str
    description: str
    icon: str = "gear"
    input_ports: list[PortDef] = field(default_factory=lambda: [PortDef("in", "In")])
    output_ports: list[PortDef] = field(default_factory=lambda: [PortDef("out", "Out")])
    config_schema: list[dict[str, Any]] = field(default_factory=list)
    executor_cls: Type | None = None
    is_trigger: bool = False

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "display_name": self.display_name,
            "category": self.category,
            "description": self.description,
            "icon": self.icon,
            "input_ports": [p.__dict__ for p in self.input_ports],
            "output_ports": [p.__dict__ for p in self.output_ports],
            "config_schema": self.config_schema,
            "is_trigger": self.is_trigger,
        }


class NodeRegistry:
    def __init__(self) -> None:
        self._types: dict[str, NodeTypeDef] = {}

    def register(self, definition: NodeTypeDef) -> None:
        self._types[definition.type] = definition

    def get(self, node_type: str) -> NodeTypeDef | None:
        return self._types.get(node_type)

    def require(self, node_type: str) -> NodeTypeDef:
        d = self.get(node_type)
        if d is None:
            raise KeyError(f"Unknown node type: {node_type}")
        return d

    def all(self) -> list[NodeTypeDef]:
        return list(self._types.values())

    def all_types(self) -> set[str]:
        return set(self._types.keys())

    def by_category(self) -> dict[str, list[NodeTypeDef]]:
        out: dict[str, list[NodeTypeDef]] = {}
        for d in self._types.values():
            out.setdefault(d.category, []).append(d)
        return out


registry = NodeRegistry()
