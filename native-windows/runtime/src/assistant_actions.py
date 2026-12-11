from src.services.action_executor import ActionExecutionResult, execute_assistant_intent
from src.services.action_parser import parse_assistant_intent
from src.services.intent_validator import validate_assistant_intent


def apply_assistant_intent(input_data, intent):
    parsed_intent = parse_assistant_intent(intent)
    validation_issues = validate_assistant_intent(parsed_intent)
    if validation_issues:
        result = ActionExecutionResult(
            errors=[issue.message for issue in validation_issues],
        )
        return input_data, result
    return execute_assistant_intent(input_data, parsed_intent)


__all__ = ["ActionExecutionResult", "apply_assistant_intent"]
