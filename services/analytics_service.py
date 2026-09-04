"""
FlowForge AI - Analytics service.

Every number here is computed from real rows in the database -- nothing
is randomly generated. If there is no execution history yet, the numbers
are simply zero.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter

from sqlalchemy import func

from database import session_scope
from models import AILog, Execution, NodeExecution, Schedule, Webhook, Workflow


def get_dashboard_summary() -> dict:
    with session_scope() as db:
        total_workflows = db.query(func.count(Workflow.id)).scalar() or 0
        active_workflows = db.query(func.count(Workflow.id)).filter(Workflow.status == "active").scalar() or 0

        today_start = dt.datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        executions_today = db.query(func.count(Execution.id)).filter(Execution.started_at >= today_start).scalar() or 0

        total_executions = db.query(func.count(Execution.id)).scalar() or 0
        successful = db.query(func.count(Execution.id)).filter(Execution.status == "success").scalar() or 0
        failed = db.query(func.count(Execution.id)).filter(Execution.status.in_(["failed", "partially_failed"])).scalar() or 0
        success_rate = round((successful / total_executions) * 100, 1) if total_executions else 0.0

        active_webhooks = db.query(func.count(Webhook.id)).filter(Webhook.enabled.is_(True)).scalar() or 0
        scheduled_workflows = db.query(func.count(Schedule.id)).filter(Schedule.enabled.is_(True)).scalar() or 0
        ai_calls = db.query(func.count(AILog.id)).scalar() or 0

        return {
            "total_workflows": total_workflows,
            "active_workflows": active_workflows,
            "executions_today": executions_today,
            "success_rate": success_rate,
            "failed_executions": failed,
            "active_webhooks": active_webhooks,
            "scheduled_workflows": scheduled_workflows,
            "ai_calls": ai_calls,
            "total_executions": total_executions,
        }


def get_analytics() -> dict:
    with session_scope() as db:
        total = db.query(func.count(Execution.id)).scalar() or 0
        successful = db.query(func.count(Execution.id)).filter(Execution.status == "success").scalar() or 0
        failed = db.query(func.count(Execution.id)).filter(Execution.status.in_(["failed", "partially_failed"])).scalar() or 0
        success_rate = round((successful / total) * 100, 1) if total else 0.0

        avg_duration = db.query(func.avg(Execution.duration_ms)).filter(Execution.duration_ms.isnot(None)).scalar()
        avg_duration = round(avg_duration, 0) if avg_duration else 0

        workflow_counts = (
            db.query(Execution.workflow_name, func.count(Execution.id))
            .group_by(Execution.workflow_name)
            .order_by(func.count(Execution.id).desc())
            .limit(5)
            .all()
        )
        most_used = [{"workflow_name": name or "Unknown", "executions": count} for name, count in workflow_counts]

        failed_node_rows = (
            db.query(NodeExecution.node_type, func.count(NodeExecution.id))
            .filter(NodeExecution.status == "failed")
            .group_by(NodeExecution.node_type)
            .order_by(func.count(NodeExecution.id).desc())
            .limit(5)
            .all()
        )
        most_failed_nodes = [{"node_type": t, "failures": c} for t, c in failed_node_rows]

        provider_rows = db.query(AILog.provider_used, func.count(AILog.id)).filter(AILog.provider_used.isnot(None)).group_by(AILog.provider_used).all()
        provider_usage = [{"provider": p, "calls": c} for p, c in provider_rows]

        fallback_count = db.query(func.count(AILog.id)).filter(AILog.fallback_used.is_(True)).scalar() or 0

        status_counter = Counter()
        for (status,) in db.query(Execution.status).all():
            status_counter[status] += 1

        return {
            "total_executions": total,
            "successful_executions": successful,
            "failed_executions": failed,
            "success_rate": success_rate,
            "average_duration_ms": avg_duration,
            "most_used_workflows": most_used,
            "most_failed_nodes": most_failed_nodes,
            "ai_provider_usage": provider_usage,
            "ai_fallback_count": fallback_count,
            "status_breakdown": dict(status_counter),
        }
