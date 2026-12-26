"""
FlowForge AI - SQLAlchemy ORM models.

Workflow graphs are stored as versioned JSON definitions (nodes + edges)
alongside relational metadata for querying/indexing. This keeps the graph
schema flexible while still letting us index executions, webhooks, and
schedules properly.
"""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base
from timeutil import utcnow


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> dt.datetime:
    return utcnow()


class Workflow(Base):
    __tablename__ = "workflows"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft/active/inactive
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    versions: Mapped[list["WorkflowVersion"]] = relationship(
        back_populates="workflow", cascade="all, delete-orphan", order_by="WorkflowVersion.version_number"
    )


class WorkflowVersion(Base):
    __tablename__ = "workflow_versions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    workflow_id: Mapped[str] = mapped_column(String(32), ForeignKey("workflows.id"), index=True)
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    # {"nodes": [...], "edges": [...], "variables": {...}}
    definition: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now)

    workflow: Mapped["Workflow"] = relationship(back_populates="versions")


class Execution(Base):
    __tablename__ = "executions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    workflow_id: Mapped[str] = mapped_column(String(32), ForeignKey("workflows.id"), index=True)
    workflow_version_id: Mapped[str] = mapped_column(String(32), nullable=True)
    workflow_name: Mapped[str] = mapped_column(String(200), default="")
    trigger_type: Mapped[str] = mapped_column(String(30), default="manual", index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    chain_depth: Mapped[int] = mapped_column(Integer, default=0)
    input_data: Mapped[dict] = mapped_column(JSON, default=dict)
    output_data: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[dict] = mapped_column(JSON, nullable=True)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now, index=True)
    finished_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)

    node_executions: Mapped[list["NodeExecution"]] = relationship(
        back_populates="execution", cascade="all, delete-orphan"
    )


Index("ix_executions_workflow_started", Execution.workflow_id, Execution.started_at)


class NodeExecution(Base):
    __tablename__ = "node_executions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    execution_id: Mapped[str] = mapped_column(String(32), ForeignKey("executions.id"), index=True)
    node_id: Mapped[str] = mapped_column(String(100))
    node_type: Mapped[str] = mapped_column(String(60))
    node_name: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    started_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=True)
    input_summary: Mapped[dict] = mapped_column(JSON, nullable=True)
    output_summary: Mapped[dict] = mapped_column(JSON, nullable=True)
    error: Mapped[dict] = mapped_column(JSON, nullable=True)
    provider_configured: Mapped[str] = mapped_column(String(30), nullable=True)
    provider_used: Mapped[str] = mapped_column(String(30), nullable=True)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)

    execution: Mapped["Execution"] = relationship(back_populates="node_executions")


class Webhook(Base):
    __tablename__ = "webhooks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    webhook_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=lambda: uuid.uuid4().hex)
    workflow_id: Mapped[str] = mapped_column(String(32), ForeignKey("workflows.id"), index=True)
    mode: Mapped[str] = mapped_column(String(10), default="test")  # test / production
    secret_hash: Mapped[str] = mapped_column(String(128), nullable=True)
    secret_preview: Mapped[str] = mapped_column(String(20), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now)
    last_triggered_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str] = mapped_column(String(20), nullable=True)
    total_triggers: Mapped[int] = mapped_column(Integer, default=0)


class Schedule(Base):
    __tablename__ = "schedules"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    workflow_id: Mapped[str] = mapped_column(String(32), ForeignKey("workflows.id"), index=True)
    interval_seconds: Mapped[int] = mapped_column(Integer, default=3600)
    description: Mapped[str] = mapped_column(String(120), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    running: Mapped[bool] = mapped_column(Boolean, default=False)
    last_run_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=True)
    next_run_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now)
    last_status: Mapped[str] = mapped_column(String(20), nullable=True)


class WorkflowData(Base):
    """Generic internal data store used by the Save Data / Read Data nodes."""

    __tablename__ = "workflow_data"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    collection: Mapped[str] = mapped_column(String(100), index=True)
    workflow_id: Mapped[str] = mapped_column(String(32), nullable=True, index=True)
    execution_id: Mapped[str] = mapped_column(String(32), nullable=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now, index=True)


class AutomationLog(Base):
    """System-level events: schedule fired, webhook received, scheduler errors."""

    __tablename__ = "automation_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    event_type: Mapped[str] = mapped_column(String(50), index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    workflow_id: Mapped[str] = mapped_column(String(32), nullable=True)
    execution_id: Mapped[str] = mapped_column(String(32), nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now, index=True)


class AILog(Base):
    __tablename__ = "ai_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    execution_id: Mapped[str] = mapped_column(String(32), index=True, nullable=True)
    node_id: Mapped[str] = mapped_column(String(100), nullable=True)
    provider_configured: Mapped[str] = mapped_column(String(30), nullable=True)
    provider_used: Mapped[str] = mapped_column(String(30), nullable=True)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now, index=True)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    type: Mapped[str] = mapped_column(String(50))
    message: Mapped[str] = mapped_column(Text, default="")
    workflow_id: Mapped[str] = mapped_column(String(32), nullable=True)
    execution_id: Mapped[str] = mapped_column(String(32), nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now, index=True)


class Settings_(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
