from typing import Any

from src.data_models import AssistantIntent


def parse_assistant_intent(intent: Any) -> AssistantIntent:
    if hasattr(intent, "model_dump"):
        # Preserve omitted update fields while retaining explicitly supplied nulls.
        return AssistantIntent.model_validate(intent.model_dump(mode="json", exclude_unset=True))
    return AssistantIntent.model_validate(intent)
