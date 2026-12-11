"""One constraint context for existing regular and separate emergency schedules."""
from dataclasses import dataclass, field
from typing import Any
from src.solvers.registered_teacher_rules import add_teacher_rules
from src.solvers.registered_subject_rules import add_subject_section_rules
from src.solvers.editable_rule_constraints import add_editable_rules


@dataclass
class RegisteredRuleContext:
    model: Any
    payload: Any
    teacher_working: Any
    section_working: Any
    teacher_daily_loads: Any
    lessons: Any
    lesson_vars: Any
    lesson_options: Any
    requirement_slot_vars: Any
    requirement_day_active: Any
    requirement_period_active: Any
    shadow_ids: Any
    day_values: Any
    num_days: Any
    num_periods: Any
    teacher_ids: Any
    locked_entries_by_assignment: Any = None
    pupil_daily_working: Any = None
    distribution_overrides: Any = None
    distribution_diagnostics: Any = None
    gap_teacher_ids: Any = None
    consecutive_minimum_overrides: Any = None
    early_finish_empty_days: Any = None
    local_teacher_working: Any = None
    local_teacher_daily_loads: Any = None
    teacher_transit: Any = None
    declared_gap_terms: Any = field(default_factory=dict)


def add_registered_rules(context):
    terms = add_teacher_rules(context) + add_subject_section_rules(context)
    from src.services.teacher_daily_hours_target import add_teacher_daily_hours_targets
    terms.extend(add_teacher_daily_hours_targets(context))
    from src.services.teacher_break_rule import add_teacher_break_rules
    terms.extend(add_teacher_break_rules(context))
    from src.solvers.gap_policies import add_gap_policies
    terms.extend(add_gap_policies(context))
    from src.solvers.relation_constraints import add_relation_constraints
    terms.extend(add_relation_constraints(context))
    terms.extend(add_editable_rules(context.model, context.payload, context.teacher_working,
        context.section_working, context.lessons, context.lesson_vars, context.lesson_options,
        context.locked_entries_by_assignment, context.pupil_daily_working, context.early_finish_empty_days, context.local_teacher_working))
    return terms
