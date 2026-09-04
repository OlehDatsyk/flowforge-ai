"""
FlowForge AI - Workflow Engine.

This is the real execution core: it builds a dependency graph from the
workflow's nodes/edges, resolves node implementations through the
NodeRegistry, and executes nodes strictly according to graph dependencies
(never canvas position, never array order). Independent branches run
concurrently via asyncio; branching nodes (condition/switch) determine
which downstream paths are "active"; nodes reachable only through an
inactive path are marked SKIPPED, not executed.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import Any, Awaitable, Callable

from config import settings
from engine.context import WorkflowExecutionContext
from engine.expressions import ExpressionError, resolve_value
from engine.graph import CycleError, WorkflowGraph
from engine.registry import registry
from engine.validator import validate_workflow
from nodes.base import NodeError, NodeExecutionError, NodeResult
from schemas import WorkflowDefinition

logger = logging.getLogger("flowforge.engine")

# Node execution states
PENDING = "pending"
READY = "ready"
RUNNING = "running"
SUCCESS = "success"
FAILED = "failed"
SKIPPED = "skipped"
WAITING = "waiting"
CANCELLED = "cancelled"

# Workflow execution states
WF_QUEUED = "queued"
WF_RUNNING = "running"
WF_SUCCESS = "success"
WF_FAILED = "failed"
WF_PARTIAL = "partially_failed"
WF_CANCELLED = "cancelled"

EventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]


class WorkflowChainDepthExceeded(Exception):
    pass


async def _noop_event(event_type: str, payload: dict[str, Any]) -> None:
    return None


class WorkflowEngine:
    def __init__(self) -> None:
        pass

    async def run(
        self,
        *,
        execution_id: str,
        workflow_id: str,
        workflow_name: str,
        definition: WorkflowDefinition,
        trigger_type: str,
        trigger_input: dict[str, Any],
        chain_depth: int = 0,
        cancel_check: Callable[[], bool] | None = None,
        on_event: EventCallback | None = None,
    ) -> WorkflowExecutionContext:
        on_event = on_event or _noop_event
        cancel_check = cancel_check or (lambda: False)

        if chain_depth > settings.MAX_WORKFLOW_CHAIN_DEPTH:
            raise WorkflowChainDepthExceeded(
                f"Maximum workflow chain depth ({settings.MAX_WORKFLOW_CHAIN_DEPTH}) exceeded. "
                "This protects against runaway recursive workflow triggers."
            )

        context = WorkflowExecutionContext(
            execution_id=execution_id,
            workflow_id=workflow_id,
            workflow_name=workflow_name,
            trigger_type=trigger_type,
            trigger_input=trigger_input or {},
            variables=dict(definition.variables or {}),
            chain_depth=chain_depth,
            status=WF_RUNNING,
        )

        graph = WorkflowGraph(definition.nodes, definition.edges)

        # Defensive re-validation (execution_service should already have
        # validated before calling run(), but the engine never trusts a
        # caller blindly).
        validation = validate_workflow(definition)
        if not validation.valid:
            context.status = WF_FAILED
            await on_event(
                "workflow_failed",
                {"error": {"code": "VALIDATION_FAILED", "message": "; ".join(validation.errors)}},
            )
            return context

        node_by_id = {n.id: n for n in definition.nodes}
        semaphore = asyncio.Semaphore(max(1, settings.MAX_PARALLEL_NODES))

        dep_count: dict[str, int] = {nid: len(graph.dependencies(nid)) for nid in graph.nodes}
        resolved_count: dict[str, int] = {nid: 0 for nid in graph.nodes}
        incoming_active: dict[str, dict[str, bool]] = {nid: {} for nid in graph.nodes}
        ready_event: dict[str, asyncio.Event] = {nid: asyncio.Event() for nid in graph.nodes}
        decision: dict[str, str] = {}  # nid -> "run" | "skip"
        node_active_ports: dict[str, set[str]] = {}
        lock = asyncio.Lock()

        for nid in graph.nodes:
            context.node_status[nid] = PENDING

        await on_event("workflow_started", {"trigger_type": trigger_type, "input": trigger_input})

        def merge_mode(nid: str) -> str | None:
            node_def = node_by_id[nid]
            if node_def.type != "merge":
                return None
            return node_def.config.get("mode", "wait_all")

        # Track which (target, source) pairs have already counted toward resolved_count
        counted: set[tuple[str, str]] = set()

        async def dependency_finished(source_id: str, success: bool, active_ports: set[str]) -> None:
            node_active_ports[source_id] = active_ports if success else set()
            for edge in graph.outgoing(source_id):
                target = edge.target_node
                if target not in graph.nodes:
                    continue
                edge_active = success and (edge.source_port in active_ports)
                async with lock:
                    incoming_active[target][source_id] = incoming_active[target].get(source_id, False) or edge_active
                    key = (target, source_id)
                    if key not in counted:
                        counted.add(key)
                        resolved_count[target] += 1

                    mmode = merge_mode(target)
                    if mmode == "first_available":
                        if edge_active and not ready_event[target].is_set():
                            decision[target] = "run"
                            ready_event[target].set()
                        elif resolved_count[target] >= dep_count[target] and not ready_event[target].is_set():
                            any_active = any(incoming_active[target].values())
                            decision[target] = "run" if any_active else "skip"
                            ready_event[target].set()
                    else:
                        if resolved_count[target] >= dep_count[target] and not ready_event[target].is_set():
                            any_active = any(incoming_active[target].values())
                            decision[target] = "run" if any_active else "skip"
                            ready_event[target].set()

        stop_event = asyncio.Event()

        async def execute_one_node(nid: str) -> None:
            node_def = node_by_id[nid]
            type_def = registry.get(node_def.type)

            if dep_count[nid] > 0:
                await ready_event[nid].wait()
            else:
                decision[nid] = "run"

            if decision.get(nid) == "skip":
                context.node_status[nid] = SKIPPED
                await on_event("node_skipped", {"node_id": nid, "node_type": node_def.type, "reason": "inactive_branch"})
                await dependency_finished(nid, False, set())
                return

            if cancel_check():
                context.node_status[nid] = CANCELLED
                await on_event("node_skipped", {"node_id": nid, "node_type": node_def.type, "reason": "cancelled"})
                await dependency_finished(nid, False, set())
                return

            if stop_event.is_set():
                context.node_status[nid] = SKIPPED
                await on_event("node_skipped", {"node_id": nid, "node_type": node_def.type, "reason": "workflow_stopped"})
                await dependency_finished(nid, False, set())
                return

            executor = type_def.executor_cls() if (type_def and type_def.executor_cls) else None
            if executor is None:
                context.node_status[nid] = FAILED
                err = NodeError("UNKNOWN_NODE_TYPE", f"No executor registered for node type '{node_def.type}'.", nid)
                await on_event("node_failed", {"node_id": nid, "node_type": node_def.type, "error": err.to_dict()})
                await dependency_finished(nid, False, set())
                stop_event.set()
                return

            context.node_status[nid] = RUNNING
            started = dt.datetime.utcnow()
            await on_event(
                "node_started",
                {"node_id": nid, "node_type": node_def.type, "node_name": node_def.name or node_def.id},
            )

            retry_count = min(node_def.retry_count, settings.MAX_NODE_RETRIES) if node_def.on_failure == "retry" else 0
            attempt = 0
            result: NodeResult | None = None

            async with semaphore:
                while True:
                    attempt += 1
                    try:
                        scope = context.to_expression_scope()
                        resolved_config = resolve_value(node_def.config, scope, strict=True)
                        configured_timeout = node_def.config.get("timeout_seconds")
                        if not isinstance(configured_timeout, (int, float)) or configured_timeout <= 0:
                            configured_timeout = settings.MAX_NODE_TIMEOUT_SECONDS
                        timeout = min(configured_timeout, settings.MAX_NODE_TIMEOUT_SECONDS)
                        inputs = {dep: context.get_node_output(dep) for dep in graph.dependencies(nid)}
                        result = await asyncio.wait_for(
                            executor.execute(context, nid, resolved_config, node_def.config, inputs),
                            timeout=timeout,
                        )
                    except asyncio.TimeoutError:
                        result = NodeResult(
                            status="failed",
                            error=NodeError("NODE_TIMEOUT", f"Node timed out after {settings.MAX_NODE_TIMEOUT_SECONDS}s.", nid, retryable=True),
                        )
                    except ExpressionError as exc:
                        result = NodeResult(status="failed", error=NodeError("INVALID_EXPRESSION", str(exc), nid, retryable=False))
                    except NodeExecutionError as exc:
                        result = NodeResult(status="failed", error=NodeError(exc.code, exc.message, nid, exc.retryable))
                    except Exception as exc:  # pragma: no cover - defensive
                        logger.exception("Unhandled node execution error")
                        result = NodeResult(status="failed", error=NodeError("NODE_INTERNAL_ERROR", str(exc), nid, retryable=False))

                    if result.status == "success" or attempt > retry_count:
                        break
                    delay = min(node_def.retry_delay_seconds, 30)
                    await on_event(
                        "node_retry",
                        {"node_id": nid, "node_type": node_def.type, "attempt": attempt, "delay_seconds": delay},
                    )
                    await asyncio.sleep(delay)

            finished = dt.datetime.utcnow()
            duration_ms = int((finished - started).total_seconds() * 1000)

            if result.status == "success":
                context.node_status[nid] = SUCCESS
                context.set_node_output(nid, {"output": result.output, "metadata": result.metadata, "status": "success"})
                await on_event(
                    "node_completed",
                    {
                        "node_id": nid,
                        "node_type": node_def.type,
                        "output": result.output,
                        "metadata": result.metadata,
                        "duration_ms": duration_ms,
                        "retry_count": attempt - 1,
                    },
                )
                await dependency_finished(nid, True, result.active_ports)
            else:
                context.node_status[nid] = FAILED
                context.set_node_output(nid, {"output": {}, "metadata": {}, "status": "failed"})
                err = result.error or NodeError("NODE_FAILED", "Node execution failed.", nid)
                await on_event(
                    "node_failed",
                    {
                        "node_id": nid,
                        "node_type": node_def.type,
                        "error": err.to_dict(),
                        "duration_ms": duration_ms,
                        "retry_count": attempt - 1,
                    },
                )
                await dependency_finished(nid, False, set())
                if node_def.on_failure != "continue":
                    stop_event.set()

        try:
            tasks = [asyncio.create_task(execute_one_node(nid)) for nid in graph.nodes]
            await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=False),
                timeout=settings.MAX_WORKFLOW_EXECUTION_SECONDS,
            )
        except asyncio.TimeoutError:
            for t in tasks:
                if not t.done():
                    t.cancel()
            context.status = WF_FAILED
            await on_event(
                "workflow_failed",
                {"error": {"code": "WORKFLOW_TIMEOUT", "message": f"Workflow exceeded {settings.MAX_WORKFLOW_EXECUTION_SECONDS}s execution limit."}},
            )
            for nid, st in context.node_status.items():
                if st in (PENDING, READY, RUNNING, WAITING):
                    context.node_status[nid] = CANCELLED
            return context

        statuses = list(context.node_status.values())
        if cancel_check():
            context.status = WF_CANCELLED
        elif any(s == FAILED for s in statuses):
            if any(s == SUCCESS for s in statuses):
                context.status = WF_PARTIAL
            else:
                context.status = WF_FAILED
        else:
            context.status = WF_SUCCESS

        event_type = {
            WF_SUCCESS: "workflow_completed",
            WF_PARTIAL: "workflow_completed",
            WF_FAILED: "workflow_failed",
            WF_CANCELLED: "workflow_cancelled",
        }.get(context.status, "workflow_completed")

        await on_event(
            event_type,
            {
                "status": context.status,
                "node_outputs": {k: v for k, v in context.node_outputs.items()},
            },
        )
        return context


workflow_engine = WorkflowEngine()
