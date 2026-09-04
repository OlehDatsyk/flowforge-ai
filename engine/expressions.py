"""
FlowForge AI - Safe expression / data-mapping engine.

Supports a restricted "{{ path.to.value }}" template syntax only. There is
NO eval(), NO exec(), and no arbitrary code execution of any kind. A
resolved path may only walk through dictionaries, lists (via numeric
index), dataclass-free plain Python objects produced by the engine itself.

Approved top-level roots:
    trigger      -> the data that started the workflow
    nodes        -> {node_id: {"output": ..., "status": ...}} for completed nodes
    variables    -> workflow-scoped variables set via Set Variable nodes
    workflow     -> {"id": ..., "name": ...}
    secrets      -> environment-backed secrets (never returned to the frontend)

Any other root, or a path that fails to resolve, raises ExpressionError
with a clear message -- workflows fail validation/execution loudly rather
than silently producing None.
"""
from __future__ import annotations

import re
from typing import Any

EXPR_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_\.\[\]]+)\s*\}\}")
SEGMENT_PATTERN = re.compile(r"([a-zA-Z0-9_]+)|\[(\d+)\]")

ALLOWED_ROOTS = {"trigger", "nodes", "variables", "workflow", "secrets"}


class ExpressionError(Exception):
    pass


def _split_path(path: str) -> list[str]:
    segments: list[str] = []
    for m in SEGMENT_PATTERN.finditer(path):
        if m.group(1) is not None:
            segments.append(m.group(1))
        elif m.group(2) is not None:
            segments.append(m.group(2))
    return segments


def resolve_path(path: str, scope: dict[str, Any]) -> Any:
    segments = _split_path(path)
    if not segments:
        raise ExpressionError(f"Invalid expression path: '{path}'")

    root = segments[0]
    if root not in ALLOWED_ROOTS:
        raise ExpressionError(
            f"Expression root '{root}' is not permitted. Allowed roots: {sorted(ALLOWED_ROOTS)}"
        )

    current: Any = scope.get(root, {})
    for seg in segments[1:]:
        if current is None:
            raise ExpressionError(f"Cannot resolve '{path}': encountered null before reaching the end.")
        if isinstance(current, dict):
            if seg not in current:
                raise ExpressionError(f"Cannot resolve '{path}': key '{seg}' not found.")
            current = current[seg]
        elif isinstance(current, (list, tuple)):
            try:
                idx = int(seg)
            except ValueError:
                raise ExpressionError(f"Cannot resolve '{path}': expected numeric index, got '{seg}'.")
            if idx < 0 or idx >= len(current):
                raise ExpressionError(f"Cannot resolve '{path}': index {idx} out of range.")
            current = current[idx]
        else:
            raise ExpressionError(f"Cannot resolve '{path}': '{seg}' is not a valid path into a scalar value.")
    return current


def contains_expression(value: str) -> bool:
    return bool(EXPR_PATTERN.search(value))


def resolve_string(template: str, scope: dict[str, Any], strict: bool = True) -> Any:
    """Resolve a string containing `{{ ... }}` expressions.

    If the ENTIRE string is a single expression, the resolved native value
    (dict/list/number/bool/etc.) is returned. Otherwise all expressions are
    stringified and substituted inline, returning a string.
    """
    matches = list(EXPR_PATTERN.finditer(template))
    if not matches:
        return template

    if len(matches) == 1 and matches[0].span() == (0, len(template)):
        path = matches[0].group(1)
        try:
            return resolve_path(path, scope)
        except ExpressionError:
            if strict:
                raise
            return None

    def _sub(m: re.Match) -> str:
        try:
            val = resolve_path(m.group(1), scope)
        except ExpressionError:
            if strict:
                raise
            return ""
        if isinstance(val, (dict, list)):
            import json

            return json.dumps(val)
        return str(val)

    return EXPR_PATTERN.sub(_sub, template)


def resolve_value(value: Any, scope: dict[str, Any], strict: bool = True) -> Any:
    """Recursively resolve expressions inside a config value (str/dict/list)."""
    if isinstance(value, str):
        return resolve_string(value, scope, strict=strict)
    if isinstance(value, dict):
        return {k: resolve_value(v, scope, strict=strict) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_value(v, scope, strict=strict) for v in value]
    return value


def find_expressions(value: Any) -> list[str]:
    """Recursively collect every expression path referenced in a config
    value, used by the validator to check referenced nodes/variables exist."""
    found: list[str] = []
    if isinstance(value, str):
        found.extend(m.group(1) for m in EXPR_PATTERN.finditer(value))
    elif isinstance(value, dict):
        for v in value.values():
            found.extend(find_expressions(v))
    elif isinstance(value, list):
        for v in value:
            found.extend(find_expressions(v))
    return found
