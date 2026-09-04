"""
FlowForge AI - Workflow templates + seeded demo workflows.

Templates are plain Python data (never a stored "global" workflow) -- when
a user creates a workflow from a template, a brand new Workflow +
WorkflowVersion row is created as an independent, editable copy. The
global template definition itself is never mutated.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from database import session_scope
from models import Workflow, WorkflowVersion


def _node(id, type, name, x, y, config=None, on_failure="stop"):
    return {"id": id, "type": type, "name": name, "position": {"x": x, "y": y}, "config": config or {}, "on_failure": on_failure, "retry_count": 0, "retry_delay_seconds": 2}


def _edge(id, src, sport, tgt, tport="in"):
    return {"id": id, "source_node": src, "source_port": sport, "target_node": tgt, "target_port": tport}


TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "ai-customer-classifier",
        "name": "AI Customer Request Classifier",
        "description": "Classifies an incoming customer message and branches on whether it's high priority.",
        "requires_ai": True,
        "definition": {
            "nodes": [
                _node("trigger", "manual_trigger", "Manual Trigger", 80, 200, {"initial_input": {"message": "My order arrived broken and I want a refund immediately."}}),
                _node("input", "input_data", "Input", 340, 200, {"fields": [{"name": "message", "type": "text", "value": "{{trigger.body.message}}"}]}),
                _node("classify", "ai_classifier", "AI Classifier", 600, 200, {"provider": "automatic", "input": "{{nodes.input.output.message}}", "categories": ["Sales", "Support", "Refund", "Complaint", "Other"]}),
                _node("condition", "condition", "Is Refund?", 860, 200, {"field": "{{nodes.classify.output.category}}", "operator": "equals", "value": "Refund"}),
                _node("output_true", "output", "Output: Escalate", 1120, 100, {}),
                _node("output_false", "output", "Output: Standard Queue", 1120, 320, {}),
            ],
            "edges": [
                _edge("e1", "trigger", "out", "input"),
                _edge("e2", "input", "out", "classify"),
                _edge("e3", "classify", "out", "condition"),
                _edge("e4", "condition", "true", "output_true"),
                _edge("e5", "condition", "false", "output_false"),
            ],
        },
    },
    {
        "id": "ai-text-summarizer",
        "name": "AI Text Summarisation",
        "description": "Summarizes a block of input text at a chosen level of detail.",
        "requires_ai": True,
        "definition": {
            "nodes": [
                _node("trigger", "manual_trigger", "Manual Trigger", 80, 200, {"initial_input": {"text": "Paste a long article or report here to summarize it."}}),
                _node("input", "input_data", "Input", 340, 200, {"fields": [{"name": "text", "type": "text", "value": "{{trigger.body.text}}"}]}),
                _node("summarize", "ai_summarizer", "AI Summarizer", 600, 200, {"provider": "automatic", "input": "{{nodes.input.output.text}}", "length": "medium"}),
                _node("output", "output", "Output", 860, 200, {}),
            ],
            "edges": [
                _edge("e1", "trigger", "out", "input"),
                _edge("e2", "input", "out", "summarize"),
                _edge("e3", "summarize", "out", "output"),
            ],
        },
    },
    {
        "id": "webhook-ai-processor",
        "name": "Webhook AI Processor",
        "description": "Receives a webhook, extracts structured fields with AI, and saves the result.",
        "requires_ai": True,
        "definition": {
            "nodes": [
                _node("trigger", "webhook_trigger", "Webhook Trigger", 80, 200, {}),
                _node("extract", "ai_extractor", "AI Structured Extractor", 340, 200, {"provider": "automatic", "input": "{{trigger.body.message}}", "schema": {"name": "string", "request_type": "string", "amount": "number"}}),
                _node("save", "save_data", "Save Data", 600, 200, {"collection": "customer_requests", "data": {"extracted": "{{nodes.extract.output.extracted}}"}}),
                _node("output", "output", "Output", 860, 200, {}),
            ],
            "edges": [
                _edge("e1", "trigger", "out", "extract"),
                _edge("e2", "extract", "out", "save"),
                _edge("e3", "save", "out", "output"),
            ],
        },
    },
    {
        "id": "api-data-analysis",
        "name": "API Data Analysis",
        "description": "Fetches data from a public HTTP API and asks AI to analyse the result.",
        "requires_ai": True,
        "definition": {
            "nodes": [
                _node("trigger", "manual_trigger", "Manual Trigger", 80, 200, {}),
                _node("http", "http_request", "HTTP GET", 340, 200, {"method": "GET", "url": "https://api.github.com", "headers": {}, "query_params": {}}),
                _node("analyze", "ai_prompt", "AI Analysis", 600, 200, {"provider": "automatic", "prompt": "Briefly analyse this API response and describe what kind of service it is:\n{{nodes.http.output.body}}"}),
                _node("output", "output", "Output", 860, 200, {}),
            ],
            "edges": [
                _edge("e1", "trigger", "out", "http"),
                _edge("e2", "http", "out", "analyze"),
                _edge("e3", "analyze", "out", "output"),
            ],
        },
    },
    {
        "id": "customer-support-routing",
        "name": "Customer Support Routing",
        "description": "Webhook-driven support triage that classifies and switches to the right team's output.",
        "requires_ai": True,
        "definition": {
            "nodes": [
                _node("trigger", "webhook_trigger", "Webhook Trigger", 80, 260, {}),
                _node("classify", "ai_classifier", "AI Classifier", 340, 260, {"provider": "automatic", "input": "{{trigger.body.message}}", "categories": ["Sales", "Support", "Refund", "Other"]}),
                _node("switch", "switch", "Route by Category", 600, 260, {"field": "{{nodes.classify.output.category}}", "cases": ["Sales", "Support", "Refund", "Other"]}),
                _node("out_sales", "output", "Sales Queue", 900, 60, {}),
                _node("out_support", "output", "Support Queue", 900, 200, {}),
                _node("out_refund", "output", "Refund Queue", 900, 340, {}),
                _node("out_other", "output", "General Queue", 900, 480, {}),
            ],
            "edges": [
                _edge("e1", "trigger", "out", "classify"),
                _edge("e2", "classify", "out", "switch"),
                _edge("e3", "switch", "case_sales", "out_sales"),
                _edge("e4", "switch", "case_support", "out_support"),
                _edge("e5", "switch", "case_refund", "out_refund"),
                _edge("e6", "switch", "case_other", "out_other"),
            ],
        },
    },
]


def list_templates() -> list[dict[str, Any]]:
    return [{"id": t["id"], "name": t["name"], "description": t["description"], "requires_ai": t["requires_ai"]} for t in TEMPLATES]


def get_template(template_id: str) -> dict[str, Any] | None:
    return next((t for t in TEMPLATES if t["id"] == template_id), None)


def create_workflow_from_template(template_id: str) -> dict[str, Any] | None:
    template = get_template(template_id)
    if template is None:
        return None
    with session_scope() as db:
        workflow = Workflow(name=f"{template['name']} (from template)", description=template["description"], status="draft")
        db.add(workflow)
        db.flush()
        version = WorkflowVersion(workflow_id=workflow.id, version_number=1, definition=template["definition"])
        db.add(version)
        db.flush()
        return {"id": workflow.id, "name": workflow.name}


DEMO_WORKFLOWS: list[dict[str, Any]] = [
    {
        "name": "DEMO: Basic Branching (No AI Required)",
        "description": "DEMO workflow. Demonstrates real branching without needing any AI provider configured.",
        "definition": {
            "nodes": [
                _node("trigger", "manual_trigger", "Manual Trigger", 80, 200, {"initial_input": {"score": 85}}),
                _node("input", "input_data", "Input", 340, 200, {"fields": [{"name": "score", "type": "number", "value": "{{trigger.body.score}}"}]}),
                _node("condition", "condition", "Score >= 80?", 600, 200, {"field": "{{nodes.input.output.score}}", "operator": "greater_than_or_equal", "value": 80}),
                _node("format_pass", "text_formatter", "Format: Pass", 860, 100, {"input": "Great job! Score recorded.", "operation": "uppercase"}),
                _node("format_fail", "text_formatter", "Format: Fail", 860, 320, {"input": "Score below threshold.", "operation": "uppercase"}),
                _node("output", "output", "Output", 1120, 200, {}),
            ],
            "edges": [
                _edge("e1", "trigger", "out", "input"),
                _edge("e2", "input", "out", "condition"),
                _edge("e3", "condition", "true", "format_pass"),
                _edge("e4", "condition", "false", "format_fail"),
                _edge("e5", "format_pass", "out", "output"),
                _edge("e6", "format_fail", "out", "output"),
            ],
        },
    },
    {
        "name": "DEMO: AI Classification Routing",
        "description": "DEMO workflow. Classifies feedback with AI and routes with a Switch node (requires an AI provider key).",
        "definition": {
            "nodes": [
                _node("trigger", "manual_trigger", "Manual Trigger", 80, 200, {"initial_input": {"feedback": "I love the new dashboard, but the export button is broken."}}),
                _node("input", "input_data", "Input", 340, 200, {"fields": [{"name": "feedback", "type": "text", "value": "{{trigger.body.feedback}}"}]}),
                _node("classify", "ai_classifier", "AI Classifier", 600, 200, {"provider": "automatic", "input": "{{nodes.input.output.feedback}}", "categories": ["Sales", "Support", "Refund", "Complaint", "Other"]}),
                _node("switch", "switch", "Route", 860, 200, {"field": "{{nodes.classify.output.category}}", "cases": ["Sales", "Support", "Refund", "Complaint", "Other"]}),
                _node("output", "output", "Output", 1120, 200, {}),
            ],
            "edges": [
                _edge("e1", "trigger", "out", "input"),
                _edge("e2", "input", "out", "classify"),
                _edge("e3", "classify", "out", "switch"),
                _edge("e4", "switch", "case_sales", "output"),
                _edge("e5", "switch", "case_support", "output"),
                _edge("e6", "switch", "case_refund", "output"),
                _edge("e7", "switch", "case_complaint", "output"),
                _edge("e8", "switch", "case_other", "output"),
            ],
        },
    },
]


def seed_demo_workflows() -> None:
    with session_scope() as db:
        for demo in DEMO_WORKFLOWS:
            existing = db.query(Workflow).filter(Workflow.name == demo["name"]).first()
            if existing:
                continue
            workflow = Workflow(name=demo["name"], description=demo["description"], status="draft", is_demo=True)
            db.add(workflow)
            db.flush()
            db.add(WorkflowVersion(workflow_id=workflow.id, version_number=1, definition=demo["definition"]))
