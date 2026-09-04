"""
FlowForge AI - Utility & Notification nodes: Delay, Output, Debug/Log,
Webhook Notification.
"""
from __future__ import annotations

import asyncio
import time

import httpx

from config import settings
from engine.context import WorkflowExecutionContext
from engine.registry import NodeTypeDef, PortDef, registry
from nodes.base import BaseNode, NodeExecutionError, NodeResult
from security.redaction import redact
from security.url_validator import validate_url


class DelayNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        seconds = float(config.get("seconds", 1) or 1)
        seconds = max(0.0, min(seconds, settings.MAX_DELAY_SECONDS))
        await asyncio.sleep(seconds)
        return NodeResult(status="success", output={"delayed_seconds": seconds})


class OutputNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        data = config.get("data")
        if data is None:
            # default to merging whatever this node's direct dependencies produced
            data = {}
            for dep_id, dep_result in inputs.items():
                if dep_result and dep_result.get("status") == "success" and isinstance(dep_result.get("output"), dict):
                    data.update(dep_result["output"])
        return NodeResult(status="success", output=data if isinstance(data, dict) else {"value": data})


class DebugLogNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        label = config.get("label", "Debug")
        data = redact(config.get("data"))
        return NodeResult(status="success", output={"label": label, "data": data})


class WebhookNotificationNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        if not config.get("url"):
            return ["Webhook Notification requires a target URL."]
        return []

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        url = str(config.get("url", ""))
        payload = config.get("payload") or {}
        headers = {str(k): str(v) for k, v in (config.get("headers") or {}).items()}
        headers.setdefault("Content-Type", "application/json")
        headers["X-FlowForge-Chain-Depth"] = str(context.chain_depth + 1)
        headers["X-FlowForge-Execution-Id"] = context.execution_id

        validation = validate_url(url)
        if not validation.allowed:
            raise NodeExecutionError("HTTP_SSRF_BLOCKED", f"Notification blocked: {validation.reason}", retryable=False)

        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
                resp = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException:
            raise NodeExecutionError("HTTP_TIMEOUT", "Webhook notification timed out.", retryable=True)
        except httpx.RequestError as exc:
            raise NodeExecutionError("HTTP_NETWORK_ERROR", f"Webhook notification failed: {exc}", retryable=True)

        duration_ms = int((time.monotonic() - started) * 1000)
        return NodeResult(
            status="success",
            output={"status_code": resp.status_code, "duration_ms": duration_ms, "sent": True},
        )


def register() -> None:
    registry.register(
        NodeTypeDef(
            type="delay",
            display_name="Delay",
            category="Utility",
            description="Pauses the workflow for a short, capped duration using a non-blocking async sleep.",
            icon="timer",
            config_schema=[
                {"key": "seconds", "label": "Seconds", "type": "number", "default": 2, "required": True},
            ],
            executor_cls=DelayNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="output",
            display_name="Output",
            category="Utility",
            description="A terminal node representing final workflow output. A workflow may have multiple Output nodes.",
            icon="flag",
            output_ports=[],
            config_schema=[
                {"key": "data", "label": "Output Data (JSON, optional)", "type": "json", "required": False,
                 "help": "Leave empty to automatically pass through this node's inputs."},
            ],
            executor_cls=OutputNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="debug_log",
            display_name="Debug / Log",
            category="Utility",
            description="Safely records selected workflow data for inspection. Automatically redacts known secret fields.",
            icon="terminal",
            config_schema=[
                {"key": "label", "label": "Label", "type": "text", "default": "Debug", "required": False},
                {"key": "data", "label": "Data", "type": "json", "required": True},
            ],
            executor_cls=DebugLogNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="webhook_notification",
            display_name="Webhook Notification",
            category="Notifications",
            description="Sends a JSON payload to an external webhook URL to notify another system.",
            icon="bell",
            config_schema=[
                {"key": "url", "label": "Target URL", "type": "text", "required": True},
                {"key": "headers", "label": "Headers", "type": "key_value", "default": {}, "required": False},
                {"key": "payload", "label": "Payload (JSON)", "type": "json", "required": True},
            ],
            executor_cls=WebhookNotificationNode,
        )
    )
