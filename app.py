"""
FlowForge AI - Visual AI Workflow Automation & Orchestration Platform.

Main FastAPI application. Run locally with:
    uvicorn app:app --host 127.0.0.1 --port 8000 --reload

Or in production (e.g. Render):
    uvicorn app:app --host 0.0.0.0 --port $PORT

Built by Oleh Datsyk.
"""
from __future__ import annotations

import datetime as dt
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

import nodes as nodes_package
from ai import router as ai_router
from config import settings
from database import get_db, init_db
from engine.validator import validate_workflow
from models import Execution, NodeExecution, Notification, Webhook, Workflow, WorkflowData, WorkflowVersion
from realtime.websocket_manager import connection_manager
from schemas import (
    AIGenerateWorkflowRequest,
    AIReviewWorkflowRequest,
    RunWorkflowRequest,
    ScheduleCreate,
    ScheduleUpdate,
    WebhookCreate,
    WorkflowCreate,
    WorkflowDefinition,
    WorkflowUpdate,
)
from security.limits import rate_limiter
from services import (
    analytics_service,
    assistant_service,
    execution_service,
    schedule_service,
    template_service,
    webhook_service,
)
from engine.registry import registry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("flowforge.app")

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    nodes_package.register_all_nodes()
    template_service.seed_demo_workflows()
    execution_service.reset_orphaned_executions()
    schedule_service.reset_stuck_running_flags()
    schedule_service.start_scheduler()
    logger.info("%s started. %d node types registered.", settings.APP_NAME, len(registry.all()))
    yield
    schedule_service.stop_scheduler()


app = FastAPI(title=settings.APP_NAME, description=settings.APP_SUBTITLE, version=settings.APP_VERSION, lifespan=lifespan)

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


# ---------------------------------------------------------------------------
# Root / health
# ---------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    return templates.TemplateResponse(
        "index.html",
        {"request": request, "app_name": settings.APP_NAME, "app_subtitle": settings.APP_SUBTITLE, "author": settings.AUTHOR},
    )


@app.get("/api/health")
async def health() -> dict:
    # Deliberately does NOT call AI, execute a workflow, or call any
    # external API -- it must always respond instantly.
    return {
        "status": "healthy",
        "application": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "time": dt.datetime.utcnow().isoformat() + "Z",
    }


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------


def _workflow_public(db: Session, w: Workflow) -> dict:
    latest = (
        db.query(WorkflowVersion)
        .filter(WorkflowVersion.workflow_id == w.id)
        .order_by(WorkflowVersion.version_number.desc())
        .first()
    )
    return {
        "id": w.id,
        "name": w.name,
        "description": w.description,
        "status": w.status,
        "is_demo": w.is_demo,
        "current_version": w.current_version,
        "created_at": w.created_at.isoformat() if w.created_at else None,
        "updated_at": w.updated_at.isoformat() if w.updated_at else None,
        "definition": latest.definition if latest else {"nodes": [], "edges": [], "variables": {}},
    }


@app.get("/api/workflows")
async def list_workflows(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.query(Workflow).order_by(Workflow.updated_at.desc()).all()
    return [_workflow_public(db, w) for w in rows]


@app.post("/api/workflows")
async def create_workflow(payload: WorkflowCreate, db: Session = Depends(get_db)) -> dict:
    workflow = Workflow(name=payload.name, description=payload.description, status="draft")
    db.add(workflow)
    db.flush()
    version = WorkflowVersion(workflow_id=workflow.id, version_number=1, definition=payload.definition.model_dump())
    db.add(version)
    db.commit()
    return _workflow_public(db, workflow)


@app.get("/api/workflows/{workflow_id}")
async def get_workflow(workflow_id: str, db: Session = Depends(get_db)) -> dict:
    workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if workflow is None:
        raise HTTPException(404, "Workflow not found.")
    return _workflow_public(db, workflow)


@app.put("/api/workflows/{workflow_id}")
async def update_workflow(workflow_id: str, payload: WorkflowUpdate, db: Session = Depends(get_db)) -> dict:
    workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if workflow is None:
        raise HTTPException(404, "Workflow not found.")
    if payload.name is not None:
        workflow.name = payload.name
    if payload.description is not None:
        workflow.description = payload.description
    if payload.definition is not None:
        new_version_number = workflow.current_version + 1
        version = WorkflowVersion(workflow_id=workflow.id, version_number=new_version_number, definition=payload.definition.model_dump())
        db.add(version)
        workflow.current_version = new_version_number
    workflow.updated_at = dt.datetime.utcnow()
    db.commit()
    return _workflow_public(db, workflow)


@app.delete("/api/workflows/{workflow_id}")
async def delete_workflow(workflow_id: str, db: Session = Depends(get_db)) -> dict:
    workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if workflow is None:
        raise HTTPException(404, "Workflow not found.")
    db.delete(workflow)
    db.commit()
    return {"deleted": True}


@app.post("/api/workflows/{workflow_id}/validate")
async def validate_workflow_endpoint(workflow_id: str, db: Session = Depends(get_db)) -> dict:
    workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if workflow is None:
        raise HTTPException(404, "Workflow not found.")
    definition, _ = execution_service.get_latest_definition(db, workflow)
    result = validate_workflow(definition)
    return result.to_dict()


@app.post("/api/workflows/{workflow_id}/run")
async def run_workflow(workflow_id: str, payload: RunWorkflowRequest, db: Session = Depends(get_db)) -> dict:
    rate_limiter.enforce(f"run:{workflow_id}", settings.RATE_LIMIT_RUN_PER_MINUTE)
    workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if workflow is None:
        raise HTTPException(404, "Workflow not found.")
    trigger_input = {"source": "manual", "body": payload.input}
    try:
        result = await execution_service.start_execution(workflow_id=workflow_id, trigger_type="manual", trigger_input=trigger_input)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return result


@app.post("/api/workflows/{workflow_id}/activate")
async def activate_workflow(workflow_id: str, db: Session = Depends(get_db)) -> dict:
    workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if workflow is None:
        raise HTTPException(404, "Workflow not found.")
    definition, _ = execution_service.get_latest_definition(db, workflow)
    validation = validate_workflow(definition)
    if not validation.valid:
        raise HTTPException(400, "Cannot activate an invalid workflow: " + "; ".join(validation.errors))
    workflow.status = "active"
    db.commit()
    return _workflow_public(db, workflow)


@app.post("/api/workflows/{workflow_id}/deactivate")
async def deactivate_workflow(workflow_id: str, db: Session = Depends(get_db)) -> dict:
    workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if workflow is None:
        raise HTTPException(404, "Workflow not found.")
    workflow.status = "inactive"
    db.commit()
    return _workflow_public(db, workflow)


# ---------------------------------------------------------------------------
# Node types
# ---------------------------------------------------------------------------


@app.get("/api/node-types")
async def node_types() -> dict:
    by_category: dict[str, list[dict]] = {}
    for t in registry.all():
        by_category.setdefault(t.category, []).append(t.to_public_dict())
    return {"categories": by_category, "node_types": [t.to_public_dict() for t in registry.all()]}


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------


@app.get("/api/templates")
async def list_templates() -> list[dict]:
    return template_service.list_templates()


@app.post("/api/templates/{template_id}/create-workflow")
async def create_from_template(template_id: str) -> dict:
    result = template_service.create_workflow_from_template(template_id)
    if result is None:
        raise HTTPException(404, "Template not found.")
    return result


# ---------------------------------------------------------------------------
# Executions
# ---------------------------------------------------------------------------


def _execution_public(e: Execution) -> dict:
    return {
        "id": e.id,
        "workflow_id": e.workflow_id,
        "workflow_name": e.workflow_name,
        "trigger_type": e.trigger_type,
        "status": e.status,
        "chain_depth": e.chain_depth,
        "input": e.input_data,
        "output": e.output_data,
        "error": e.error,
        "started_at": e.started_at.isoformat() if e.started_at else None,
        "finished_at": e.finished_at.isoformat() if e.finished_at else None,
        "duration_ms": e.duration_ms,
        "cancel_requested": e.cancel_requested,
    }


def _node_execution_public(n: NodeExecution) -> dict:
    return {
        "id": n.id,
        "node_id": n.node_id,
        "node_type": n.node_type,
        "node_name": n.node_name,
        "status": n.status,
        "started_at": n.started_at.isoformat() if n.started_at else None,
        "finished_at": n.finished_at.isoformat() if n.finished_at else None,
        "duration_ms": n.duration_ms,
        "output_summary": n.output_summary,
        "error": n.error,
        "provider_configured": n.provider_configured,
        "provider_used": n.provider_used,
        "fallback_used": n.fallback_used,
        "retry_count": n.retry_count,
    }


@app.get("/api/executions")
async def list_executions(
    workflow_id: str | None = None,
    status: str | None = None,
    trigger_type: str | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
) -> list[dict]:
    q = db.query(Execution)
    if workflow_id:
        q = q.filter(Execution.workflow_id == workflow_id)
    if status:
        q = q.filter(Execution.status == status)
    if trigger_type:
        q = q.filter(Execution.trigger_type == trigger_type)
    rows = q.order_by(Execution.started_at.desc()).limit(min(max(limit, 1), 200)).all()
    return [_execution_public(e) for e in rows]


@app.get("/api/executions/{execution_id}")
async def get_execution(execution_id: str, db: Session = Depends(get_db)) -> dict:
    e = db.query(Execution).filter(Execution.id == execution_id).first()
    if e is None:
        raise HTTPException(404, "Execution not found.")
    node_runs = db.query(NodeExecution).filter(NodeExecution.execution_id == execution_id).order_by(NodeExecution.started_at.asc()).all()
    out = _execution_public(e)
    out["node_executions"] = [_node_execution_public(n) for n in node_runs]
    return out


@app.post("/api/executions/{execution_id}/cancel")
async def cancel_execution(execution_id: str) -> dict:
    ok = execution_service.request_cancel(execution_id)
    if not ok:
        raise HTTPException(400, "Execution is not currently running or does not exist.")
    return {"cancelled": True}


@app.post("/api/executions/{execution_id}/retry")
async def retry_execution(execution_id: str, db: Session = Depends(get_db)) -> dict:
    e = db.query(Execution).filter(Execution.id == execution_id).first()
    if e is None:
        raise HTTPException(404, "Execution not found.")
    workflow = db.query(Workflow).filter(Workflow.id == e.workflow_id).first()
    if workflow is None:
        raise HTTPException(404, "Workflow for this execution no longer exists.")
    # A DAG engine can't safely resume mid-graph without reconstructing all
    # upstream state, so "retry" creates a brand NEW execution re-using the
    # same trigger input -- the original execution record is never
    # overwritten. Note this may repeat any side effects (HTTP POSTs, saved
    # records, notifications) performed by the original run.
    result = await execution_service.start_execution(
        workflow_id=workflow.id, trigger_type=e.trigger_type, trigger_input=e.input_data or {}, chain_depth=0
    )
    return {**result, "warning": "This re-runs the entire workflow with the original input. Nodes with external side effects (HTTP POST/PUT/DELETE, notifications) may repeat those effects."}


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------


@app.get("/api/webhooks")
async def list_webhooks(workflow_id: str | None = None) -> list[dict]:
    return webhook_service.list_webhooks(workflow_id)


@app.post("/api/webhooks")
async def create_webhook(payload: WebhookCreate) -> dict:
    try:
        return webhook_service.create_webhook(payload.workflow_id, payload.mode, payload.secret)
    except webhook_service.WebhookError as exc:
        raise HTTPException(exc.status_code, exc.message)


@app.delete("/api/webhooks/{webhook_id}")
async def delete_webhook(webhook_id: str) -> dict:
    ok = webhook_service.delete_webhook(webhook_id)
    if not ok:
        raise HTTPException(404, "Webhook not found.")
    return {"deleted": True}


@app.post("/webhooks/{webhook_id}")
async def incoming_webhook(webhook_id: str, request: Request) -> JSONResponse:
    raw_body = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    try:
        result = await webhook_service.handle_incoming_webhook(webhook_id, raw_body, headers)
        return JSONResponse(status_code=202, content=result)
    except webhook_service.WebhookError as exc:
        return JSONResponse(status_code=exc.status_code, content={"error": exc.message})
    except Exception:
        logger.exception("Unhandled webhook error")
        return JSONResponse(status_code=500, content={"error": "Internal error processing webhook."})


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------


@app.get("/api/schedules")
async def list_schedules(workflow_id: str | None = None) -> list[dict]:
    return schedule_service.list_schedules(workflow_id)


@app.post("/api/schedules")
async def create_schedule(payload: ScheduleCreate) -> dict:
    try:
        return schedule_service.create_schedule(payload)
    except schedule_service.ScheduleError as exc:
        raise HTTPException(exc.status_code, exc.message)


@app.put("/api/schedules/{schedule_id}")
async def update_schedule(schedule_id: str, payload: ScheduleUpdate) -> dict:
    try:
        return schedule_service.update_schedule(schedule_id, payload)
    except schedule_service.ScheduleError as exc:
        raise HTTPException(exc.status_code, exc.message)


@app.delete("/api/schedules/{schedule_id}")
async def delete_schedule(schedule_id: str) -> dict:
    ok = schedule_service.delete_schedule(schedule_id)
    if not ok:
        raise HTTPException(404, "Schedule not found.")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Data store
# ---------------------------------------------------------------------------


@app.get("/api/data/collections")
async def list_collections(db: Session = Depends(get_db)) -> list[dict]:
    from sqlalchemy import func

    rows = db.query(WorkflowData.collection, func.count(WorkflowData.id)).group_by(WorkflowData.collection).all()
    return [{"collection": c, "count": n} for c, n in rows]


@app.get("/api/data/collections/{name}")
async def get_collection(name: str, limit: int = 100, db: Session = Depends(get_db)) -> list[dict]:
    rows = (
        db.query(WorkflowData)
        .filter(WorkflowData.collection == name)
        .order_by(WorkflowData.created_at.desc())
        .limit(min(max(limit, 1), 500))
        .all()
    )
    return [{"id": r.id, "data": r.data, "created_at": r.created_at.isoformat(), "workflow_id": r.workflow_id} for r in rows]


@app.delete("/api/data/collections/{name}/{record_id}")
async def delete_record(name: str, record_id: str, db: Session = Depends(get_db)) -> dict:
    row = db.query(WorkflowData).filter(WorkflowData.collection == name, WorkflowData.id == record_id).first()
    if row is None:
        raise HTTPException(404, "Record not found.")
    db.delete(row)
    db.commit()
    return {"deleted": True}


# ---------------------------------------------------------------------------
# AI
# ---------------------------------------------------------------------------


@app.get("/api/ai/providers")
async def ai_providers() -> list[dict]:
    return ai_router.list_providers()


@app.post("/api/ai/test/{provider}")
async def ai_test(provider: str) -> dict:
    rate_limiter.enforce(f"ai_test:{provider}", settings.RATE_LIMIT_AI_PER_MINUTE)
    try:
        p = ai_router.get_provider(provider)
    except Exception as exc:
        raise HTTPException(400, str(exc))
    return await p.health_check()


@app.post("/api/ai/workflow/generate")
async def ai_generate_workflow(payload: AIGenerateWorkflowRequest) -> dict:
    rate_limiter.enforce("ai_generate", settings.RATE_LIMIT_AI_PER_MINUTE)
    return await assistant_service.generate_workflow(payload.description)


@app.post("/api/ai/workflow/review")
async def ai_review_workflow(payload: AIReviewWorkflowRequest, db: Session = Depends(get_db)) -> dict:
    rate_limiter.enforce("ai_review", settings.RATE_LIMIT_AI_PER_MINUTE)
    workflow = db.query(Workflow).filter(Workflow.id == payload.workflow_id).first()
    if workflow is None:
        raise HTTPException(404, "Workflow not found.")
    definition, _ = execution_service.get_latest_definition(db, workflow)
    return await assistant_service.review_workflow(definition, workflow.name)


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------


@app.get("/api/analytics")
async def analytics() -> dict:
    return analytics_service.get_analytics()


@app.get("/api/dashboard")
async def dashboard() -> dict:
    return analytics_service.get_dashboard_summary()


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------


@app.get("/api/notifications")
async def list_notifications(unread_only: bool = False, db: Session = Depends(get_db)) -> list[dict]:
    q = db.query(Notification)
    if unread_only:
        q = q.filter(Notification.read.is_(False))
    rows = q.order_by(Notification.created_at.desc()).limit(50).all()
    return [
        {
            "id": n.id,
            "type": n.type,
            "message": n.message,
            "workflow_id": n.workflow_id,
            "execution_id": n.execution_id,
            "read": n.read,
            "created_at": n.created_at.isoformat(),
        }
        for n in rows
    ]


@app.post("/api/notifications/{notification_id}/read")
async def mark_notification_read(notification_id: str, db: Session = Depends(get_db)) -> dict:
    n = db.query(Notification).filter(Notification.id == notification_id).first()
    if n is None:
        raise HTTPException(404, "Notification not found.")
    n.read = True
    db.commit()
    return {"read": True}


@app.post("/api/notifications/read-all")
async def mark_all_notifications_read(db: Session = Depends(get_db)) -> dict:
    db.query(Notification).filter(Notification.read.is_(False)).update({"read": True})
    db.commit()
    return {"read": True}


# ---------------------------------------------------------------------------
# WebSockets
# ---------------------------------------------------------------------------


@app.websocket("/ws/executions/{execution_id}")
async def execution_ws(websocket: WebSocket, execution_id: str):
    await connection_manager.connect(execution_id, websocket)
    try:
        while True:
            # We don't expect client messages, but must keep receiving to
            # detect disconnects promptly and to allow simple pings.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        await connection_manager.disconnect(execution_id, websocket)


# ---------------------------------------------------------------------------
# Error handling - never leak stack traces to clients
# ---------------------------------------------------------------------------


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"error": {"code": "INTERNAL_ERROR", "message": "An unexpected error occurred."}})
