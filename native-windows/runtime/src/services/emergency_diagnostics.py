"""Named infeasibility evidence without changing a rule or rerunning a solver."""
from collections import Counter, defaultdict
import re
from src.services.editable_schedule_rules import active_constraints
from src.services.emergency_occurrences import lesson_name, weekly_overlay
from src.services.emergency_rule_audit import audit_registered_rules, DAY_NAMES
from src.services.teacher_load_balance import available_teacher_days, assigned_teacher_hours
from src.services.emergency_occurrences import participants
from src.services.emergency_attendance import teachers_with_cancelled_day, emergency_pupil_rows
from src.services.emergency_rule_projection import project_emergency_adjacency_rules
from src.services.emergency_fixed_availability import fixed_availability_evidence
from src.services.emergency_fixed_daily_rules import project_fixed_daily_rules


def teacher_capacity_diagnostics(data, built, day):
    """Prove a shortage from actual model options, without guessing a rule cause.

    Only teachers needed in every staffing alternative count. A small bipartite
    matching also detects subsets of lessons competing for the same few slots.
    Other teachers and all their constraints are ignored, so a shortage here is
    a necessary obstruction, never a speculative unsatisfiable core.
    """
    if not hasattr(built, 'option_entries'):
        return []
    demands = defaultdict(list)
    possible = defaultdict(set)
    for index in range(built.fixed_count, len(built.entries)):
        options = [(pi, participants(built.option_entries[index, pi])) for _, pi, _ in built.options[index]]
        if not options:
            continue  # Already diagnosed as an occurrence with no permitted slot.
        for pi, teachers in options:
            for teacher_id in teachers:
                possible[teacher_id].add(pi + 1)
        mandatory = set.intersection(*(teachers for _, teachers in options))
        for teacher_id in mandatory:
            demands[teacher_id].append({pi + 1 for pi, _ in options})
    names = {teacher.id: teacher.name for teacher in data.teachers}
    messages = []
    from src.services.external_school_calendar import external_calendar
    for (teacher_id, weekday), cell in external_calendar(data).items():
        if weekday == day:
            possible[teacher_id].update(cell['teaching'])
    for rule in active_constraints(data):
        if (rule.is_hard and rule.constraint_type.value == 'teacher_start_period'
                and (rule.day is None or rule.day.value == day) and rule.teacher_id in demands
                and (rule.period or 1) not in possible[rule.teacher_id]):
            messages.append(f"{names.get(rule.teacher_id, rule.teacher_id)}: ο υποχρεωτικός κανόνας απαιτεί έναρξη "
                f"την {rule.period or 1}η ώρα, αλλά δεν υπάρχει διαθέσιμο μάθημα σε αυτή την ώρα μετά τις απουσίες "
                "και τους περιορισμούς διαθεσιμότητας. Η υποχρεωτική ώρα έναρξης συγκρούεται με το έκτακτο.")
    for teacher_id, domains in demands.items():
        owners = {}

        def place(index, seen):
            for period in sorted(domains[index]):
                if period in seen:
                    continue
                seen.add(period)
                if period not in owners or place(owners[period], seen):
                    owners[period] = index
                    return True
            return False

        fitted = sum(place(index, set()) for index in range(len(domains)))
        if fitted < len(domains):
            messages.append(f"{names.get(teacher_id, teacher_id)}: απομένουν {len(domains)} υποχρεωτικές διδακτικές ώρες, "
                f"αλλά μετά τις απουσίες και τα όρια ωραρίου μπορούν να τοποθετηθούν το πολύ {fitted} "
                "σε διαφορετικές επιτρεπτές ώρες. Οι διαθέσιμες ώρες δεν αρκούν για να διατηρηθούν όλα τα μαθήματα.")
        elif data.solver_rules.enforce_max_continuous:
            # Each disjoint run of n possible periods needs at least
            # floor(n / (limit+1)) breaks, even before other rules apply.
            from itertools import groupby
            limit = data.solver_rules.max_continuous_hours
            periods = sorted(set().union(*domains))
            runs = [len(list(g)) for _, g in groupby(enumerate(periods), lambda t: t[1] - t[0])]
            available = sum(n - n // (limit + 1) for n in runs)
            if available < len(domains):
                messages.append(
                    f"{names.get(teacher_id, teacher_id)} χρειάζεται {len(domains)} ώρες διδασκαλίας. "
                    f"Με όριο {limit} συνεχόμενων ωρών χωρούν το πολύ {available} "
                    f"στις διαθέσιμες περιόδους ({', '.join(map(str, periods))}).")
        # A mandatory zero-gap working day must fit in a single run.
        # Include external teaching in the possible bridge through a gap.
        if fitted == len(domains) and any(
                rule.is_hard and rule.constraint_type.value == "teacher_max_gaps"
                and not rule.desired_gaps and rule.teacher_id == teacher_id
                and (not rule.day or rule.day.value == day) for rule in active_constraints(data)):
            from itertools import groupby
            longest = max((len(list(group)) for _, group in groupby(
                enumerate(sorted(possible[teacher_id])), lambda t: t[1] - t[0])), default=0)
            if longest < len(domains):
                messages.append(
                    f"{names.get(teacher_id, teacher_id)} χρειάζεται {len(domains)} ώρες χωρίς κενό. "
                    f"Με τις δηλωμένες απουσίες χωρούν το πολύ {longest} διαδοχικές ώρες.")
    return messages


def infeasible_details(data, snapshot, built, absent_teacher_ids=()):
    result = teacher_capacity_diagnostics(data, built, snapshot.day)
    names = {s.id: s.name for s in data.sections}
    counts = Counter(token for tokens in built.coverage.bundle_cohorts for token in tokens)
    if data.solver_rules.enforce_teacher_daily_presence:
        present = set().union(*(participants(e) for e in snapshot.surviving)) if snapshot.surviving else set()
        absent = set(absent_teacher_ids) | (teachers_with_cancelled_day(snapshot) if hasattr(snapshot, 'absent_section_ids') else set())
        for teacher in data.teachers:
            available = available_teacher_days(data, teacher.id)
            if snapshot.day in available and teacher.id not in absent and teacher.id not in present and assigned_teacher_hours(data, teacher.id) >= len(available):
                result.append(f"{teacher.name}: απαιτείται καθημερινή διδασκαλία στις διαθέσιμες ημέρες, αλλά δεν απομένει μάθημα τη {DAY_NAMES.get(snapshot.day, snapshot.day)}. Δεν προστίθεται άλλη ανάθεση.")
    projected_rules_data, _ = project_emergency_adjacency_rules(data, snapshot)
    projected_rules_data, _ = project_fixed_daily_rules(projected_rules_data, snapshot)
    for rule in active_constraints(projected_rules_data):
        if not rule.is_hard or rule.constraint_type.value != "school_early_finish" or not rule.min_daily_periods: continue
        for sid, cohorts in built.coverage.cohorts.items():
            available = min(counts[c] for c in cohorts)
            required = max(built.minimum_overrides.get((rule.id, c, snapshot.day), rule.min_daily_periods) for c in cohorts)
            if any(counts[c] < built.minimum_overrides.get((rule.id, c, snapshot.day), rule.min_daily_periods) for c in cohorts):
                result.append(f"{names.get(sid, sid)}, {DAY_NAMES.get(snapshot.day, snapshot.day)}: απομένουν το πολύ {available} ώρες για τη λιγότερο καλυμμένη υποομάδα, ενώ απαιτούνται τουλάχιστον {required}. Δεν προστίθενται μαθήματα από άλλες ημέρες.")
    overlay = weekly_overlay(data, snapshot.day, snapshot.surviving)
    # A registered adjacency still needs an actual occurrence of both lessons.
    # If absence removes every eligible occurrence, no move can satisfy it.
    for rule in active_constraints(projected_rules_data):
        if not rule.is_hard or rule.constraint_type.value != 'lesson_adjacency':
            continue
        requirements = {r.id: r for r in data.teaching_requirements}
        teacher_names = {t.id: t.name for t in data.teachers}
        subject_names = {s.id: s.name for s in data.subjects}
        eligible = {e.assignment_id for e in overlay.entries() if not rule.day or e.slot.day == rule.day}
        for requirement_id in [rule.anchor_requirement_id, *(link.requirement_id for link in rule.adjacency_links)]:
            if requirement_id in eligible or requirement_id not in requirements:
                continue
            requirement = requirements[requirement_id]
            label = ' · '.join([names.get(requirement.section_id, requirement.section_id),
                               subject_names.get(requirement.subject_id, requirement.subject_id),
                               teacher_names.get(requirement.teacher_id, requirement.teacher_id)])
            result.append(f"Υποχρεωτική γειτνίαση μαθημάτων: δεν απομένει διαθέσιμη ώρα για {label} μετά τις απουσίες. Ο κανόνας απαιτεί πραγματικό μάθημα και δεν μπορεί να ικανοποιηθεί με μετακίνηση άλλης ώρας.")
    by_id = {r.id: r for r in active_constraints(projected_rules_data)}
    fixed_exemptions, _ = fixed_availability_evidence(data, snapshot)
    rows_override = emergency_pupil_rows(data, overlay, snapshot.day, snapshot.absent_section_ids) if getattr(snapshot, 'absent_section_ids', ()) else None
    for check in audit_registered_rules(projected_rules_data, overlay, daily_minimum_overrides=built.minimum_overrides,
                                        pupil_rows_override=rows_override, absent_day=snapshot.day,
                                        absent_section_ids=getattr(snapshot, 'absent_section_ids', ()),
                                        fixed_availability_exemptions=fixed_exemptions):
        # Only rules with a per-day violation can identify a fixed weekday as a
        # concrete cause. Weekly-frequency failures are reported as context rules.
        fixed = [d for d in check["days"] if d != snapshot.day]
        rule = by_id[check["rule_id"]]
        daily_types = {"subject_set_daily_limit", "unavailable", "mandatory_off", "specific_period_off", "subject_unavailable", "section_unavailable", "room_unavailable", "teacher_start_period", "teacher_no_gaps", "teacher_desired_gaps", "teacher_max_gaps", "teacher_avoid_first_period", "avoid_first_period", "avoid_last_period", "max_daily_hours", "min_daily_hours", "section_early_finish", "staff_no_overlap", "school_early_finish"}
        daily_rule = rule.constraint_type.value in daily_types or rule.constraint_type.value == "teacher_break_after_consecutive" or (rule.constraint_type.value == "teacher_daily_hours_target" and rule.day is not None) or (rule.constraint_type.value == "teacher_max_period" and rule.min_days is None)
        if daily_rule and check["is_hard"] and check["violation_units"] and fixed:
            result.append(check["label"] + ": υπάρχει παραβίαση σε σταθερή ημέρα (" + ", ".join(DAY_NAMES.get(d, d) for d in fixed) + "), την οποία το έκτακτο δεν επιτρέπεται να αλλάξει.")
        if rule.is_hard and rule.constraint_type.value in {'max_gaps_per_week','teacher_time_region_days'}:
            fixed_week=weekly_overlay(data,snapshot.day,[])
            if rule.constraint_type.value=='max_gaps_per_week':
                from collections import defaultdict
                occupied=defaultdict(set)
                for entry in fixed_week.entries():
                    if rule.teacher_id in participants(entry):occupied[entry.slot.day.value].add(entry.slot.period)
                total=sum(max(ps)-min(ps)+1-len(ps) for ps in occupied.values() if ps)
                if total>rule.max_weekly_gaps:
                    result.append(check['label']+f': οι σταθερές υπόλοιπες ημέρες έχουν ήδη {total} κενά, πάνω από το όριο {rule.max_weekly_gaps}. Η επιλεγμένη ημέρα δεν μπορεί να μειώσει αυτά τα κενά.')
            else:
                from src.services.relation_policies import audit_relation
                audited=audit_relation(data,fixed_week,rule)
                if audited['units']:
                    result.append(check['label']+': οι σταθερές ημέρες υπερβαίνουν ήδη το όριο του χρονικού χάρτη. '+str(audited['observations']))
    names_by_id = {entry.assignment_id: lesson_name(data, entry)
                   for entry in snapshot.surviving + snapshot.fixed}
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(key) for key in
                         sorted(names_by_id, key=len, reverse=True)) + r")(?!\w)") if names_by_id else None
    for message in built.diagnostics:
        # Replace identifiers once; a later short id must not rewrite a teacher
        # name that was already expanded by an earlier substitution.
        result.append(pattern.sub(lambda match: names_by_id[match.group()], message) if pattern else message)
    if not result:
        result.append("Οι συγκρούσεις εκπαιδευτικών/αιθουσών, τα επιλεγμένα όρια λήξης των μαθητικών ομάδων και οι υποχρεωτικοί κανόνες δεν ικανοποιούνται μαζί με μετακινήσεις μέσα στην επιλεγμένη ημέρα.")
    # Do not append the full hard-rule inventory to the causal error list. The
    # native client presents these strings under “Αιτία” and keeps only the
    # first four, so ordinary rules could be mistaken for an unsatisfiable
    # core. Preserved rules are returned separately by the workflow response.
    return list(dict.fromkeys(result))
