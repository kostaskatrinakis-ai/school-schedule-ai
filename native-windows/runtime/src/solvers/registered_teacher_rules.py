"""Shared registered teacher rules used by regular and emergency models."""
from src.domain.enums import ConstraintType as CT
from src.solvers.quality_objective import interior_gap


def add_teacher_rules(context):
    model = context.model
    payload = context.payload
    teacher_working = context.teacher_working
    section_working = context.section_working
    teacher_daily_loads = context.teacher_daily_loads
    local_daily_loads = getattr(context, "local_teacher_daily_loads", None) or teacher_daily_loads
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
    teacher_constraints = [
        c for c in payload.constraints
        if getattr(getattr(c, "scope", None), "value", getattr(c, "scope", None)) == "teacher"
    ]

    teacher_transit = getattr(context, "teacher_transit", None) or {}
    soft_max_period_terms = []

    for constraint in teacher_constraints:
        first_term = len(soft_max_period_terms)
        t_id = getattr(constraint, "teacher_id", None)
        if not t_id or t_id not in teacher_ids:
            continue
        ctype = constraint.constraint_type
        selected_day_indices = [i for i,day in enumerate(day_values) if constraint.day is None or day == constraint.day.value]

        # TEACHER_NO_GAPS: χωρίς κενά μέσα στη μέρα.
        # hard → απαγορεύει κάθε κενό· soft → ισχυρή ποινή ανά κενό (default),
        # ώστε ο solver να τα ελαχιστοποιεί χωρίς να βγαίνει αδύνατη λύση.
        if ctype == CT.TEACHER_NO_GAPS:
            if num_periods >= 3:
                weight = int(constraint.weight or 50)
                for day_idx in selected_day_indices:
                    for period_idx in range(1, num_periods - 1):
                        gap_var = model.NewBoolVar(f"tng_{t_id}_{day_idx}_{period_idx}")
                        prev_v = teacher_working[(t_id, day_idx, period_idx - 1)]
                        curr_v = teacher_working[(t_id, day_idx, period_idx)]
                        next_v = teacher_working[(t_id, day_idx, period_idx + 1)]
                        model.Add(gap_var <= prev_v)
                        model.Add(gap_var <= next_v)
                        model.Add(gap_var + curr_v <= 1)
                        model.Add(gap_var >= prev_v + next_v - curr_v - 1)
                        transit = teacher_transit.get((t_id,day_idx,period_idx))
                        if transit is not None:
                            idle = model.NewBoolVar(f"tng_idle_{t_id}_{day_idx}_{period_idx}")
                            model.AddMaxEquality(idle,[gap_var-transit,0])
                            gap_var = idle
                        if constraint.is_hard:
                            model.Add(gap_var == 0)
                        else:
                            soft_max_period_terms.append(weight * gap_var)

        # TEACHER_AVOID_FIRST_PERIOD / AVOID_FIRST_PERIOD: αποφυγή 1ης ώρας.
        # hard → απαγόρευση· soft → ποινή ανά πρώτη ώρα εργασίας.
        elif ctype in (CT.TEACHER_AVOID_FIRST_PERIOD, CT.AVOID_FIRST_PERIOD):
            weight = int(constraint.weight or 20)
            for day_idx in selected_day_indices:
                if constraint.is_hard:
                    model.Add(teacher_working[(t_id, day_idx, 0)] == 0)
                else:
                    soft_max_period_terms.append(weight * teacher_working[(t_id, day_idx, 0)])

        # AVOID_LAST_PERIOD: αποφυγή τελευταίας ώρας.
        elif ctype == CT.AVOID_LAST_PERIOD:
            weight = int(constraint.weight or 20)
            for day_idx in selected_day_indices:
                if constraint.is_hard:
                    model.Add(teacher_working[(t_id, day_idx, num_periods - 1)] == 0)
                else:
                    soft_max_period_terms.append(weight * teacher_working[(t_id, day_idx, num_periods - 1)])

        # MAX_DAILY_HOURS: μέγιστες διδακτικές ώρες ανά ημέρα.
        elif ctype == CT.MAX_DAILY_HOURS:
            limit = getattr(constraint, "max_hours", None) or getattr(constraint, "period", None)
            if limit:
                weight = int(constraint.weight or 25)
                for day_idx in selected_day_indices:
                    load_var = teacher_daily_loads[(t_id, day_idx)]
                    if constraint.is_hard:
                        model.Add(load_var <= int(limit))
                    else:
                        excess = model.NewIntVar(0, num_periods, f"maxdh_excess_{t_id}_{day_idx}")
                        model.Add(excess >= load_var - int(limit))
                        soft_max_period_terms.append(weight * excess)

        # MIN_DAILY_HOURS: όταν ο εκπαιδευτικός έρχεται σχολείο, να έχει
        # τουλάχιστον N ώρες (δεν επιβάλλει παρουσία κάθε μέρα).
        elif ctype == CT.MIN_DAILY_HOURS:
            minimum = getattr(constraint, "min_hours", None) or getattr(constraint, "period", None)
            if minimum:
                weight = int(constraint.weight or 25)
                for day_idx in selected_day_indices:
                    load_var = teacher_daily_loads[(t_id, day_idx)]
                    day_active = model.NewBoolVar(f"mindh_active_{t_id}_{day_idx}")
                    model.Add(load_var >= 1).OnlyEnforceIf(day_active)
                    model.Add(load_var == 0).OnlyEnforceIf(day_active.Not())
                    if constraint.is_hard:
                        model.Add(load_var >= int(minimum)).OnlyEnforceIf(day_active)
                    else:
                        shortfall = model.NewIntVar(0, num_periods, f"mindh_short_{t_id}_{day_idx}")
                        model.Add(shortfall >= int(minimum) * day_active - load_var)
                        soft_max_period_terms.append(weight * shortfall)

        # TEACHER_DAY_OFF: ρεπό. Με συγκεκριμένη μέρα → μηδενικός φόρτος εκείνη
        # τη μέρα. Χωρίς μέρα → τουλάχιστον μία ελεύθερη μέρα, την επιλέγει ο solver.
        elif ctype == CT.TEACHER_DAY_OFF:
            weight = int(constraint.weight or 40)
            pinned_day = getattr(constraint, "day", None)
            pinned_day_value = pinned_day.value if hasattr(pinned_day, "value") else (str(pinned_day) if pinned_day else None)
            if pinned_day_value:
                try:
                    target_day_idx = day_values.index(pinned_day_value)
                except ValueError:
                    target_day_idx = None
                if target_day_idx is not None:
                    load_var = local_daily_loads[(t_id, target_day_idx)]
                    if constraint.is_hard:
                        model.Add(load_var == 0)
                    else:
                        soft_max_period_terms.append(weight * load_var)
            else:
                day_off_vars = []
                for day_idx in range(num_days):
                    off_var = model.NewBoolVar(f"dayoff_{t_id}_{day_idx}_{constraint.id}")
                    model.Add(local_daily_loads[(t_id, day_idx)] == 0).OnlyEnforceIf(off_var)
                    day_off_vars.append(off_var)
                if constraint.is_hard:
                    model.Add(sum(day_off_vars) >= 1)
                else:
                    missed_day_off = model.NewBoolVar(f"no_dayoff_{t_id}_{constraint.id}")
                    model.Add(sum(day_off_vars) >= 1).OnlyEnforceIf(missed_day_off.Not())
                    soft_max_period_terms.append(weight * missed_day_off)

        # MIN_DAYS_BETWEEN_SUBJECT: οι ώρες του ίδιου μαθήματος να απέχουν
        # τουλάχιστον N ημέρες (default 2 = όχι συνεχόμενες μέρες).
        elif ctype == CT.MIN_DAYS_BETWEEN_SUBJECT:
            gap_days = int(getattr(constraint, "min_days_apart", None) or 2)
            subject_id = getattr(constraint, "subject_id", None)
            weight = int(constraint.weight or 20)
            matching_reqs = [
                r for r in payload.teaching_requirements
                if r.teacher_id == t_id and r.id not in shadow_ids
                and (not subject_id or r.subject_id == subject_id)
                and int(r.hours_per_week) >= 2
            ]
            for req in matching_reqs:
                for first_day in range(num_days):
                    for second_day in range(first_day + 1, min(first_day + gap_days, num_days)):
                        first_active = requirement_day_active(req.id, first_day)
                        second_active = requirement_day_active(req.id, second_day)
                        if constraint.is_hard:
                            model.Add(first_active + second_active <= 1)
                        else:
                            close_var = model.NewBoolVar(f"mindays_{req.id}_{first_day}_{second_day}_{constraint.id}")
                            model.Add(first_active + second_active - 1 <= close_var)
                            soft_max_period_terms.append(weight * close_var)

        # TEACHER_CONSECUTIVE_SUBJECT: οι ώρες του ίδιου μαθήματος μέσα στην
        # ίδια μέρα σχηματίζουν συνεχόμενο μπλοκ (χωρίς τρύπες ενδιάμεσα).
        elif ctype == CT.TEACHER_CONSECUTIVE_SUBJECT:
            subject_id = getattr(constraint, "subject_id", None)
            section_id = getattr(constraint, "section_id", None)
            minimum_block = getattr(constraint, "min_consecutive_periods", None)
            weight = int(constraint.weight or 30)
            matching_reqs = [
                r for r in payload.teaching_requirements
                if r.teacher_id == t_id and r.id not in shadow_ids
                and (not subject_id or r.subject_id == subject_id)
                and (not section_id or r.section_id == section_id)
                and (int(r.hours_per_week) >= 2 or minimum_block)
            ]
            for req in matching_reqs:
                minimum_block = (context.consecutive_minimum_overrides or {}).get((constraint.id, req.id), constraint.min_consecutive_periods)
                block_starts = []
                for day_idx in range(num_days):
                    if constraint.day and day_values[day_idx] != constraint.day.value:
                        continue
                    period_actives = [
                        requirement_period_active(req.id, day_idx, period_idx)
                        for period_idx in range(num_periods)
                    ]
                    if minimum_block:
                        for start in range(num_periods - minimum_block + 1):
                            window = period_actives[start:start + minimum_block]
                            active = model.NewBoolVar(f"csub_block_{req.id}_{day_idx}_{start}_{constraint.id}")
                            for cell in window:
                                model.Add(active <= cell)
                            model.Add(active >= sum(window) - minimum_block + 1)
                            block_starts.append(active)
                    for first in range(num_periods - 2):
                        for middle in range(first + 1, num_periods - 1):
                            for last in range(middle + 1, num_periods):
                                if constraint.is_hard:
                                    model.Add(
                                        period_actives[first] + period_actives[last] - period_actives[middle] <= 1
                                    )
                                else:
                                    split_var = model.NewBoolVar(
                                        f"csub_split_{req.id}_{day_idx}_{first}_{middle}_{last}"
                                    )
                                    model.Add(
                                        period_actives[first] + period_actives[last] - period_actives[middle] - 1
                                        <= split_var
                                    )
                                    soft_max_period_terms.append(weight * split_var)

                if minimum_block:
                    if constraint.is_hard:
                        model.Add(sum(block_starts) >= 1)
                    else:
                        missing_block = model.NewBoolVar(f"csub_missing_{req.id}_{constraint.id}")
                        model.Add(sum(block_starts) >= 1).OnlyEnforceIf(missing_block.Not())
                        model.Add(sum(block_starts) == 0).OnlyEnforceIf(missing_block)
                        soft_max_period_terms.append(weight * missing_block)

        # TEACHER_SECTION_DAY: pin teacher-section to a specific day
        elif ctype == CT.TEACHER_SECTION_DAY:
            pin_section_id = getattr(constraint, "section_id", None)
            pin_day = getattr(constraint, "day", None)
            if pin_section_id and pin_day:
                pin_day_value = pin_day.value if hasattr(pin_day, "value") else str(pin_day)
                try:
                    target_day_idx = day_values.index(pin_day_value)
                except ValueError:
                    continue
                matching_reqs = [
                    r for r in payload.teaching_requirements
                    if r.teacher_id == t_id and str(r.section_id) == str(pin_section_id) and r.id not in shadow_ids
                ]
                for req in matching_reqs:
                    req_lessons = [l for l in lessons if l.requirement_id == req.id]
                    for lesson in req_lessons:
                        for day_idx in range(num_days):
                            if day_idx == target_day_idx:
                                continue
                            for option in lesson_options.get(lesson.id, []):
                                if option[0] == day_idx:
                                    k = (lesson.id, day_idx, option[1], option[2])
                                    if k in lesson_vars:
                                        model.Add(lesson_vars[k] == 0)

        # TEACHER_DESIRED_GAPS: teacher wants exactly N gaps per day
        elif ctype == CT.TEACHER_DESIRED_GAPS:
            desired = getattr(constraint, "desired_gaps", None)
            if desired is not None and num_periods >= 3:
                for day_idx in selected_day_indices:
                    gap_vars_day = []
                    for period_idx in range(1, num_periods - 1):
                        gap_var = interior_gap(model, [teacher_working[(t_id, day_idx, p)] for p in range(num_periods)], period_idx, f"tdg_{t_id}_{day_idx}_{period_idx}") - teacher_transit.get((t_id, day_idx, period_idx), 0)
                        gap_vars_day.append(gap_var)
                    if gap_vars_day:
                        if constraint.is_hard:
                            model.Add(sum(gap_vars_day) == int(desired))
                        else:
                            diff_var = model.NewIntVar(0, num_periods, f"tdg_diff_{t_id}_{day_idx}")
                            gap_sum = model.NewIntVar(0, num_periods, f"tdg_sum_{t_id}_{day_idx}")
                            model.Add(gap_sum == sum(gap_vars_day))
                            model.AddAbsEquality(diff_var, gap_sum - int(desired))
                            soft_max_period_terms.append(int(constraint.weight or 10) * diff_var)

        # TEACHER_MAX_GAPS: το πολύ N κενά ανά μέρα.
        # hard → sum κενών ≤ N· soft → ποινή για όσα ξεπερνούν το N (default).
        elif ctype == CT.TEACHER_MAX_GAPS:
            max_gaps = getattr(constraint, "desired_gaps", None)
            if max_gaps is not None and num_periods >= 3:
                weight = int(constraint.weight or 30)
                for day_idx in selected_day_indices:
                    gap_vars_day = []
                    for period_idx in range(1, num_periods - 1):
                        gap_var = interior_gap(model, [teacher_working[(t_id, day_idx, p)] for p in range(num_periods)], period_idx, f"tmg_{t_id}_{day_idx}_{period_idx}") - teacher_transit.get((t_id, day_idx, period_idx), 0)
                        gap_vars_day.append(gap_var)
                    if gap_vars_day:
                        if constraint.is_hard:
                            model.Add(sum(gap_vars_day) <= int(max_gaps))
                        else:
                            excess = model.NewIntVar(0, num_periods, f"tmg_excess_{t_id}_{day_idx}")
                            model.Add(excess >= sum(gap_vars_day) - int(max_gaps))
                            soft_max_period_terms.append(weight * excess)
        from src.services.automatic_workload_balance import record_gap_preference
        record_gap_preference(context, constraint, soft_max_period_terms[first_term:])

    return soft_max_period_terms
