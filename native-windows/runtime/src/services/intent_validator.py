from src.data_models import AssistantIntent, ValidationIssue, ValidationSeverity


def validate_assistant_intent(intent: AssistantIntent) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if intent.needs_clarification and intent.actions:
        issues.append(
            ValidationIssue(
                code="clarification_with_actions",
                severity=ValidationSeverity.ERROR,
                message="Intent marked as needs_clarification must not include actions.",
            )
        )
    return issues
