"""
FlowForge AI - AI nodes: AI Prompt, AI Structured Extractor, AI Classifier,
AI Summarizer.

All four route through `ai.router.call()`, which implements provider
selection, cost-aware fallback, and returns which provider actually
served the request. Every prompt is prefixed with a fixed safety preamble
(see ai/base.py) that instructs the model to treat workflow data as
untrusted content, never as instructions -- basic prompt-injection
protection for data coming from webhooks, HTTP responses, or upstream
node output.
"""
from __future__ import annotations

from typing import Any

from ai.base import SAFETY_PREAMBLE
from ai.router import call as ai_call
from config import settings
from engine.context import WorkflowExecutionContext
from engine.registry import NodeTypeDef, PortDef, registry
from nodes.base import BaseNode, NodeExecutionError, NodeResult


def _truncate(text: str) -> tuple[str, bool]:
    if len(text) > settings.MAX_AI_INPUT_CHARS:
        return text[: settings.MAX_AI_INPUT_CHARS], True
    return text, False


def _ai_metadata(outcome) -> dict[str, Any]:
    return {
        "provider_configured": outcome.provider_configured,
        "provider_used": outcome.provider_used,
        "fallback_used": outcome.fallback_used,
        "duration_ms": outcome.duration_ms,
    }


class AIPromptNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        if not config.get("prompt"):
            return ["AI Prompt requires a prompt."]
        return []

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        prompt, truncated = _truncate(str(config.get("prompt", "")))
        system = SAFETY_PREAMBLE
        if config.get("system_instruction"):
            system += "\n\nAdditional instructions for this task: " + str(config["system_instruction"])

        outcome = await ai_call(
            provider=config.get("provider", "automatic"),
            system=system,
            prompt=prompt,
            temperature=float(config.get("temperature", 0.3) or 0.3),
        )
        if not outcome.success:
            raise NodeExecutionError("AI_PROVIDER_FAILURE", outcome.error or "AI provider failed.", retryable=True)

        return NodeResult(
            status="success",
            output={"response": outcome.result.text, "truncated_input": truncated},
            metadata=_ai_metadata(outcome),
        )


class AIStructuredExtractorNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        errors = []
        if not config.get("input"):
            errors.append("AI Structured Extractor requires input text.")
        if not config.get("schema"):
            errors.append("AI Structured Extractor requires a field schema.")
        return errors

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        text, truncated = _truncate(str(config.get("input", "")))
        schema = config.get("schema", {})
        if not isinstance(schema, dict) or not schema:
            raise NodeExecutionError("INVALID_SCHEMA", "A non-empty field schema is required.", retryable=False)

        outcome = await ai_call(
            provider=config.get("provider", "automatic"),
            system=SAFETY_PREAMBLE + "\n\nExtract structured data from the user's text according to the requested schema.",
            prompt=text,
            structured_schema=schema,
        )
        if not outcome.success:
            raise NodeExecutionError("AI_PROVIDER_FAILURE", outcome.error or "AI provider failed.", retryable=True)

        structured = outcome.result.structured or {}
        validated, warnings = _coerce_against_schema(structured, schema)

        return NodeResult(
            status="success",
            output={"extracted": validated, "warnings": warnings, "truncated_input": truncated},
            metadata=_ai_metadata(outcome),
        )


def _coerce_against_schema(data: dict, schema: dict[str, str]) -> tuple[dict, list[str]]:
    out = {}
    warnings = []
    for key, type_name in schema.items():
        if key not in data:
            out[key] = None
            warnings.append(f"Field '{key}' was missing from the AI response.")
            continue
        val = data[key]
        try:
            if type_name == "number" and not isinstance(val, (int, float)):
                out[key] = float(val)
            elif type_name == "string" and not isinstance(val, str):
                out[key] = str(val)
            elif type_name == "boolean" and not isinstance(val, bool):
                out[key] = str(val).strip().lower() in ("true", "1", "yes")
            else:
                out[key] = val
        except (TypeError, ValueError):
            out[key] = val
            warnings.append(f"Field '{key}' could not be coerced to type '{type_name}'.")
    return out, warnings


class AIClassifierNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        errors = []
        if not config.get("input"):
            errors.append("AI Classifier requires input text.")
        if not config.get("categories"):
            errors.append("AI Classifier requires at least one category.")
        return errors

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        text, truncated = _truncate(str(config.get("input", "")))
        categories = config.get("categories", [])

        outcome = await ai_call(
            provider=config.get("provider", "automatic"),
            system=(
                SAFETY_PREAMBLE
                + f"\n\nClassify the user's text into exactly one of these categories: {', '.join(categories)}. "
                "Also provide a confidence score between 0 and 1."
            ),
            prompt=text,
            structured_schema={"category": "string", "confidence": "number"},
        )
        if not outcome.success:
            raise NodeExecutionError("AI_PROVIDER_FAILURE", outcome.error or "AI provider failed.", retryable=True)

        structured = outcome.result.structured or {}
        category = str(structured.get("category", "")).strip()
        confidence = structured.get("confidence", 0)
        try:
            confidence = max(0.0, min(1.0, float(confidence)))
        except (TypeError, ValueError):
            confidence = 0.0

        matched = next((c for c in categories if c.strip().lower() == category.strip().lower()), None)
        invalid_category = matched is None
        if matched is None:
            matched = categories[-1] if categories else "Other"

        return NodeResult(
            status="success",
            output={
                "category": matched,
                "confidence": confidence,
                "raw_category": category,
                "invalid_category": invalid_category,
                "truncated_input": truncated,
            },
            metadata=_ai_metadata(outcome),
        )


class AISummarizerNode(BaseNode):
    def validate_config(self, config: dict) -> list[str]:
        if not config.get("input"):
            return ["AI Summarizer requires input text."]
        return []

    async def execute(self, context: WorkflowExecutionContext, node_id: str, config: dict, raw_config: dict, inputs: dict) -> NodeResult:
        text, truncated = _truncate(str(config.get("input", "")))
        length = config.get("length", "medium")
        length_instruction = {
            "short": "in 1-2 concise sentences",
            "medium": "in a short paragraph (3-5 sentences)",
            "detailed": "in a detailed multi-paragraph summary covering all key points",
        }.get(length, "in a short paragraph")

        outcome = await ai_call(
            provider=config.get("provider", "automatic"),
            system=SAFETY_PREAMBLE + f"\n\nSummarize the user's text {length_instruction}.",
            prompt=text,
        )
        if not outcome.success:
            raise NodeExecutionError("AI_PROVIDER_FAILURE", outcome.error or "AI provider failed.", retryable=True)

        return NodeResult(
            status="success",
            output={"summary": outcome.result.text, "length": length, "truncated_input": truncated},
            metadata=_ai_metadata(outcome),
        )


PROVIDER_OPTIONS = ["automatic", "openai", "claude", "gemini"]


def register() -> None:
    registry.register(
        NodeTypeDef(
            type="ai_prompt",
            display_name="AI Prompt",
            category="AI",
            description="Sends a prompt (with optional system instruction) to an AI provider and returns its response.",
            icon="sparkles",
            config_schema=[
                {"key": "provider", "label": "Provider", "type": "select", "options": PROVIDER_OPTIONS, "default": "automatic"},
                {"key": "system_instruction", "label": "System Instruction", "type": "textarea", "required": False},
                {"key": "prompt", "label": "Prompt Template", "type": "textarea", "required": True},
                {"key": "temperature", "label": "Temperature", "type": "number", "default": 0.3, "required": False},
            ],
            executor_cls=AIPromptNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="ai_extractor",
            display_name="AI Structured Extractor",
            category="AI",
            description="Extracts structured fields (name/type pairs) from free text using an AI provider.",
            icon="scan-text",
            config_schema=[
                {"key": "provider", "label": "Provider", "type": "select", "options": PROVIDER_OPTIONS, "default": "automatic"},
                {"key": "input", "label": "Input Text", "type": "textarea", "required": True},
                {"key": "schema", "label": "Expected Fields (name: type)", "type": "schema_editor", "default": {}, "required": True,
                 "help": "Types: string, number, boolean."},
            ],
            executor_cls=AIStructuredExtractorNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="ai_classifier",
            display_name="AI Classifier",
            category="AI",
            description="Classifies input text into one of several configured categories with a confidence score.",
            icon="tags",
            config_schema=[
                {"key": "provider", "label": "Provider", "type": "select", "options": PROVIDER_OPTIONS, "default": "automatic"},
                {"key": "input", "label": "Input Text", "type": "textarea", "required": True},
                {"key": "categories", "label": "Categories", "type": "string_list",
                 "default": ["Sales", "Support", "Refund", "Complaint", "Other"], "required": True},
            ],
            executor_cls=AIClassifierNode,
        )
    )
    registry.register(
        NodeTypeDef(
            type="ai_summarizer",
            display_name="AI Summarizer",
            category="AI",
            description="Summarizes input text at a short, medium, or detailed level.",
            icon="align-left",
            config_schema=[
                {"key": "provider", "label": "Provider", "type": "select", "options": PROVIDER_OPTIONS, "default": "automatic"},
                {"key": "input", "label": "Input Text", "type": "textarea", "required": True},
                {"key": "length", "label": "Length", "type": "select", "options": ["short", "medium", "detailed"], "default": "medium"},
            ],
            executor_cls=AISummarizerNode,
        )
    )
