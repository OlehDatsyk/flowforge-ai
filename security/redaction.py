"""
FlowForge AI - Centralized secret redaction utility.

Used before anything is written to execution logs, node execution
summaries, debug nodes, or API responses. Redacts by key-name pattern,
recursively, through dicts and lists.
"""
from __future__ import annotations

import re
from typing import Any

SENSITIVE_KEY_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"authorization",
        r"api[_-]?key",
        r"apikey",
        r"token",
        r"secret",
        r"password",
        r"passwd",
        r"cookie",
        r"credential",
        r"private[_-]?key",
        r"access[_-]?key",
        r"client[_-]?secret",
    ]
]

REDACTED_VALUE = "[REDACTED]"
MAX_STRING_PREVIEW = 4000


def is_sensitive_key(key: str) -> bool:
    return any(p.search(key) for p in SENSITIVE_KEY_PATTERNS)


def redact(value: Any, _depth: int = 0) -> Any:
    """Recursively redact sensitive keys from a JSON-like structure."""
    if _depth > 12:
        return "[TRUNCATED]"

    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if is_sensitive_key(str(k)):
                out[k] = REDACTED_VALUE
            else:
                out[k] = redact(v, _depth + 1)
        return out

    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value]

    if isinstance(value, str) and len(value) > MAX_STRING_PREVIEW:
        return value[:MAX_STRING_PREVIEW] + "... [truncated]"

    return value


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    return {k: (REDACTED_VALUE if is_sensitive_key(k) else v) for k, v in headers.items()}
