"""
FlowForge AI - Pydantic schemas for API request/response validation.
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class NodePosition(BaseModel):
    x: float = 0
    y: float = 0


class NodeDef(BaseModel):
    id: str
    type: str
    name: str = ""
    position: NodePosition = Field(default_factory=NodePosition)
    config: dict[str, Any] = Field(default_factory=dict)
    on_failure: str = "stop"  # stop / continue / retry
    retry_count: int = 0
    retry_delay_seconds: int = 2


class EdgeDef(BaseModel):
    id: str
    source_node: str
    source_port: str = "out"
    target_node: str
    target_port: str = "in"


class WorkflowDefinition(BaseModel):
    nodes: list[NodeDef] = Field(default_factory=list)
    edges: list[EdgeDef] = Field(default_factory=list)
    variables: dict[str, Any] = Field(default_factory=dict)


class WorkflowCreate(BaseModel):
    name: str
    description: str = ""
    definition: WorkflowDefinition = Field(default_factory=WorkflowDefinition)


class WorkflowUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    definition: Optional[WorkflowDefinition] = None


class RunWorkflowRequest(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)


class WebhookCreate(BaseModel):
    workflow_id: str
    mode: str = "test"
    secret: Optional[str] = None


class ScheduleCreate(BaseModel):
    workflow_id: str
    interval_seconds: int
    description: str = ""
    enabled: bool = True


class ScheduleUpdate(BaseModel):
    interval_seconds: Optional[int] = None
    description: Optional[str] = None
    enabled: Optional[bool] = None


class AIGenerateWorkflowRequest(BaseModel):
    description: str


class AIReviewWorkflowRequest(BaseModel):
    workflow_id: str
