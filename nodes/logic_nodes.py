"""
FlowForge AI - Logic nodes: Condition, Switch, Merge.

These nodes implement REAL branching. A Condition/Switch node's `active_ports`
tells the workflow engine which outgoing edges are "live" -- anything
downstream of an inactive port is marked SKIPPED, never executed.
"""
from __future__ import annotations

import re
from typing import Any

from engine.context import WorkflowExecutionContext
from engine.registry import NodeTypeDef, PortDef, registry
from nodes.base import BaseNode, NodeResult


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9_]", "_", str(value).strip().lower()) or "case"


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, (str, list, dict)):
        return len(value) == 0
    return False


OPERATORS = {
    "equals": lambda a, b: a == b,
    "not_equals": lambda a, b: a != b,
    "contains": lambda a, b: (str(b) in str(a)) if not isinstance(a, (list, dict)) else (b in a),
    "not_contains": lambda a, b: not ((str(b) in str(a)) if not isinstance(a, (list, dict)) else (b in a)),
    "greater_than": lambda a, b: float(a) > float(b),
    "less_than": lambda a, b: float(a) < float(b),
    "greater_than_or_equal": lambda a, b: float(a) >= float(b),
    "less_than_or_equal": lambda a, b: float(a) <= float(b),
    "is_empty": lambda a, b: _is_empty(a),
    "is_not_empty": lambda a, b: not _is_empty(a),
    "is_true": lambda a, b: bool(a) is True or str(a).lower() == "true",
    "is_false": lambda a, b: bool(a) is False or str(a).lower() == "false",
}


class ConditionNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        if config.get("operator") not in OPERATORS:
            return [f"Condition requires a valid operator. Got '{config.get('operator')}'."]
        return []

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        field_value = config.get("field")
        operator = config.get("operator", "equals")
        compare_value = config.get("value")
        fn = OPERATORS.get(operator, OPERATORS["equals"])
        try:
            outcome = bool(fn(field_value, compare_value))
        except (ValueError, TypeError):
            outcome = False
        port = "true" if outcome else "false"
        return NodeResult(
            status="success",
            output={"result": outcome, "field_value": field_value, "operator": operator},
            active_ports={port},
        )


class SwitchNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        value = config.get("field")
        cases = config.get("cases", [])
        matched = None
        for c in cases:
            if str(value).strip().lower() == str(c).strip().lower():
                matched = c
                break
        port = f"case_{_slug(matched)}" if matched is not None else "default"
        return NodeResult(
            status="success",
            output={"matched_case": matched, "value": value},
            active_ports={port},
        )


class MergeNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        mode = config.get("mode", "wait_all")
        merged: dict[str, Any] = {}
        contributors = []
        for dep_id, dep_result in inputs.items():
            if dep_result and dep_result.get("status") == "success":
                out = dep_result.get("output") or {}
                if isinstance(out, dict):
                    merged.update(out)
                else:
                    merged[dep_id] = out
                contributors.append(dep_id)
        return NodeResult(
            status="success",
            output=merged,
            metadata={"mode": mode, "contributors": contributors},
        )


def register() -> None:
    registry.register(
        NodeTypeDef(
            type="condition",
            display_name="Condition",
            category="Logic",
            description="Evaluates a field against a value using a real operator, branching to TRUE or FALSE.",
            icon="git-branch",
            output_ports=[PortDef("true", "TRUE"), PortDef("false", "FALSE")],
            config_schema=[
                {"key": "field", "label": "Field (value or {{expression}})", "type": "text", "required": True},
                {"key": "operator", "label": "Operator", "type": "select", "required": True,
                 "options": list(OPERATORS.keys()), "default": "equals"},
                {"key": "value", "label": "Compare Value", "type": "text", "required": False},
            ],
            executor_cls=ConditionNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="switch",
            display_name="Switch",
            category="Logic",
            description="Routes execution to one of several named branches based on matching a field's value.",
            icon="split",
            output_ports=[PortDef("default", "Default")],
            config_schema=[
                {"key": "field", "label": "Field (value or {{expression}})", "type": "text", "required": True},
                {"key": "cases", "label": "Cases", "type": "string_list", "default": [], "required": False,
                 "help": "Each case becomes an output port (e.g. 'refund' -> case_refund). Unmatched values route to Default."},
            ],
            executor_cls=SwitchNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="merge",
            display_name="Merge",
            category="Logic",
            description="Combines multiple branches back together. 'Wait for All' waits for every incoming branch to resolve; 'First Available' proceeds as soon as any branch is active.",
            icon="merge",
            input_ports=[PortDef("in", "In")],
            config_schema=[
                {"key": "mode", "label": "Mode", "type": "select", "required": True,
                 "options": ["wait_all", "first_available"], "default": "wait_all",
                 "help": "wait_all = Wait for All Required Inputs. first_available = First Available Input."},
            ],
            executor_cls=MergeNode,
        )
    )
