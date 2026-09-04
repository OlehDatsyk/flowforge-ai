"""
FlowForge AI - Storage nodes: Save Data, Read Data.

Both nodes go through the same safe internal data-store abstraction
(the `workflow_data` table via SQLAlchemy). There is no "Execute Arbitrary
SQL" node in this project -- filters are structured and validated, never
raw SQL strings.
"""
from __future__ import annotations

from typing import Any

from database import session_scope
from engine.context import WorkflowExecutionContext
from engine.registry import NodeTypeDef, PortDef, registry
from models import WorkflowData
from nodes.base import BaseNode, NodeExecutionError, NodeResult

FILTER_OPS = {
    "equals": lambda a, b: a == b,
    "not_equals": lambda a, b: a != b,
    "contains": lambda a, b: str(b) in str(a),
    "greater_than": lambda a, b: _safe_float(a) > _safe_float(b),
    "less_than": lambda a, b: _safe_float(a) < _safe_float(b),
}


def _safe_float(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


class SaveDataNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        if not config.get("collection"):
            return ["Save Data requires a collection name."]
        return []

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        collection = str(config.get("collection"))
        data = config.get("data")
        if not isinstance(data, dict):
            data = {"value": data}

        try:
            with session_scope() as db:
                record = WorkflowData(
                    collection=collection,
                    workflow_id=context.workflow_id,
                    execution_id=context.execution_id,
                    data=data,
                )
                db.add(record)
                db.flush()
                record_id = record.id
        except Exception as exc:
            raise NodeExecutionError("DATABASE_ERROR", f"Could not save data: {exc}", retryable=True)

        return NodeResult(status="success", output={"id": record_id, "collection": collection, "data": data})


class ReadDataNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        if not config.get("collection"):
            return ["Read Data requires a collection name."]
        return []

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        collection = str(config.get("collection"))
        filters = config.get("filters", []) or []
        limit = int(config.get("limit", 50) or 50)
        limit = max(1, min(limit, 200))

        try:
            with session_scope() as db:
                query = (
                    db.query(WorkflowData)
                    .filter(WorkflowData.collection == collection)
                    .order_by(WorkflowData.created_at.desc())
                    .limit(500)
                )
                rows = query.all()
                results = []
                for row in rows:
                    match = True
                    for f in filters:
                        field, op, val = f.get("field"), f.get("operator", "equals"), f.get("value")
                        fn = FILTER_OPS.get(op)
                        if not fn:
                            continue
                        actual = row.data.get(field) if isinstance(row.data, dict) else None
                        try:
                            if not fn(actual, val):
                                match = False
                                break
                        except Exception:
                            match = False
                            break
                    if match:
                        results.append({"id": row.id, "data": row.data, "created_at": row.created_at.isoformat()})
                    if len(results) >= limit:
                        break
        except Exception as exc:
            raise NodeExecutionError("DATABASE_ERROR", f"Could not read data: {exc}", retryable=True)

        return NodeResult(status="success", output={"collection": collection, "records": results, "count": len(results)})


def register() -> None:
    registry.register(
        NodeTypeDef(
            type="save_data",
            display_name="Save Data",
            category="Storage",
            description="Saves workflow data into a named collection in FlowForge's internal data store.",
            icon="save",
            config_schema=[
                {"key": "collection", "label": "Collection", "type": "text", "required": True},
                {"key": "data", "label": "Data (JSON)", "type": "json", "required": True},
            ],
            executor_cls=SaveDataNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="read_data",
            display_name="Read Data",
            category="Storage",
            description="Reads records from a named collection using safe structured filters (no raw SQL).",
            icon="search",
            config_schema=[
                {"key": "collection", "label": "Collection", "type": "text", "required": True},
                {"key": "filters", "label": "Filters", "type": "read_filters", "default": [], "required": False},
                {"key": "limit", "label": "Limit", "type": "number", "default": 50, "required": False},
            ],
            executor_cls=ReadDataNode,
        )
    )
