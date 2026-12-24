"""Independent registered-rule checks over actual emergency weekly entries."""
from collections import defaultdict
from src.services.display_names import name as display_name
from src.services.editable_schedule_rules import active_constraints, adjacency_matches, leadership_ids, target_days
from src.services.emergency_occurrences import participants
from src.solvers.common import blocked_slots_for_constraint, is_slot_availability_constraint
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement

RULE_TITLES = {
    "teacher_break_after_consecutive": "Κενό μετά από συνεχόμενη διδασκαλία",
    "teacher_daily_hours_target": "Στόχος διδακτικών ωρών σε μία ημέρα",
    "subject_set_daily_limit": "Κοινό ημερήσιο όριο επιλεγμένων μαθημάτων",
    "teacher_time_region_days": "Μέγιστες ημέρες διδασκαλίας σε χρονική περιοχή",
    "unavailable": "Μη διαθέσιμες ώρες", "mandatory_off": "Υποχρεωτική απουσία", "specific_period_off": "Απαγόρευση συγκεκριμένων ωρών",
    "subject_unavailable": "Μη διαθέσιμες ώρες μαθήματος", "section_unavailable": "Μη διαθέσιμες ώρες τμήματος", "room_unavailable": "Μη διαθέσιμη αίθουσα",
    "teacher_day_off": "Ημέρα χωρίς διδασκαλία", "teacher_max_period": "Ώρα αποχώρησης", "teacher_start_period": "Πρώτη ώρα διδασκαλίας",
    "teacher_no_gaps": "Αποφυγή μεμονωμένων κενών", "teacher_avoid_first_period": "Αποφυγή πρώτης ώρας", "avoid_first_period": "Αποφυγή πρώτης ώρας",
    "avoid_last_period": "Αποφυγή τελευταίας ώρας", "max_daily_hours": "Μέγιστες ώρες ανά ημέρα", "min_daily_hours": "Ελάχιστες ώρες όταν εργάζεται",
    "min_days_between_subject": "Απόσταση ημερών ίδιου μαθήματος", "teacher_consecutive_subject": "Συνεχόμενες ώρες ίδιου μαθήματος",
    "teacher_section_day": "Διδασκαλία τμήματος σε συγκεκριμένη ημέρα", "teacher_desired_gaps": "Ακριβή κενά ανά ημέρα", "teacher_max_gaps": "Μέγιστα κενά ανά ημέρα",
    "max_gaps_per_week": "Μέγιστα κενά ανά εβδομάδα",
    "subject_spread": "Κατανομή ωρών μαθήματος", "section_early_finish": "Πρόωρη λήξη τμήματος", "staff_no_overlap": "Μη ταυτόχρονη διδασκαλία διεύθυνσης",
    "section_subject_sequence": "Σειρά συνεχόμενων μαθημάτων τμήματος",
    "school_early_finish": "Κοινή πρόωρη λήξη και ελάχιστο ημερήσιο ωράριο", "lesson_adjacency": "Διαδοχικές εμφανίσεις μαθημάτων",
}
DAY_NAMES = dict(zip(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"], ["Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή"]))


def rule_label(data, rule):
    targets = [display_name(data, collection, getattr(rule, field, None))
               for field, collection in (("teacher_id", "teachers"), ("subject_id", "subjects"),
                                         ("section_id", "sections"), ("room_id", "rooms"))]
    value = " · ".join([RULE_TITLES.get(rule.constraint_type.value, rule.constraint_type.value)] + [name for name in targets if name])
    from src.services.report_rule_evidence import rule_detail
    value += ' · ID ' + rule.id + ' · ' + rule_detail(rule)
    if getattr(rule, "min_daily_periods", None):
        value += f" · τουλάχιστον {rule.min_daily_periods} ώρες κάθε ημέρα"
        from src.services.pupil_coverage import unfilled_complementary_base_ids
        if unfilled_complementary_base_ids(data):
            value += " · στόχος κατανομής για ομάδες με ελλείψεις συμπληρωματικής στελέχωσης"
    if rule.day: value += " · " + DAY_NAMES.get(rule.day.value, rule.day.value)
    return value


def audit_registered_rules(data, schedule, full_pupil_periods=None, daily_minimum_overrides=None,
                           pupil_rows_override=None, absent_day=None, absent_section_ids=(), distribution_overrides=None,
                           fixed_availability_exemptions=None, consecutive_minimum_overrides=None, early_finish_empty_days=None):
    days = [d.value for d in data.schedule_frame.days]; n = data.schedule_frame.periods_per_day
    reqs = {r.id: r for r in data.teaching_requirements}; sections = build_sections_by_id(data.sections)
    teacher, requirement, pupil, usage = defaultdict(set), defaultdict(set), defaultdict(set), defaultdict(set)
    for e in schedule.entries():
        d = e.slot.day.value; p = e.slot.period; req = reqs[e.assignment_id]
        for tid in participants(e): teacher[tid, d].add(p); usage["teacher", tid, d].add(p)
        requirement[e.assignment_id, d].add(p); pupil[e.section_id, d].add(p)
        for sid in occupied_section_ids_for_requirement(req, sections):
            if d == absent_day and sid in absent_section_ids: continue
            pupil[sid, d].add(p); usage["section", sid, d].add(p)
        usage["section", e.section_id, d].add(p); usage["subject", e.subject_id, d].add(p); usage["room", e.room_id, d].add(p)
    school = {d: set().union(*(teacher[t.id, d] for t in data.teachers)) for d in days}
    from src.services.external_school_calendar import external_calendar, idle_periods, actual_transit_periods
    calendar = external_calendar(data)
    local_teacher = {key:set(value) for key,value in teacher.items()}
    for key, cell in calendar.items():
        teacher[key].update(cell["teaching"])
    def gap_count(tid, day):
        return len(idle_periods(teacher[tid, day], actual_transit_periods(data,calendar.get((tid,day),{}),teacher[tid,day])))
    req_slots = {rid: {(d, p) for d in days for p in requirement[rid, d]} for rid in reqs}
    from src.services.pupil_coverage import pupil_schedule_rows
    pupil_rows, pupil_errors = pupil_rows_override if pupil_rows_override is not None else pupil_schedule_rows(data, schedule)
    result = []
    for rule in active_constraints(data):
        kind = rule.constraint_type.value; tid = getattr(rule, "teacher_id", None); units = 0; bad_days = []
        minimum_preference_units = 0
        def add(amount, day):
            nonlocal units
            units += amount
            if amount: bad_days.append(day)
        if kind in {"subject_set_daily_limit", "teacher_time_region_days"}:
            from src.services.relation_policies import audit_relation
            audited = audit_relation(data, schedule, rule)
            units, bad_days = audited["units"], audited["days"]
        elif is_slot_availability_constraint(rule):
            scope = rule.scope.value; target = getattr(rule, scope+"_id")
            exemptions = (fixed_availability_exemptions or {}).get(rule.id, set())
            for di, pi in blocked_slots_for_constraint(data, rule) - exemptions:
                add(int(pi+1 in usage[scope, target, days[di]]), days[di])
        elif kind in ["teacher_no_gaps", "teacher_desired_gaps", "teacher_max_gaps", "teacher_avoid_first_period", "avoid_first_period", "avoid_last_period", "max_daily_hours", "min_daily_hours"]:
            for day in target_days(data, rule):
                work = teacher[tid, day]
                gaps = gap_count(tid, day)
                if kind == "teacher_no_gaps": amount = sum(p not in work and p-1 in work and p+1 in work and p not in actual_transit_periods(data,calendar.get((tid,day),{}),work) for p in range(2,n))
                elif kind == "teacher_desired_gaps": amount = abs(gaps-(rule.desired_gaps or 0))
                elif kind == "teacher_max_gaps": amount = max(0, gaps-(rule.desired_gaps or 0))
                elif kind in ["teacher_avoid_first_period", "avoid_first_period"]: amount = int(1 in work)
                elif kind == "avoid_last_period": amount = int(n in work)
                elif kind == "max_daily_hours": amount = max(0, len(work)-(rule.max_hours or rule.period or n))
                else: amount = max(0, (rule.min_hours or rule.period or 0)-len(work)) if work else 0
                add(amount, day)
        elif kind == "teacher_daily_hours_target":
            from src.services.teacher_daily_hours_target import target_hours_deviation
            units, bad_days = target_hours_deviation(data, rule, teacher)
        elif kind == "teacher_break_after_consecutive":
            from src.services.teacher_break_rule import break_violation_periods
            for day in target_days(data, rule):
                add(len(break_violation_periods(teacher[tid, day], rule.min_consecutive_periods, n)), day)
        elif kind == "teacher_day_off":
            if rule.day: add(len(local_teacher.get((tid, rule.day.value), set())), rule.day.value)
            else: units = int(all(local_teacher.get((tid, d), set()) for d in days))
        elif kind == "max_gaps_per_week":
            weekly = sum(gap_count(tid, d) for d in days)
            units = max(0, weekly - rule.max_weekly_gaps)
            if units:
                bad_days = [d for d in days if teacher[tid, d] and
                            max(teacher[tid, d]) - min(teacher[tid, d]) + 1 > len(teacher[tid, d])]
        elif kind == "teacher_max_period":
            selected = target_days(data, rule); limit = rule.max_period or rule.period
            worked = [d for d in selected if teacher[tid, d]]
            good = sum(max(teacher[tid, d]) <= limit for d in worked)
            units = max(0, (rule.min_days if rule.min_days is not None else len(worked))-good)
            bad_days = [d for d in worked if max(teacher[tid, d]) > limit]
        elif kind == "teacher_start_period":
            for d in target_days(data, rule): add(int(bool(teacher[tid, d]) and min(teacher[tid, d]) != (rule.period or 1)), d)
        elif kind == "staff_no_overlap":
            ids = leadership_ids(data, rule)
            for d in target_days(data, rule): add(sum(max(0, sum(p in teacher[t, d] for t in ids)-1) for p in range(1, n+1)), d)
        elif kind == "school_early_finish":
            early = sum(d in (early_finish_empty_days or set()) or (bool(school[d]) and max(school[d]) <= (rule.max_period or rule.period or 6)) for d in target_days(data, rule))
            units = max(0, (rule.min_days or 1)-early)
            if rule.min_daily_periods:
                from src.services.pupil_coverage import unfilled_complementary_base_ids
                preference_bases = unfilled_complementary_base_ids(data)
                for row in pupil_rows:
                    minimum = (daily_minimum_overrides or {}).get((rule.id, row['cohort_id'], row['day']), rule.min_daily_periods)
                    if row['section_id'] in preference_bases and not row['uncertain']:
                        minimum_preference_units += max(0, minimum-len(row['periods']))
                        continue
                    add(max(1, minimum-len(row['periods'])) if row['uncertain']
                        else max(0, minimum-len(row['periods'])), row['day'])
                if pupil_errors and not any(row['uncertain'] for row in pupil_rows):
                    add(len(pupil_errors), days[0])
        elif kind == "section_subject_sequence":
            from src.services.section_subject_sequence import sequence_matches
            units = int(not sequence_matches(rule, req_slots))
        elif kind == "lesson_adjacency": units = len(rule.adjacency_links)-adjacency_matches(rule, req_slots)
        elif kind == "section_early_finish":
            for d in target_days(data, rule): add(sum(p > (rule.period or n) for p in pupil[rule.section_id, d]), d)
        elif kind == "teacher_section_day":
            for req in reqs.values():
                if req.teacher_id == tid and req.section_id == rule.section_id:
                    for d in days:
                        if d != rule.day.value: add(len(requirement[req.id, d]), d)
        elif kind in ["teacher_consecutive_subject", "min_days_between_subject", "subject_spread"]:
            for req in reqs.values():
                if rule.scope.value == "teacher" and req.teacher_id != tid: continue
                if getattr(rule, "subject_id", None) and req.subject_id != rule.subject_id: continue
                if getattr(rule, "section_id", None) and req.section_id != rule.section_id: continue
                if req.hours_per_week < 2 and not getattr(rule, "min_consecutive_periods", None): continue
                if kind == "subject_spread":
                    # Evaluated once below over aggregated paths, not once per teacher assignment.
                    continue
                elif kind == "min_days_between_subject":
                    gap = rule.min_days_apart or 2
                    for i, d in enumerate(days):
                        for other in days[i+1:i+gap]: add(int(bool(requirement[req.id, d]) and bool(requirement[req.id, other])), d)
                else:
                    block = (consecutive_minimum_overrides or {}).get((rule.id, req.id), rule.min_consecutive_periods); found = False
                    for d in target_days(data, rule):
                        work = requirement[req.id, d]
                        if block: found |= any(all(p+off in work for off in range(block)) for p in work)
                        add(sum(first in work and last in work and middle not in work for first in range(1, n-1) for middle in range(first+1, n) for last in range(middle+1, n+1)), d)
                    if block: units += int(not found)
        else: raise ValueError("Δεν υποστηρίζεται στο έκτακτο: " + rule_label(data, rule))
        if kind == "subject_spread":
            from src.services.subject_distribution import audit_subject_distribution
            distribution = audit_subject_distribution(data, schedule, explicit_rule=rule, emergency_overrides=distribution_overrides)
            units = sum(row["violation_units"] for row in distribution)
            bad_days = [day for row in distribution for day in row["days"]]
        from src.services.rule_affected_entities import affected_entities
        result.append(dict(rule_id=rule.id, label=rule_label(data, rule), is_hard=rule.is_hard, weight=rule.weight,
            constraint_snapshot=rule.model_dump(mode='json'), **affected_entities(data,rule),
            violation_units=units, days=sorted(set(bad_days)), weighted_penalty=rule.weight*units,
            minimum_preference_units=minimum_preference_units, minimum_preference_penalty=rule.weight*minimum_preference_units))
    return result
