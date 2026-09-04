"""
FlowForge AI - Data nodes: Input Data, Set Variable, Transform Data,
JSON Parser, Text Formatter.

All transformations here are explicit, whitelisted operations -- there is
no arbitrary code execution anywhere in this file.
"""
from __future__ import annotations

import json
from typing import Any

from engine.context import WorkflowExecutionContext
from engine.registry import NodeTypeDef, PortDef, registry
from nodes.base import BaseNode, NodeExecutionError, NodeResult


def _coerce(value: Any, field_type: str) -> Any:
    try:
        if field_type == "number":
            return float(value) if not isinstance(value, (int, float)) else value
        if field_type == "boolean":
            if isinstance(value, bool):
                return value
            return str(value).strip().lower() in ("true", "1", "yes", "on")
        if field_type == "json":
            return json.loads(value) if isinstance(value, str) else value
        return value
    except Exception:
        return value


class InputDataNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        errors = []
        for f in config.get("fields", []):
            if not f.get("name"):
                errors.append("Every input field must have a name.")
        return errors

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        fields = config.get("fields", [])
        output = {}
        for f in fields:
            name = f.get("name")
            if not name:
                continue
            output[name] = _coerce(f.get("value"), f.get("type", "text"))
        return NodeResult(status="success", output=output)


class SetVariableNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        if not config.get("variable_name"):
            return ["Set Variable requires a variable name."]
        return []

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        name = config.get("variable_name")
        value = config.get("value")
        context.variables[name] = value
        return NodeResult(status="success", output={"variable_name": name, "value": value})


TRANSFORM_OPS = {
    "rename_field",
    "select_fields",
    "remove_fields",
    "add_constant_field",
    "string_to_number",
    "number_to_string",
    "join_text",
    "extract_json_path",
}


class TransformDataNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        errors = []
        for op in config.get("operations", []):
            if op.get("op") not in TRANSFORM_OPS:
                errors.append(f"Unknown transform operation '{op.get('op')}'.")
        return errors

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        data = config.get("input")
        if not isinstance(data, dict):
            data = {"value": data}
        data = dict(data)

        for op in config.get("operations", []):
            kind = op.get("op")
            try:
                if kind == "rename_field":
                    src, dst = op.get("from"), op.get("to")
                    if src in data:
                        data[dst] = data.pop(src)
                elif kind == "select_fields":
                    keep = set(op.get("fields", []))
                    data = {k: v for k, v in data.items() if k in keep}
                elif kind == "remove_fields":
                    for k in op.get("fields", []):
                        data.pop(k, None)
                elif kind == "add_constant_field":
                    data[op.get("field")] = op.get("value")
                elif kind == "string_to_number":
                    field = op.get("field")
                    if field in data:
                        data[field] = float(data[field])
                elif kind == "number_to_string":
                    field = op.get("field")
                    if field in data:
                        data[field] = str(data[field])
                elif kind == "join_text":
                    fields = op.get("fields", [])
                    sep = op.get("separator", " ")
                    data[op.get("target", "joined")] = sep.join(str(data.get(f, "")) for f in fields)
                elif kind == "extract_json_path":
                    path = op.get("path", "")
                    cur: Any = data
                    for part in [p for p in path.split(".") if p]:
                        if isinstance(cur, dict):
                            cur = cur.get(part)
                        elif isinstance(cur, list) and part.isdigit():
                            idx = int(part)
                            cur = cur[idx] if idx < len(cur) else None
                        else:
                            cur = None
                    data[op.get("target", "extracted")] = cur
            except Exception as exc:
                raise NodeExecutionError("TRANSFORM_ERROR", f"Transform operation '{kind}' failed: {exc}", retryable=False)

        return NodeResult(status="success", output=data)


class JSONParserNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        raw = config.get("input", "")
        if isinstance(raw, (dict, list)):
            return NodeResult(status="success", output={"data": raw})
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError) as exc:
            raise NodeExecutionError("INVALID_JSON", f"Could not parse JSON: {exc}", retryable=False)
        return NodeResult(status="success", output={"data": parsed})


class TextFormatterNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        text = str(config.get("input", ""))
        op = config.get("operation", "trim")

        if op == "uppercase":
            result = text.upper()
        elif op == "lowercase":
            result = text.lower()
        elif op == "trim":
            result = text.strip()
        elif op == "replace":
            result = text.replace(str(config.get("find", "")), str(config.get("replace_with", "")))
        elif op == "prefix":
            result = str(config.get("prefix", "")) + text
        elif op == "suffix":
            result = text + str(config.get("suffix", ""))
        elif op == "template":
            result = config.get("template", "").replace("{{value}}", text)
        else:
            result = text

        return NodeResult(status="success", output={"text": result})


def register() -> None:
    registry.register(
        NodeTypeDef(
            type="input_data",
            display_name="Input Data",
            category="Data",
            description="Defines structured text/number/boolean/JSON fields as workflow input.",
            icon="database",
            input_ports=[PortDef("in", "In")],
            output_ports=[PortDef("out", "Out")],
            config_schema=[
                {"key": "fields", "label": "Fields", "type": "field_list", "default": [], "required": False},
            ],
            executor_cls=InputDataNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="set_variable",
            display_name="Set Variable",
            category="Data",
            description="Stores a value in the workflow execution context under a variable name.",
            icon="tag",
            config_schema=[
                {"key": "variable_name", "label": "Variable Name", "type": "text", "required": True},
                {"key": "value", "label": "Value", "type": "text", "required": True,
                 "help": "May contain {{expressions}}."},
            ],
            executor_cls=SetVariableNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="transform_data",
            display_name="Transform Data",
            category="Data",
            description="Applies whitelisted transformations: rename, select, remove, join, constant field, type conversion, JSON path extraction.",
            icon="shuffle",
            config_schema=[
                {"key": "input", "label": "Input Object", "type": "json", "required": True},
                {"key": "operations", "label": "Operations", "type": "transform_ops", "default": [], "required": False},
            ],
            executor_cls=TransformDataNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="json_parser",
            display_name="JSON Parser",
            category="Data",
            description="Parses a JSON string into a validated JSON object, failing safely on invalid input.",
            icon="braces",
            config_schema=[
                {"key": "input", "label": "JSON String", "type": "textarea", "required": True},
            ],
            executor_cls=JSONParserNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="text_formatter",
            display_name="Text Formatter",
            category="Data",
            description="Uppercase, lowercase, trim, replace, prefix, suffix, or template a piece of text.",
            icon="type",
            config_schema=[
                {"key": "input", "label": "Input Text", "type": "textarea", "required": True},
                {"key": "operation", "label": "Operation", "type": "select", "required": True,
                 "options": ["uppercase", "lowercase", "trim", "replace", "prefix", "suffix", "template"], "default": "trim"},
                {"key": "find", "label": "Find (replace only)", "type": "text", "required": False},
                {"key": "replace_with", "label": "Replace With (replace only)", "type": "text", "required": False},
                {"key": "prefix", "label": "Prefix (prefix only)", "type": "text", "required": False},
                {"key": "suffix", "label": "Suffix (suffix only)", "type": "text", "required": False},
                {"key": "template", "label": "Template (template only, use {{value}})", "type": "text", "required": False},
            ],
            executor_cls=TextFormatterNode,
        )
    )
