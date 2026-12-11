"""Shared registered subject and section rules; full-week context."""
from src.domain.enums import ConstraintType as CT


def add_subject_section_rules(context):
    model = context.model
    payload = context.payload
    teacher_working = context.teacher_working
    section_working = context.section_working
    teacher_daily_loads = context.teacher_daily_loads
    lessons = context.lessons
    lesson_vars = context.lesson_vars
    lesson_options = context.lesson_options
    requirement_slot_vars = context.requirement_slot_vars
    requirement_day_active = context.requirement_day_active
    requirement_period_active = context.requirement_period_active
    shadow_ids = context.shadow_ids
    day_values = context.day_values
    num_days = context.num_days
    num_periods = context.num_periods
    teacher_ids = context.teacher_ids
    soft_max_period_terms = []
    subject_scope_constraints = [
        c for c in payload.constraints
        if getattr(getattr(c, "scope", None), "value", getattr(c, "scope", None)) == "subject"
    ]
    for constraint in subject_scope_constraints:
        subject_id = str(getattr(constraint, "subject_id", "") or "")
        if not subject_id:
            continue
        ctype = constraint.constraint_type
        matching_reqs = [
            r for r in payload.teaching_requirements
            if r.subject_id == subject_id and r.id not in shadow_ids and int(r.hours_per_week) >= 2
        ]

        # Explicit spread rules use the same aggregated pupil paths. Their
        # hard/preference choice is independent of the general block exception.
        if ctype == CT.SUBJECT_SPREAD:
            from src.solvers.subject_distribution_constraints import add_subject_distribution
            terms, diagnostics = add_subject_distribution(context, explicit_rule=constraint)
            soft_max_period_terms.extend(terms)
            if context.distribution_diagnostics is not None:
                context.distribution_diagnostics.extend(diagnostics)

        # MIN_DAYS_BETWEEN_SUBJECT σε subject scope: ισχύει για όλα τα
        # τμήματα/αναθέσεις του μαθήματος.
        elif ctype == CT.MIN_DAYS_BETWEEN_SUBJECT:
            gap_days = int(getattr(constraint, "min_days_apart", None) or 2)
            weight = int(constraint.weight or 20)
            for req in matching_reqs:
                for first_day in range(num_days):
                    for second_day in range(first_day + 1, min(first_day + gap_days, num_days)):
                        first_active = requirement_day_active(req.id, first_day)
                        second_active = requirement_day_active(req.id, second_day)
                        if constraint.is_hard:
                            model.Add(first_active + second_active <= 1)
                        else:
                            close_var = model.NewBoolVar(
                                f"smindays_{req.id}_{first_day}_{second_day}_{constraint.id}"
                            )
                            model.Add(first_active + second_active - 1 <= close_var)
                            soft_max_period_terms.append(weight * close_var)

    # ── Section-scope: SECTION_EARLY_FINISH ──────────────────────────
    section_scope_constraints = [
        c for c in payload.constraints
        if getattr(getattr(c, "scope", None), "value", getattr(c, "scope", None)) == "section"
    ]
    for constraint in section_scope_constraints:
        if constraint.constraint_type != CT.SECTION_EARLY_FINISH:
            continue
        target_section_id = str(getattr(constraint, "section_id", "") or "")
        limit = getattr(constraint, "period", None)
        if not target_section_id or not limit or int(limit) >= num_periods:
            continue
        weight = int(constraint.weight or 25)
        pinned_day = getattr(constraint, "day", None)
        pinned_day_value = pinned_day.value if hasattr(pinned_day, "value") else (str(pinned_day) if pinned_day else None)
        for day_idx in range(num_days):
            if pinned_day_value and day_values[day_idx] != pinned_day_value:
                continue
            for period_idx in range(int(limit), num_periods):
                work_var = section_working.get((target_section_id, day_idx, period_idx))
                if work_var is None:
                    continue
                if constraint.is_hard:
                    model.Add(work_var == 0)
                else:
                    soft_max_period_terms.append(weight * work_var)


    return soft_max_period_terms
