"""
FlowForge AI - Trigger nodes.

Trigger nodes are always the roots of the workflow graph (no incoming
edges are permitted -- enforced by the validator). Whatever started the
execution (a manual run, an incoming webhook, or the scheduler) already
populated `context.trigger_input`; the trigger node's job is simply to
surface that data as its own output so the timeline/history reads clearly
and `{{nodes.<trigger_id>.output...}}` works the same as `{{trigger...}}`.
"""
from __future__ import annotations

from typing import Any

from engine.context import WorkflowExecutionContext
from engine.registry import NodeTypeDef, PortDef, registry
from nodes.base import BaseNode, NodeResult


class ManualTriggerNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        return NodeResult(status="success", output=context.trigger_input, metadata={"trigger": "manual"})


class WebhookTriggerNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        return NodeResult(status="success", output=context.trigger_input, metadata={"trigger": "webhook"})


class ScheduleTriggerNode(BaseNode):
    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        return NodeResult(status="success", output=context.trigger_input, metadata={"trigger": "schedule"})


def register() -> None:
    registry.register(
        NodeTypeDef(
            type="manual_trigger",
            display_name="Manual Trigger",
            category="Triggers",
            description="Starts the workflow when a user clicks Run Workflow, optionally with initial input data.",
            icon="play",
            input_ports=[],
            output_ports=[PortDef("out", "Out")],
            config_schema=[
                {"key": "initial_input", "label": "Default Input (JSON)", "type": "json", "default": {}, "required": False,
                 "help": "Shown as the default value in the Run Workflow dialog. Users may override it at run time."},
            ],
            executor_cls=ManualTriggerNode,
            is_trigger=True,
        )
    )
    registry.register(
        NodeTypeDef(
            type="webhook_trigger",
            display_name="Webhook Trigger",
            category="Triggers",
            description="Starts the workflow when an HTTP POST is received at this workflow's unique webhook URL.",
            icon="webhook",
            input_ports=[],
            output_ports=[PortDef("out", "Out")],
            config_schema=[
                {"key": "info", "label": "Webhook URL", "type": "webhook_info", "default": "", "required": False,
                 "help": "Create/manage the webhook for this workflow on the Webhooks page after saving."},
            ],
            executor_cls=WebhookTriggerNode,
            is_trigger=True,
        )
    )
    registry.register(
        NodeTypeDef(
            type="schedule_trigger",
            display_name="Schedule Trigger",
            category="Triggers",
            description="Starts the workflow automatically on a recurring interval (managed on the Schedules page).",
            icon="clock",
            input_ports=[],
            output_ports=[PortDef("out", "Out")],
            config_schema=[
                {"key": "info", "label": "Schedule", "type": "schedule_info", "default": "", "required": False,
                 "help": "Create/manage the schedule for this workflow on the Schedules page after saving."},
            ],
            executor_cls=ScheduleTriggerNode,
            is_trigger=True,
        )
    )
