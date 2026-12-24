"""Validate candidate identity, original day horizons, coverage and full-week rules."""
from collections import Counter, defaultdict
from src.services.emergency_supervision import supervision_report
from src.services.emergency_occurrences import participants, source_digest, snapshot_occurrences, weekly_overlay, change_ledger
from src.services.emergency_pupil_coverage import build_pupil_coverage, emergency_minimum_overrides
from src.services.emergency_rule_audit import audit_registered_rules, DAY_NAMES
from src.services.editable_schedule_rules import required_room_id
from src.services.teacher_load_balance import available_teacher_days, assigned_teacher_hours
from src.services.teaching_rotation import rotation_groups
from src.services.pupil_coverage import minimum_pupil_errors, pupil_gap_errors, pupil_schedule_rows
from src.solvers.common import room_candidate_cost
from src.solvers.emergency_day_model import fixed_bundles, original_bundle_horizons
from src.services.emergency_attendance import present_day_data, emergency_pupil_rows, teachers_with_cancelled_day, teachers_without_pupils
from src.services.emergency_rule_projection import project_emergency_adjacency_rules
from src.services.emergency_fixed_availability import fixed_availability_evidence
from src.services.emergency_fixed_daily_rules import project_fixed_daily_rules
from src.services.emergency_preference_policy import teacher_absence_preferences


def identity(entry):
    return (entry.assignment_id, entry.teacher_id, entry.subject_id, entry.section_id, entry.room_id, entry.co_teacher_id)


def validate_day_candidate(data, day, absent, closed, schedule, digest=None, absent_section_ids=(), absent_teacher_periods=None, allow_day_extension=False, presence_data=None, retained_soft_rule_ids=()):
    errors = []
    if digest is not None and digest != source_digest(data):
        return {"errors": ["Το κανονικό πρόγραμμα ή οι κανόνες άλλαξαν. Δημιούργησε νέα έκτακτη πρόταση πριν αποθηκεύσεις."], "rules": []}
    data, ignored_preferences = teacher_absence_preferences(data, absent, absent_teacher_periods, retained_soft_rule_ids)
    snapshot = snapshot_occurrences(data, day, absent, closed, absent_section_ids, absent_teacher_periods, allow_day_extension)
    day_data = present_day_data(data, absent_section_ids)
    day_sections = {s.id: s for s in day_data.sections}
    actual = schedule.entries()
    if any(e.slot.day.value != day for e in actual): errors.append("Η έκτακτη πρόταση περιέχει μαθήματα από άλλη ημέρα.")
    from src.services.emergency_staffing import (
        align_parallel_occurrences, align_staffed_occurrences, excused_hourly_participants,
    )
    aligned = align_staffed_occurrences(snapshot, actual)
    if aligned is None:
        errors.append("Η πρόταση πρόσθεσε ή αφαίρεσε μάθημα, εκπαιδευτικό, ομάδα μαθητών ή αίθουσα πέρα από τις δηλωμένες απουσίες ή παραβίασε δηλωμένη ώρα απουσίας.")
        return {"errors": errors, "rules": []}
    n = data.schedule_frame.periods_per_day
    if any(not 1 <= e.slot.period <= n for e in actual): errors.append("Υπάρχει ώρα εκτός σχολικού ωραρίου.")
    if data.school_type == "gel":
        aligned = align_parallel_occurrences(snapshot, aligned)
        if aligned is None:
            errors.append("Χωρίστηκαν μαθήματα που ήταν δηλωμένα ως ταυτόχρονα.")
            return {"errors": errors, "rules": []}
    for indices in snapshot.bundles:
        if len({aligned[i].slot.period for i in indices}) > 1: errors.append("Χωρίστηκαν μαθήματα που ήταν δηλωμένα ως ταυτόχρονα.")
    overlay = weekly_overlay(data, day, aligned)
    entries = overlay.entries(); bundles = fixed_bundles(data, entries)
    fixed_bundles_list = fixed_bundles(data, snapshot.fixed)
    fixed_coverage = build_pupil_coverage(data, snapshot.fixed, fixed_bundles_list, allow_ambiguous=True)
    day_coverage = build_pupil_coverage(day_data, aligned, snapshot.bundles, absent_section_ids=absent_section_ids)
    minimum_overrides, minimum_adjustments = emergency_minimum_overrides(data, snapshot, day_coverage)
    pupil_rows, pupil_errors = emergency_pupil_rows(data, overlay, day, absent_section_ids)
    original_pupil_rows, original_pupil_errors = pupil_schedule_rows(data, data.base_schedule, allow_possible=True)
    errors.extend(pupil_errors)
    errors.extend(original_pupil_errors)
    selected_pupil_rows = [row for row in pupil_rows if row['day'] == day and not row['uncertain']]
    pupil_gap_messages = pupil_gap_errors(selected_pupil_rows, days=[day])
    pupil_gap_periods = sum(
        len(set(range(1, max(row['periods']) + 1)) - set(row['periods']))
        for row in selected_pupil_rows if row['periods']
    )
    pupil_end_total = sum(max(row['periods'], default=0) for row in selected_pupil_rows)
    original_periods = [snapshot.surviving[indices[0]].slot.period for indices in snapshot.bundles]
    try:
        horizon_resolution = original_bundle_horizons(
            original_pupil_rows, day_coverage, day, original_periods)
    except ValueError as exc:
        errors.append(str(exc))
    else:
        section_names = {section.id: section.name for section in data.sections}
        for bundle_index, indices in enumerate(snapshot.bundles):
            safe_end = n if allow_day_extension else horizon_resolution.bundle_horizons[bundle_index]
            candidate_periods = {aligned[index].slot.period for index in indices}
            if any(period > safe_end for period in candidate_periods):
                names = " / ".join(sorted({
                    section_names.get(snapshot.surviving[index].section_id, snapshot.surviving[index].section_id)
                    for index in indices
                }))
                errors.append(
                    f"Η μαθητική ομάδα {names} μετακινήθηκε μετά το αποδεδειγμένα ασφαλές "
                    f"αρχικό όριο της {safe_end}ης ώρας.")
    reqs = {r.id: r for r in data.teaching_requirements}; rooms = {r.id: r for r in data.rooms}
    teacher_cells, room_cells, raw_cells = Counter(), Counter(), Counter()
    teacher_work = defaultdict(set)
    for e in entries:
        d = e.slot.day.value; p = e.slot.period; req = reqs[e.assignment_id]
        from src.services.emergency_absence import unavailable_at
        if d == day and unavailable_at(e, p, snapshot.absent_teacher_periods or {}):
            errors.append("Μάθημα μέσα σε δηλωμένη ώρα απουσίας εκπαιδευτικού.")
        for tid in participants(e): teacher_cells[tid, d, p] += 1; teacher_work[tid, d].add(p)
        raw_cells[e.section_id, d, p] += 1
        if e.room_id: room_cells[e.room_id, d, p] += 1
        forced = required_room_id(data, req)
        if forced and e.room_id != forced: errors.append("Παραβίαση υποχρεωτικής αίθουσας.")
        if not e.room_id and data.solver_rules.enforce_lab_compatibility and any(s.id == req.subject_id and s.is_lab for s in data.subjects): errors.append("Εργαστηριακό μάθημα χωρίς συμβατή αίθουσα.")
        room = rooms.get(e.room_id)
        if e.room_id and (room is None or room_candidate_cost(data, req, room) is None): errors.append("Ασύμβατη αίθουσα μαθήματος.")
        if room and room.capacity is not None:
            section = day_sections[e.section_id] if d == day else next(s for s in data.sections if s.id == e.section_id)
            if section.count > room.capacity: errors.append("Ανεπαρκής χωρητικότητα αίθουσας: " + room.name)
        if room and room.availability_enabled and any(s.day.value == d and s.period == p for s in room.unavailable_slots): errors.append("Μη διαθέσιμη αίθουσα: " + room.name)
    if any(v > 1 for v in teacher_cells.values()): errors.append("Σύγκρουση εκπαιδευτικού.")
    if any(v > 1 for v in room_cells.values()): errors.append("Σύγκρουση αίθουσας.")
    if any(v > 1 for v in raw_cells.values()): errors.append("Σύγκρουση ομάδας μαθητών.")
    base_cells = Counter()
    pupil_cells = Counter()
    for daily_entries, daily_bundles, daily_coverage in [(snapshot.fixed, fixed_bundles_list, fixed_coverage), (aligned, snapshot.bundles, day_coverage)]:
        for indices, section_ids in zip(daily_bundles, daily_coverage.bundle_sections, strict=True):
            e = daily_entries[indices[0]]
            for sid in section_ids:
                if sid not in daily_coverage.exact_bases: base_cells[sid, e.slot.day.value, e.slot.period] += 1
        for indices, cohorts in zip(daily_bundles, daily_coverage.bundle_cohorts, strict=True):
            e = daily_entries[indices[0]]
            for cid in cohorts: pupil_cells[cid, e.slot.day.value, e.slot.period] += 1
    if any(v > 1 for v in base_cells.values()): errors.append("Σύγκρουση βασικού τμήματος.")
    if any(v > 1 for v in pupil_cells.values()): errors.append("Σύγκρουση μαθητών μεταξύ ομάδων.")
    from src.services.external_school_calendar import external_calendar
    for key, cell in external_calendar(data).items():
        teacher_work[key].update(cell["teaching"])
    if data.solver_rules.enforce_max_continuous:
        span = data.solver_rules.max_continuous_hours+1
        if any(all(p+off in work for off in range(span)) for (tid, d), work in teacher_work.items() if d == day for p in work): errors.append("Παραβίαση μέγιστων συνεχόμενων ωρών εκπαιδευτικού.")
    if data.solver_rules.enforce_teacher_daily_presence:
        without_pupils = teachers_with_cancelled_day(snapshot) | excused_hourly_participants(snapshot, aligned)
        for t in data.teachers:
            available = available_teacher_days(presence_data or data, t.id)
            if assigned_teacher_hours(data, t.id) >= len(available):
                for d in available:
                    if d != day: continue
                    if d == day and t.id in set(absent) | without_pupils: continue
                    if not teacher_work[t.id, d]: errors.append(f"Υποχρεωτική ημερήσια παρουσία: {t.name}, {DAY_NAMES.get(d, d)}.")
    req_slots = defaultdict(list)
    for e in entries: req_slots[e.assignment_id, e.slot.day.value].append(e.slot.period)
    from src.services.subject_distribution import distribution_errors, audit_subject_distribution
    from src.services.emergency_subject_distribution import project_emergency_distribution
    distribution_overrides, distribution_adjustments = project_emergency_distribution(data, snapshot)
    errors.extend(distribution_errors(data, overlay, emergency_overrides=distribution_overrides))
    distribution_audit = audit_subject_distribution(data, overlay, emergency_overrides=distribution_overrides)
    for groups in rotation_groups(data).values():
        primary = groups[0].rotation.primary_subject_id
        selected_entries = [e for e in entries if e.section_id in {g.id for g in groups} and e.subject_id == primary]
        if any(v > 1 for v in Counter((e.slot.day.value, e.slot.period) for e in selected_entries).values()): errors.append("Ταυτόχρονη κύρια δραστηριότητα στις ομάδες εναλλαγής.")
        if groups[0].rotation.separate_primary_hours:
            by_group = defaultdict(set)
            for e in selected_entries: by_group[e.section_id, e.slot.day.value].add(e.slot.period)
            if any(p+1 in values for values in by_group.values() for p in values): errors.append("Συνεχόμενες κύριες ώρες εναλλαγής.")
    from src.services.editable_schedule_rules import active_constraints
    for rule in active_constraints(data):
        if rule.is_hard and getattr(rule, "min_daily_periods", None):
            for row in pupil_rows:
                minimum = minimum_overrides.get((rule.id, row['cohort_id'], row['day']), rule.min_daily_periods)
                errors.extend(minimum_pupil_errors([row], minimum))
    projected_rules_data, adjacency_adjustments = project_emergency_adjacency_rules(data, snapshot)
    projected_rules_data, fixed_daily_adjustments = project_fixed_daily_rules(projected_rules_data, snapshot)
    fixed_exemptions, fixed_availability = fixed_availability_evidence(data, snapshot)
    from src.services.emergency_cancelled_rules import cancelled_rule_policy
    consecutive_overrides, empty_days, cancelled_adjustments = cancelled_rule_policy(data, snapshot)
    adjacency_adjustments.extend(cancelled_adjustments)
    rules = audit_registered_rules(projected_rules_data, overlay, daily_minimum_overrides=minimum_overrides,
                                  pupil_rows_override=(pupil_rows, pupil_errors), absent_day=day,
                                  absent_section_ids=absent_section_ids, distribution_overrides=distribution_overrides,
                                  fixed_availability_exemptions=fixed_exemptions, consecutive_minimum_overrides=consecutive_overrides,
                                  early_finish_empty_days=empty_days)
    for rule in rules:
        if rule["is_hard"] and rule["violation_units"]:
            context = ", ".join(DAY_NAMES.get(d, d) for d in rule["days"])
            errors.append(rule["label"] + (" — " + context if context else "") + ": δεν καλύπτεται ο υποχρεωτικός κανόνας.")
    inherited = [row for row in distribution_adjustments + adjacency_adjustments
                 if row['reason'] in ['preexisting_distribution', 'preexisting_adjacency']]
    inherited.extend(fixed_availability)
    inherited.extend(fixed_daily_adjustments)
    changes = change_ledger(snapshot, aligned)
    moved_earlier = sum(
        row.get('new_period') is not None and row['new_period'] < row['original_period']
        for row in changes
    )
    moved_later = sum(
        row.get('new_period') is not None and row['new_period'] > row['original_period']
        for row in changes
    )
    from src.services.external_school_calendar import external_input_errors, external_schedule_errors, external_target_errors
    errors.extend(external_input_errors(data))
    errors.extend(external_schedule_errors(data, schedule, day=day))
    errors.extend(external_target_errors(data, schedule, day=day, absent_teacher_ids=absent))
    from src.services.emergency_teacher_quality import teacher_gap_metrics
    return {**teacher_gap_metrics(aligned, day, data=data), "errors": list(dict.fromkeys(errors)), "rules": rules, "changes": changes,
        "pupil_coverage": day_coverage.details, "day_only": True, "base_schedule_unchanged": True,
        "supervision_gaps": supervision_report(day_data, pupil_rows, day, absent_section_ids),
        "other_days_fixed": True, "full_week_rules_checked": True,
        "daily_minimum_adjustments": minimum_adjustments,
        "adjacency_adjustments": adjacency_adjustments,
        "fixed_availability_adjustments": fixed_availability,
        "fixed_daily_rule_adjustments": fixed_daily_adjustments,
        "ignored_preferences": ignored_preferences,
        "subject_distribution_adjustments": distribution_adjustments,
        "subject_distribution": distribution_audit,
        "inherited_deviations": inherited,
        "emergency_projection_policy": "baseline_nonworsening_v1",
        "absent_section_ids": sorted(absent_section_ids),
        "teachers_without_present_pupils": sorted(teachers_without_pupils(snapshot)),
        "teachers_with_cancelled_day": sorted(teachers_with_cancelled_day(snapshot)),
        "pupil_gap_messages": pupil_gap_messages, "pupil_gap_periods": pupil_gap_periods,
        "conservative_pupil_paths": any(r.get("potential") for r in selected_pupil_rows),
        "pupil_end_total": pupil_end_total, "moved_earlier": moved_earlier,
        "moved_later": moved_later, "moved_surviving_lessons": moved_earlier + moved_later}
