"""Read tools exposed by the native agent, backed by the same domain services."""
import json

from src.data_models import AssistantIntent
from src.services.action_executor import execute_assistant_intent
from src.services.timetable_agent_context import inspect_school
from src.services.timetable_agent_skills import skill_instructions
from src.state_manager import StateManager


def run_agent_tool(command, payload):
    value = json.loads(payload or "{}") if isinstance(payload, str) else payload
    if not isinstance(value, dict):
        raise ValueError("Τα στοιχεία της ενέργειας δεν είναι έγκυρα.")
    if command == "load-agent-skill":
        name = str(value.get("name") or "")
        return {"status": "ok", "saved": False, "name": name, "instructions": skill_instructions([name])}
    manager = StateManager()
    if command == "inspect-school":
        return inspect_school(manager.data, value)
    intent = AssistantIntent.model_validate(value.get("intent", value))
    _, result = execute_assistant_intent(manager.data, intent)
    return {"status": "ok", "saved": False, "preview": True, "applied": result.applied,
            "validation_errors": result.errors, "validation_warnings": result.warnings,
            "needs_user_clarification": result.needs_clarification,
            "clarification_question": result.clarification_question,
            "would_generate_schedule": result.trigger_generate_schedule}
