"""
FlowForge AI - HTTP Request node.

A REAL outbound HTTP client with SSRF protection (validates the URL,
resolves DNS, and re-validates every redirect hop), a response size cap,
and secret redaction on anything written back into node output/logs.
"""
from __future__ import annotations

import time
from urllib.parse import urljoin

import httpx

from config import settings
from engine.context import WorkflowExecutionContext
from engine.registry import NodeTypeDef, PortDef, registry
from nodes.base import BaseNode, NodeExecutionError, NodeResult
from security.redaction import redact_headers
from security.url_validator import validate_url

ALLOWED_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
MAX_REDIRECTS = 5


class HTTPRequestNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        errors = []
        if not config.get("url"):
            errors.append("HTTP Request requires a URL.")
        method = str(config.get("method", "GET")).upper()
        if method not in ALLOWED_METHODS:
            errors.append(f"HTTP method '{method}' is not supported.")
        return errors

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        url = str(config.get("url", ""))
        method = str(config.get("method", "GET")).upper()
        headers = {str(k): str(v) for k, v in (config.get("headers") or {}).items()}
        params = {str(k): str(v) for k, v in (config.get("query_params") or {}).items()}
        body = config.get("body")
        timeout = min(float(config.get("timeout_seconds", 15) or 15), settings.MAX_NODE_TIMEOUT_SECONDS)

        # Always propagate chain depth + originating execution id so that if
        # this request calls back into one of this app's own webhooks, the
        # recursion-protection check in the webhook endpoint can see how
        # deep the chain already is. Harmless to third-party APIs, which
        # simply ignore unknown headers.
        headers["X-FlowForge-Chain-Depth"] = str(context.chain_depth + 1)
        headers["X-FlowForge-Execution-Id"] = context.execution_id

        if method not in ALLOWED_METHODS:
            raise NodeExecutionError("HTTP_INVALID_METHOD", f"Unsupported HTTP method '{method}'.", retryable=False)

        validation = validate_url(url)
        if not validation.allowed:
            raise NodeExecutionError("HTTP_SSRF_BLOCKED", f"Request blocked: {validation.reason}", retryable=False)

        current_url = url
        started = time.monotonic()
        response = None
        redirect_chain = [url]

        json_body = None
        data_body = None
        if body is not None:
            if isinstance(body, (dict, list)):
                json_body = body
                headers.setdefault("Content-Type", "application/json")
            else:
                data_body = str(body)

        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                for hop in range(MAX_REDIRECTS + 1):
                    resp = await client.request(
                        method,
                        current_url,
                        headers=headers,
                        params=params if hop == 0 else None,
                        json=json_body if hop == 0 else None,
                        content=data_body if (hop == 0 and json_body is None) else None,
                    )
                    if resp.status_code in (301, 302, 303, 307, 308) and hop < MAX_REDIRECTS:
                        location = resp.headers.get("location")
                        if not location:
                            response = resp
                            break
                        next_url = urljoin(current_url, location)
                        v = validate_url(next_url)
                        if not v.allowed:
                            raise NodeExecutionError("HTTP_SSRF_BLOCKED", f"Redirect blocked: {v.reason}", retryable=False)
                        current_url = next_url
                        redirect_chain.append(next_url)
                        continue
                    response = resp
                    break
        except httpx.TimeoutException:
            raise NodeExecutionError("HTTP_TIMEOUT", "HTTP Request timed out.", retryable=True)
        except httpx.RequestError as exc:
            raise NodeExecutionError("HTTP_NETWORK_ERROR", f"HTTP request failed: {exc}", retryable=True)

        duration_ms = int((time.monotonic() - started) * 1000)

        raw_content = response.content
        truncated = False
        if len(raw_content) > settings.MAX_HTTP_RESPONSE_BYTES:
            raw_content = raw_content[: settings.MAX_HTTP_RESPONSE_BYTES]
            truncated = True

        content_type = response.headers.get("content-type", "")
        response_body: object
        if "application/json" in content_type:
            try:
                import json as _json

                response_body = _json.loads(raw_content.decode("utf-8", errors="replace"))
            except Exception:
                response_body = raw_content.decode("utf-8", errors="replace")
        else:
            response_body = raw_content.decode("utf-8", errors="replace")

        selected_headers = {k: v for k, v in response.headers.items() if k.lower() in ("content-type", "content-length", "date", "server", "location")}

        output = {
            "status_code": response.status_code,
            "headers": redact_headers(selected_headers),
            "body": response_body,
            "duration_ms": duration_ms,
            "final_url": current_url,
            "truncated": truncated,
            "redirect_count": len(redirect_chain) - 1,
        }

        if response.status_code >= 500:
            raise NodeExecutionError("HTTP_SERVER_ERROR", f"HTTP {response.status_code} from remote server.", retryable=True)

        return NodeResult(status="success", output=output, metadata={"request_headers_sent": redact_headers(headers)})


def register() -> None:
    registry.register(
        NodeTypeDef(
            type="http_request",
            display_name="HTTP Request",
            category="Integrations",
            description="Makes a real outbound HTTP call (GET/POST/PUT/PATCH/DELETE) with SSRF protection and response size limits.",
            icon="globe",
            config_schema=[
                {"key": "method", "label": "Method", "type": "select", "required": True,
                 "options": sorted(ALLOWED_METHODS), "default": "GET"},
                {"key": "url", "label": "URL", "type": "text", "required": True},
                {"key": "headers", "label": "Headers", "type": "key_value", "default": {}, "required": False,
                 "help": "Sensitive header values (Authorization, tokens, cookies) are redacted from logs but still sent."},
                {"key": "query_params", "label": "Query Parameters", "type": "key_value", "default": {}, "required": False},
                {"key": "body", "label": "Body (JSON or text)", "type": "json", "required": False},
                {"key": "timeout_seconds", "label": "Timeout (seconds)", "type": "number", "default": 15, "required": False},
            ],
            executor_cls=HTTPRequestNode,
        )
    )
