"""
FlowForge AI - Lightweight internal scheduler.

A single asyncio background task polls for due schedules every
SCHEDULER_POLL_SECONDS. Each schedule's `running` flag is used as a
simple lock so the same schedule can't be dispatched twice concurrently
by this process. This is intentionally simple: it is NOT a distributed
scheduler. Running more than one application worker/process would cause
duplicate executions -- see README.md / SECURITY.md for why the demo
deployment pins WEB_CONCURRENCY=1.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging

from config import settings
from database import session_scope
from models import AutomationLog, Schedule, Workflow
from schemas import ScheduleCreate, ScheduleUpdate
from services import execution_service

logger = logging.getLogger("flowforge.scheduler")

_scheduler_task: asyncio.Task | None = None
_stop = False


class ScheduleError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message
        super().__init__(message)


def reset_stuck_running_flags() -> None:
    """Called once at process startup. A `running=True` flag can only have
    been left behind by a previous process instance that crashed or was
    restarted mid-dispatch -- nothing in a brand new process can actually
    be running yet, so it's always safe to clear these here rather than
    leaving a schedule permanently locked out."""
    with session_scope() as db:
        db.query(Schedule).filter(Schedule.running.is_(True)).update({"running": False})


def create_schedule(payload: ScheduleCreate) -> dict:
    if payload.interval_seconds < settings.MIN_SCHEDULE_INTERVAL_SECONDS:
        raise ScheduleError(
            400,
            f"Interval must be at least {settings.MIN_SCHEDULE_INTERVAL_SECONDS} seconds to prevent runaway rapid executions.",
        )
    with session_scope() as db:
        workflow = db.query(Workflow).filter(Workflow.id == payload.workflow_id).first()
        if workflow is None:
            raise ScheduleError(404, "Workflow not found.")
        s = Schedule(
            workflow_id=payload.workflow_id,
            interval_seconds=payload.interval_seconds,
            description=payload.description,
            enabled=payload.enabled,
            next_run_at=dt.datetime.utcnow() + dt.timedelta(seconds=payload.interval_seconds),
        )
        db.add(s)
        db.flush()
        return _public(s)


def _public(s: Schedule) -> dict:
    return {
        "id": s.id,
        "workflow_id": s.workflow_id,
        "interval_seconds": s.interval_seconds,
        "description": s.description,
        "enabled": s.enabled,
        "running": s.running,
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
        "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
        "last_status": s.last_status,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


def list_schedules(workflow_id: str | None = None) -> list[dict]:
    with session_scope() as db:
        q = db.query(Schedule)
        if workflow_id:
            q = q.filter(Schedule.workflow_id == workflow_id)
        return [_public(s) for s in q.order_by(Schedule.created_at.desc()).all()]


def update_schedule(schedule_id: str, payload: ScheduleUpdate) -> dict:
    with session_scope() as db:
        s = db.query(Schedule).filter(Schedule.id == schedule_id).first()
        if s is None:
            raise ScheduleError(404, "Schedule not found.")
        if payload.interval_seconds is not None:
            if payload.interval_seconds < settings.MIN_SCHEDULE_INTERVAL_SECONDS:
                raise ScheduleError(400, f"Interval must be at least {settings.MIN_SCHEDULE_INTERVAL_SECONDS} seconds.")
            s.interval_seconds = payload.interval_seconds
        if payload.description is not None:
            s.description = payload.description
        if payload.enabled is not None:
            s.enabled = payload.enabled
        return _public(s)


def delete_schedule(schedule_id: str) -> bool:
    with session_scope() as db:
        s = db.query(Schedule).filter(Schedule.id == schedule_id).first()
        if s is None:
            return False
        db.delete(s)
        return True


async def _dispatch_due_schedules() -> None:
    now = dt.datetime.utcnow()
    due: list[tuple[str, str, int]] = []
    with session_scope() as db:
        rows = (
            db.query(Schedule)
            .filter(Schedule.enabled.is_(True), Schedule.running.is_(False), Schedule.next_run_at <= now)
            .all()
        )
        for s in rows:
            s.running = True
            due.append((s.id, s.workflow_id, s.interval_seconds))

    for schedule_id, workflow_id, interval_seconds in due:
        status = "triggered"
        try:
            with session_scope() as db:
                workflow = db.query(Workflow).filter(Workflow.id == workflow_id).first()
                active = workflow is not None and workflow.status == "active"
            if not active:
                status = "skipped_inactive_workflow"
            else:
                await execution_service.start_execution(
                    workflow_id=workflow_id,
                    trigger_type="schedule",
                    trigger_input={"source": "schedule", "body": {}},
                    chain_depth=0,
                )
        except Exception as exc:
            logger.exception("Schedule dispatch failed")
            status = f"error: {exc}"

        with session_scope() as db:
            s = db.query(Schedule).filter(Schedule.id == schedule_id).first()
            if s:
                s.running = False
                s.last_run_at = dt.datetime.utcnow()
                s.next_run_at = dt.datetime.utcnow() + dt.timedelta(seconds=interval_seconds)
                s.last_status = status
            db.add(AutomationLog(event_type="schedule_fired", message=f"Schedule {schedule_id} -> {status}", workflow_id=workflow_id))


async def scheduler_loop() -> None:
    global _stop
    logger.info("FlowForge internal scheduler started (poll every %ss).", settings.SCHEDULER_POLL_SECONDS)
    while not _stop:
        try:
            await _dispatch_due_schedules()
        except Exception:
            logger.exception("Scheduler tick failed")
        await asyncio.sleep(settings.SCHEDULER_POLL_SECONDS)


def start_scheduler() -> None:
    global _scheduler_task, _stop
    _stop = False
    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_task = asyncio.create_task(scheduler_loop())


def stop_scheduler() -> None:
    global _stop
    _stop = True
    if _scheduler_task is not None:
        _scheduler_task.cancel()
