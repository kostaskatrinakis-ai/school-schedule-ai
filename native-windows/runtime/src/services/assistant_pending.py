from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class AssistantPendingTask(BaseModel):
    kind: str
    original_prompt: str = ""
    clarification_question: Optional[str] = None
    raw_intent: Optional[dict[str, Any]] = None
    context: dict[str, Any] = Field(default_factory=dict)
