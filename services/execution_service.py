"""
FlowForge AI - Execution service.

Orchestrates running a workflow: creates the Execution/NodeExecution
records, wires the engine's event callback to both persist history and
broadcast over WebSockets, and runs the workflow engine as a background
asyncio task so HTTP callers (manual run, webhook, schedule) get an
execution_id back immediately and can watch it live.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import Any

from database import session_scope
from engine.validator import validate_workflow
from engine.workflow_engine import WorkflowChainDepthExceeded, workflow_engine
from models import AILog, AutomationLog, Execution, Notification, NodeExecution, Workflow, WorkflowVersion
from realtime.websocket_manager import connection_manager
from schemas import WorkflowDefinition
from security.redaction import redact

logger = logging.getLogger("flowforge.execution")

_running_tasks: dict[str, asyncio.Task] = {}
_cancel_flags: set[str] = set()


def reset_orphaned_executions() -> None:
    """Called once at process startup. An Execution stuck at 'queued' or
    'running' can only be left over from a previous process that crashed
    or was restarted mid-run -- this fresh process has no asyncio task for
    it, so it would otherwise show as running forever. Mark these as
    failed with a clear, honest reason instead of leaving them ambiguous."""
    with session_scope() as db:
        stuck = db.query(Execution).filter(Execution.status.in_(["queued", "running"])).all()
        for e in stuck:
            e.status = "failed"
            e.finished_at = dt.datetime.utcnow()
            e.error = {"code": "SERVER_RESTARTED", "message": "The server restarted while this execution was in progress."}


def get_latest_definition(db, workflow: Workflow) -> tuple[WorkflowDefinition, str | None]:
    version = (
        db.query(WorkflowVersion)
        .filter(WorkflowVersion.workflow_id == workflow.id)
        .order_by(WorkflowVersion.version_number.desc())
        .first()
    )
    if version is None:
        return WorkflowDefinition(), None
    return WorkflowDefinition(**version.definition), version.id


async def start_execution(
    *,
    workflow_id: str,
    trigger_type: str,
    trigger_input: dict[str, Any],
    chain_depth: int = 0,
) -> dict[str, Any]:
    with session_scope() as db:
        workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
        if workflow is None:
            raise ValueError("Workflow not found.")

        definition, version_id = get_latest_definition(db, workflow)
        validation = validate_workflow(definition)

        execution = Execution(
            workflow_id=workflow.id,
            workflow_version_id=version_id,
            workflow_name=workflow.name,
            trigger_type=trigger_type,
            status="queued",
            chain_depth=chain_depth,
            input_data=redact(trigger_input),
            started_at=dt.datetime.utcnow(),
        )
        db.add(execution)
        db.flush()
        execution_id = execution.id

        if not validation.valid:
            execution.status = "failed"
            execution.finished_at = dt.datetime.utcnow()
            execution.error = {"code": "VALIDATION_FAILED", "message": "; ".join(validation.errors)}
            db.add(
                AutomationLog(
                    event_type="execution_validation_failed",
                    message="; ".join(validation.errors),
                    workflow_id=workflow.id,
                    execution_id=execution_id,
                )
            )
            return {"execution_id": execution_id, "status": "failed", "errors": validation.errors}

        definition_copy = definition
        workflow_name = workflow.name

    task = asyncio.create_task(_run_in_background(execution_id, workflow_id, workflow_name, definition_copy, trigger_type, trigger_input, chain_depth))
    _running_tasks[execution_id] = task
    return {"execution_id": execution_id, "status": "running"}


async def _run_in_background(
    execution_id: str,
    workflow_id: str,
    workflow_name: str,
    definition: WorkflowDefinition,
    trigger_type: str,
    trigger_input: dict[str, Any],
    chain_depth: int,
) -> None:
    with session_scope() as db:
        exec_row = db.query(Execution).filter(Execution.id == execution_id).first()
        if exec_row:
            exec_row.status = "running"

    async def on_event(event_type: str, payload: dict[str, Any]) -> None:
        safe_payload = redact(payload)
        await connection_manager.broadcast(execution_id, event_type, safe_payload)
        try:
            await _persist_event(execution_id, workflow_id, event_type, payload)
        except Exception:
            logger.exception("Failed to persist execution event %s for %s", event_type, execution_id)

    def cancel_check() -> bool:
        return execution_id in _cancel_flags

    try:
        context = await workflow_engine.run(
            execution_id=execution_id,
            workflow_id=workflow_id,
            workflow_name=workflow_name,
            definition=definition,
            trigger_type=trigger_type,
            trigger_input=trigger_input,
            chain_depth=chain_depth,
            cancel_check=cancel_check,
            on_event=on_event,
        )
        final_output = {}
        for nid, out in context.node_outputs.items():
            if out.get("status") == "success":
                final_output[nid] = out.get("output")
        with session_scope() as db:
            exec_row = db.query(Execution).filter(Execution.id == execution_id).first()
            if exec_row:
                exec_row.status = context.status
                exec_row.finished_at = dt.datetime.utcnow()
                exec_row.duration_ms = int((exec_row.finished_at - exec_row.started_at).total_seconds() * 1000)
                exec_row.output_data = redact(final_output)
                if context.status in ("failed", "partially_failed"):
                    failed_nodes = [nid for nid, s in context.node_status.items() if s == "failed"]
                    exec_row.error = {"code": "NODE_FAILURE", "message": f"Node(s) failed: {', '.join(failed_nodes)}"} if failed_nodes else None
            db.add(
                Notification(
                    type="workflow_completed" if context.status == "success" else f"workflow_{context.status}",
                    message=f"Workflow '{workflow_name}' finished with status '{context.status}'.",
                    workflow_id=workflow_id,
                    execution_id=execution_id,
                )
            )
    except WorkflowChainDepthExceeded as exc:
        with session_scope() as db:
            exec_row = db.query(Execution).filter(Execution.id == execution_id).first()
            if exec_row:
                exec_row.status = "failed"
                exec_row.finished_at = dt.datetime.utcnow()
                exec_row.error = {"code": "MAX_CHAIN_DEPTH_EXCEEDED", "message": str(exc)}
        await connection_manager.broadcast(execution_id, "workflow_failed", {"error": {"code": "MAX_CHAIN_DEPTH_EXCEEDED", "message": str(exc)}})
    except Exception as exc:  # pragma: no cover - defensive top-level guard
        logger.exception("Unhandled workflow execution error")
        with session_scope() as db:
            exec_row = db.query(Execution).filter(Execution.id == execution_id).first()
            if exec_row:
                exec_row.status = "failed"
                exec_row.finished_at = dt.datetime.utcnow()
                exec_row.error = {"code": "ENGINE_INTERNAL_ERROR", "message": str(exc)}
        await connection_manager.broadcast(execution_id, "workflow_failed", {"error": {"code": "ENGINE_INTERNAL_ERROR", "message": str(exc)}})
    finally:
        _running_tasks.pop(execution_id, None)
        _cancel_flags.discard(execution_id)


async def _persist_event(execution_id: str, workflow_id: str, event_type: str, payload: dict[str, Any]) -> None:
    with session_scope() as db:
        node_id = payload.get("node_id")
        if event_type == "node_started" and node_id:
            existing = (
                db.query(NodeExecution)
                .filter(NodeExecution.execution_id == execution_id, NodeExecution.node_id == node_id)
                .first()
            )
            if existing is None:
                db.add(
                    NodeExecution(
                        execution_id=execution_id,
                        node_id=node_id,
                        node_type=payload.get("node_type", ""),
                        node_name=payload.get("node_name", node_id),
                        status="running",
                        started_at=dt.datetime.utcnow(),
                    )
                )
        elif event_type in ("node_completed", "node_failed", "node_skipped") and node_id:
            row = (
                db.query(NodeExecution)
                .filter(NodeExecution.execution_id == execution_id, NodeExecution.node_id == node_id)
                .first()
            )
            if row is None:
                row = NodeExecution(execution_id=execution_id, node_id=node_id, node_type=payload.get("node_type", ""), started_at=dt.datetime.utcnow())
                db.add(row)
            status_map = {"node_completed": "success", "node_failed": "failed", "node_skipped": "skipped"}
            row.status = status_map[event_type]
            row.finished_at = dt.datetime.utcnow()
            row.duration_ms = payload.get("duration_ms")
            row.retry_count = payload.get("retry_count", 0)
            if event_type == "node_completed":
                row.output_summary = redact(payload.get("output"))
                metadata = payload.get("metadata") or {}
                if metadata.get("provider_used") or metadata.get("provider_configured"):
                    row.provider_configured = metadata.get("provider_configured")
                    row.provider_used = metadata.get("provider_used")
                    row.fallback_used = bool(metadata.get("fallback_used"))
                    db.add(
                        AILog(
                            execution_id=execution_id,
                            node_id=node_id,
                            provider_configured=metadata.get("provider_configured"),
                            provider_used=metadata.get("provider_used"),
                            fallback_used=bool(metadata.get("fallback_used")),
                            success=True,
                            duration_ms=metadata.get("duration_ms"),
                        )
                    )
            elif event_type == "node_failed":
                row.error = redact(payload.get("error"))
                if payload.get("node_type", "").startswith("ai_"):
                    db.add(
                        AILog(
                            execution_id=execution_id,
                            node_id=node_id,
                            success=False,
                            error=str(payload.get("error", {}).get("message", ""))[:500],
                        )
                    )
        elif event_type == "workflow_failed" and payload.get("error", {}).get("code") in ("VALIDATION_FAILED", "WORKFLOW_TIMEOUT"):
            db.add(
                AutomationLog(
                    event_type="workflow_failed",
                    message=payload.get("error", {}).get("message", ""),
                    workflow_id=workflow_id,
                    execution_id=execution_id,
                )
            )


def request_cancel(execution_id: str) -> bool:
    with session_scope() as db:
        exec_row = db.query(Execution).filter(Execution.id == execution_id).first()
        if exec_row is None:
            return False
        if exec_row.status not in ("queued", "running"):
            return False
        exec_row.cancel_requested = True
    _cancel_flags.add(execution_id)
    return True


def is_running(execution_id: str) -> bool:
    return execution_id in _running_tasks
