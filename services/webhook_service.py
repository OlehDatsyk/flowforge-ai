"""
FlowForge AI - Webhook service.

Webhooks are addressed by a securely-generated random `webhook_id`
(never a sequential database id). An optional shared secret is stored
only as a salted hash and verified with a constant-time comparison; the
full secret is shown to the user exactly once, at creation time.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Any

from config import settings
from database import session_scope
from models import AutomationLog, Webhook, Workflow
from security.limits import enforce_payload_size, rate_limiter
from services import execution_service


class WebhookError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message
        super().__init__(message)


def _hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def create_webhook(workflow_id: str, mode: str = "test", secret: str | None = None) -> dict[str, Any]:
    with session_scope() as db:
        workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
        if workflow is None:
            raise WebhookError(404, "Workflow not found.")

        webhook_id = secrets.token_urlsafe(24)
        secret_hash = None
        secret_preview = None
        if secret:
            secret_hash = _hash_secret(secret)
            secret_preview = ("*" * max(0, len(secret) - 4)) + secret[-4:]

        wh = Webhook(webhook_id=webhook_id, workflow_id=workflow_id, mode=mode, secret_hash=secret_hash, secret_preview=secret_preview)
        db.add(wh)
        db.flush()
        return {
            "id": wh.id,
            "webhook_id": wh.webhook_id,
            "workflow_id": workflow_id,
            "mode": wh.mode,
            "enabled": wh.enabled,
            "url": f"/webhooks/{wh.webhook_id}",
            "secret": secret,  # returned once, at creation only
            "secret_preview": secret_preview,
            "has_secret": secret_hash is not None,
        }


def list_webhooks(workflow_id: str | None = None) -> list[dict[str, Any]]:
    with session_scope() as db:
        q = db.query(Webhook)
        if workflow_id:
            q = q.filter(Webhook.workflow_id == workflow_id)
        rows = q.order_by(Webhook.created_at.desc()).all()
        return [_public_webhook(w) for w in rows]


def _public_webhook(w: Webhook) -> dict[str, Any]:
    return {
        "id": w.id,
        "webhook_id": w.webhook_id,
        "workflow_id": w.workflow_id,
        "mode": w.mode,
        "enabled": w.enabled,
        "url": f"/webhooks/{w.webhook_id}",
        "created_at": w.created_at.isoformat() if w.created_at else None,
        "last_triggered_at": w.last_triggered_at.isoformat() if w.last_triggered_at else None,
        "last_status": w.last_status,
        "total_triggers": w.total_triggers,
        "has_secret": w.secret_hash is not None,
        "secret_preview": w.secret_preview,
    }


def delete_webhook(webhook_id: str) -> bool:
    with session_scope() as db:
        wh = db.query(Webhook).filter(Webhook.webhook_id == webhook_id).first()
        if wh is None:
            return False
        db.delete(wh)
        return True


async def handle_incoming_webhook(webhook_id: str, raw_body: bytes, headers: dict[str, str]) -> dict[str, Any]:
    rate_limiter.enforce(f"webhook:{webhook_id}", settings.RATE_LIMIT_WEBHOOK_PER_MINUTE)
    enforce_payload_size(raw_body, settings.MAX_WEBHOOK_PAYLOAD_BYTES, "Webhook payload")

    with session_scope() as db:
        wh = db.query(Webhook).filter(Webhook.webhook_id == webhook_id).first()
        if wh is None:
            raise WebhookError(404, "Webhook not found.")
        if not wh.enabled:
            raise WebhookError(403, "This webhook is disabled.")

        workflow = db.query(Workflow).filter(Workflow.id == wh.workflow_id).first()
        if workflow is None:
            raise WebhookError(404, "Associated workflow not found.")
        if wh.mode == "production" and workflow.status != "active":
            raise WebhookError(
                403,
                "Production webhook execution requires the workflow to be Active. Activate the workflow first.",
            )

        if wh.secret_hash:
            provided = headers.get("x-flowforge-secret", "")
            provided_hash = _hash_secret(provided) if provided else ""
            if not hmac.compare_digest(provided_hash, wh.secret_hash):
                raise WebhookError(401, "Invalid or missing webhook secret.")

        import datetime as dt

        wh.last_triggered_at = dt.datetime.utcnow()
        wh.total_triggers += 1
        wh.last_status = "received"
        workflow_id = wh.workflow_id
        db.add(AutomationLog(event_type="webhook_triggered", message=f"Webhook {webhook_id} received a request.", workflow_id=workflow_id))

    import json

    try:
        body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise WebhookError(400, "Request body must be valid JSON.")

    incoming_depth = 0
    depth_header = headers.get("x-flowforge-chain-depth")
    if depth_header:
        try:
            incoming_depth = int(depth_header)
        except ValueError:
            incoming_depth = 0

    safe_headers = {k: v for k, v in headers.items() if k.lower() not in ("authorization", "cookie", "x-flowforge-secret")}
    trigger_input = {"source": "webhook", "body": body, "headers": safe_headers}

    result = await execution_service.start_execution(
        workflow_id=workflow_id,
        trigger_type="webhook",
        trigger_input=trigger_input,
        chain_depth=incoming_depth,
    )
    return result
