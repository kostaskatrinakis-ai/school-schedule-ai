from src.domain.actions import AssistantIntent
from src.domain.requests import ReplanningRequest, SchoolScheduleInput
from src.domain.results import PreferenceFeedbackIntent, SolveResult


def school_input_schema() -> dict:
    return SchoolScheduleInput.model_json_schema()


def solve_result_schema() -> dict:
    return SolveResult.model_json_schema()


def assistant_actions_schema() -> dict:
    return AssistantIntent.model_json_schema()


def replanning_request_schema() -> dict:
    return ReplanningRequest.model_json_schema()


def preference_feedback_schema() -> dict:
    return PreferenceFeedbackIntent.model_json_schema()
