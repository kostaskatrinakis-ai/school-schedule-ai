"""Evaluate how well each constraint was satisfied after schedule generation."""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from src.data_models import SchoolScheduleInput, WeeklySchedule, Day
from src.domain.enums import ConstraintType


class ConstraintComplianceResult:
    def __init__(self, constraint_id: str, description: str, teacher_id: str,
                 satisfied: int, total: int, is_hard: bool):
        self.constraint_id = constraint_id
        self.description = description
        self.teacher_id = teacher_id
        self.satisfied = satisfied
        self.total = total
        self.is_hard = is_hard

    @property
    def percentage(self) -> float:
        return (self.satisfied / self.total * 100) if self.total > 0 else 100.0

    @property
    def label(self) -> str:
        icon = "🔴" if self.is_hard and self.percentage < 100 else ("🟢" if self.percentage >= 80 else "🟡")
        return f"{icon} {self.percentage:.0f}%"


def evaluate_constraint_compliance(
    data: SchoolScheduleInput,
    schedule: WeeklySchedule,
) -> list[ConstraintComplianceResult]:
    """Evaluate each constraint against the generated schedule."""
    results = []

    # Build teacher schedule map: (teacher_id, day_value, period) -> True
    teacher_schedule: dict[tuple[str, str, int], bool] = {}
    slot_usage: dict[tuple[str, str, str, int], bool] = {}
    teacher_days: dict[str, set[str]] = defaultdict(set)
    teacher_day_periods: dict[tuple[str, str], list[int]] = defaultdict(list)
    requirement_day_periods: dict[tuple[str, str], list[int]] = defaultdict(list)
    section_day_periods: dict[tuple[str, str], list[int]] = defaultdict(list)

    req_by_id = {r.id: r for r in data.teaching_requirements}

    for sa in schedule.scheduled_assignments:
        req = req_by_id.get(sa.requirement_id)
        if not req:
            continue
        for entry in sa.entries:
            day_val = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
            period = int(entry.slot.period)
            teacher_schedule[(req.teacher_id, day_val, period)] = True
            slot_usage[("teacher", req.teacher_id, day_val, period)] = True
            slot_usage[("subject", req.subject_id, day_val, period)] = True
            slot_usage[("section", req.section_id, day_val, period)] = True
            if entry.room_id:
                slot_usage[("room", entry.room_id, day_val, period)] = True
            teacher_days[req.teacher_id].add(day_val)
            teacher_day_periods[(req.teacher_id, day_val)].append(period)
            requirement_day_periods[(req.id, day_val)].append(period)
            section_day_periods[(str(req.section_id), day_val)].append(period)
            if req.co_teacher_id:
                teacher_schedule[(req.co_teacher_id, day_val, period)] = True
                slot_usage[("teacher", req.co_teacher_id, day_val, period)] = True
                teacher_days[req.co_teacher_id].add(day_val)
                teacher_day_periods[(req.co_teacher_id, day_val)].append(period)

    from src.services.external_school_calendar import external_calendar, idle_periods, actual_transit_periods
    calendar = external_calendar(data)
    local_teacher_schedule = dict(teacher_schedule)
    local_teacher_days = {tid: set(days) for tid,days in teacher_days.items()}
    local_teacher_day_periods = {key:list(periods) for key,periods in teacher_day_periods.items()}
    for (tid, day), cell in calendar.items():
        if cell["teaching"]:
            teacher_days[tid].add(day)
        teacher_day_periods[tid, day] = sorted(set(teacher_day_periods[tid, day]) | cell["teaching"])
        for period in cell["teaching"]:
            teacher_schedule[tid,day,period] = True
    def gap_count(tid, day):
        return len(idle_periods(teacher_day_periods.get((tid,day),[]), actual_transit_periods(data,calendar.get((tid,day),{}),teacher_day_periods.get((tid,day),[]))))

    day_values = [d.value for d in data.schedule_frame.days]
    num_periods = int(data.schedule_frame.periods_per_day)
    availability_types_by_scope = {
        "teacher": {
            ConstraintType.UNAVAILABLE,
            ConstraintType.MANDATORY_OFF,
            ConstraintType.SPECIFIC_PERIOD_OFF,
        },
        "subject": {ConstraintType.SUBJECT_UNAVAILABLE},
        "section": {ConstraintType.SECTION_UNAVAILABLE},
        "room": {ConstraintType.ROOM_UNAVAILABLE},
    }
    target_field_by_scope = {
        "teacher": "teacher_id",
        "subject": "subject_id",
        "section": "section_id",
        "room": "room_id",
    }
    scope_label_by_scope = {
        "teacher": "εκπαιδευτικός",
        "subject": "μάθημα",
        "section": "τμήμα",
        "room": "αίθουσα",
    }

    from src.services.editable_schedule_rules import active_constraints, leadership_ids, target_days as rule_days, adjacency_matches, required_room_id
    from src.services.pupil_coverage import pupil_schedule_rows, pupil_minimum_counts
    pupil_rows, pupil_errors = pupil_schedule_rows(data, schedule)
    for room in data.rooms:
        if room.availability_enabled and room.unavailable_slots:
            total=len(room.unavailable_slots)
            good=sum(not slot_usage.get(('room',room.id,s.day.value,s.period),False) for s in room.unavailable_slots)
            results.append(ConstraintComplianceResult('room_calendar:'+room.id,'Διαθεσιμότητα αίθουσας '+room.name,'',good,total,True))
    for subject in data.subjects:
        if not subject.required_room_id:continue
        entries=[e for e in schedule.entries() if e.subject_id==subject.id]
        good=sum(e.room_id==subject.required_room_id for e in entries)
        results.append(ConstraintComplianceResult('subject_room:'+subject.id,'Υποχρεωτική αίθουσα '+subject.name,'',good,len(entries),True))
    for constraint in active_constraints(data):
        scope = getattr(getattr(constraint, "scope", None), "value", "")
        ct = constraint.constraint_type
        is_hard = constraint.is_hard

        if ct in availability_types_by_scope.get(scope, set()):
            target_id = str(getattr(constraint, target_field_by_scope.get(scope, ""), "") or "")
            day = getattr(constraint, "day", None)
            period = getattr(constraint, "period", None)
            periods = getattr(constraint, "periods", None) or ([period] if period else [])
            target_days = [day.value if hasattr(day, "value") else str(day)] if day else day_values
            total = 0
            satisfied = 0
            for dv in target_days:
                for p in (periods or range(1, num_periods + 1)):
                    total += 1
                    if not slot_usage.get((scope, target_id, dv, int(p)), False):
                        satisfied += 1
            desc = f"{scope_label_by_scope.get(scope, scope)} {target_id} μη διαθέσιμο"
            if day:
                desc += f" ({day.value if hasattr(day, 'value') else day})"
            results.append(ConstraintComplianceResult(constraint.id, desc, target_id, satisfied, total, is_hard))
            continue

        # --- SUBJECT_SPREAD / MIN_DAYS_BETWEEN_SUBJECT (subject scope) ---
        if scope == "subject" and ct in (ConstraintType.SUBJECT_SPREAD, ConstraintType.MIN_DAYS_BETWEEN_SUBJECT):
            subject_id = str(getattr(constraint, "subject_id", "") or "")
            matching_reqs = [r for r in data.teaching_requirements if r.subject_id == subject_id]
            total = 0
            satisfied = 0
            if ct == ConstraintType.SUBJECT_SPREAD:
                from src.services.subject_distribution import audit_subject_distribution
                rows = audit_subject_distribution(data, schedule, explicit_rule=constraint)
                # Violation units match CP-SAT and the report audit: excess
                # periods plus missing days, rather than merely failed cells.
                total = sum(row["weekly_hours"] + (row["minimum_days"] if row["minimum_days_enforced"] else 0) for row in rows)
                failed = sum(row["violation_units"] for row in rows)
                total = max(total, failed)
                satisfied = total-failed
                if total == 0:
                    total = satisfied = 1
                desc = f"Μάθημα {subject_id}: κατανομή σε όλα τα τμήματα και τις δηλωμένες ομάδες"
            else:
                gap_days = int(getattr(constraint, "min_days_apart", None) or 2)
                for req in matching_reqs:
                    used_indexes = sorted(
                        idx for idx, dv in enumerate(day_values)
                        if requirement_day_periods.get((req.id, dv), [])
                    )
                    for first, second in zip(used_indexes, used_indexes[1:]):
                        total += 1
                        if second - first >= gap_days:
                            satisfied += 1
                desc = f"Μάθημα {subject_id}: απόσταση ημερών ≥ {gap_days}"
            results.append(ConstraintComplianceResult(constraint.id, desc, "", satisfied, total, is_hard))
            continue

        if scope == "section" and ct == ConstraintType.SECTION_SUBJECT_SEQUENCE:
            from src.services.section_subject_sequence import schedule_requirement_slots, sequence_matches
            good = int(bool(sequence_matches(constraint, schedule_requirement_slots(schedule))))
            results.append(ConstraintComplianceResult(constraint.id, "Σειρά συνεχόμενων μαθημάτων τμήματος", "", good, 1, is_hard))
            continue

        # --- SECTION_EARLY_FINISH (section scope) ---
        if scope == "section" and ct == ConstraintType.SECTION_EARLY_FINISH:
            section_id = str(getattr(constraint, "section_id", "") or "")
            limit = getattr(constraint, "period", None)
            if limit:
                total = 0
                satisfied = 0
                for dv in rule_days(data, constraint):
                    periods_list = section_day_periods.get((section_id, dv), [])
                    if periods_list:
                        total += 1
                        if max(periods_list) <= int(limit):
                            satisfied += 1
                desc = f"Τμήμα {section_id}: σχολάει μέχρι {limit}η ώρα"
                results.append(ConstraintComplianceResult(constraint.id, desc, "", satisfied, total, is_hard))
            continue

        if scope == "global":
            if ct in {ConstraintType.SUBJECT_SET_DAILY_LIMIT, ConstraintType.TEACHER_TIME_REGION_DAYS}:
                from src.services.relation_policies import audit_relation
                audited = audit_relation(data, schedule, constraint)
                total = max(1, sum(max(r['actual'],r['limit']) for r in audited['observations']))
                results.append(ConstraintComplianceResult(constraint.id,str(audited['observations']),"",total-audited['units'],total,is_hard))
            elif ct == ConstraintType.STAFF_NO_OVERLAP:
                ids = leadership_ids(data,constraint)
                total = len(rule_days(data,constraint))*num_periods
                violations = sum(sum(teacher_schedule.get((tid,d,p),False) for tid in ids)>1
                                 for d in rule_days(data,constraint) for p in range(1,num_periods+1))
                results.append(ConstraintComplianceResult(constraint.id,"Μη ταυτόχρονη διδασκαλία", "",total-violations,total,is_hard))
            elif ct == ConstraintType.SCHOOL_EARLY_FINISH:
                school = defaultdict(set)
                for e in schedule.entries():school[e.slot.day.value].add(e.slot.period)
                good = sum(bool(school[d]) and max(school[d])<=(constraint.max_period or constraint.period or 6) for d in rule_days(data,constraint))
                needed=constraint.min_days or 1
                results.append(ConstraintComplianceResult(constraint.id,"Κοινή ημέρα πρόωρης λήξης σχολείου", "",min(good,needed),needed,is_hard))
                if constraint.min_daily_periods:
                    from src.services.pupil_coverage import unfilled_complementary_base_ids
                    preference_bases = unfilled_complementary_base_ids(data)
                    hard_bases = {s.id for s in data.sections if not s.is_teaching_group} - preference_bases
                    if hard_bases:
                        good,total=pupil_minimum_counts(data,pupil_rows,constraint.min_daily_periods,base_ids=hard_bases)
                        results.append(ConstraintComplianceResult(constraint.id+':daily_minimum','Ελάχιστες ημερήσιες περίοδοι κάθε ομάδας μαθητών','',good,total,is_hard))
                    if preference_bases:
                        good,total=pupil_minimum_counts(data,pupil_rows,constraint.min_daily_periods,base_ids=preference_bases)
                        results.append(ConstraintComplianceResult(constraint.id+':daily_minimum_preference','Στόχος ημερήσιας κατανομής για ομάδες με ελλείψεις στελέχωσης','',good,total,False))
                    if pupil_errors:
                        results.append(ConstraintComplianceResult(constraint.id+':pupil_composition', '\n'.join(pupil_errors),'',0,len(pupil_errors),is_hard))
            elif ct == ConstraintType.LESSON_ADJACENCY:
                slots=defaultdict(set)
                for e in schedule.entries():slots[e.assignment_id].add((e.slot.day.value,e.slot.period))
                good=adjacency_matches(constraint,slots)
                results.append(ConstraintComplianceResult(constraint.id,"Διακριτές διαδοχικές εμφανίσεις μαθημάτων", "",good,len(constraint.adjacency_links),is_hard))
            continue

        if scope != "teacher":
            continue

        t_id = getattr(constraint, "teacher_id", "")

        # --- UNAVAILABLE / MANDATORY_OFF ---
        if ct in (ConstraintType.UNAVAILABLE, ConstraintType.MANDATORY_OFF, ConstraintType.SPECIFIC_PERIOD_OFF):
            day = getattr(constraint, "day", None)
            period = getattr(constraint, "period", None)
            periods = getattr(constraint, "periods", None) or ([period] if period else [])
            target_days = [day.value if hasattr(day, "value") else str(day)] if day else day_values
            total = 0
            satisfied = 0
            for dv in target_days:
                for p in (periods or range(1, num_periods + 1)):
                    total += 1
                    if not local_teacher_schedule.get((t_id, dv, int(p)), False):
                        satisfied += 1
            desc = f"{t_id} μη-διαθέσιμος"
            if day:
                desc += f" ({day.value if hasattr(day, 'value') else day})"
            results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, total, is_hard))

        # --- TEACHER_MAX_PERIOD ---
        elif ct == ConstraintType.TEACHER_MAX_PERIOD:
            limit=constraint.max_period or constraint.period
            worked=[d for d in rule_days(data,constraint) if teacher_day_periods.get((t_id,d))]
            good=sum(max(teacher_day_periods[t_id,d])<=limit for d in worked) if limit else 0
            needed=constraint.min_days if constraint.min_days is not None else len(worked)
            satisfied=min(good,needed)
            results.append(ConstraintComplianceResult(constraint.id,f"{t_id} αποχώρηση έως {limit}η",t_id,satisfied,needed,is_hard))

        elif ct == ConstraintType.TEACHER_START_PERIOD:
            first=constraint.period or 1
            worked=[d for d in rule_days(data,constraint) if teacher_day_periods.get((t_id,d))]
            good=sum(min(teacher_day_periods[t_id,d])==first for d in worked)
            results.append(ConstraintComplianceResult(constraint.id,f"{t_id} πρώτη διδασκαλία {first}η",t_id,good,len(worked),is_hard))

        elif ct == ConstraintType.TEACHER_BREAK_AFTER_CONSECUTIVE:
            from src.services.teacher_break_rule import break_windows
            windows = [(dv, following) for dv in rule_days(data, constraint)
                       for _, following in break_windows(teacher_day_periods.get((t_id, dv), []),
                                                        constraint.min_consecutive_periods, num_periods)]
            satisfied = sum(not teacher_schedule.get((t_id, dv, following), False)
                            for dv, following in windows)
            desc = f"{t_id} κενό μετά από {constraint.min_consecutive_periods} συνεχόμενες ώρες"
            results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, len(windows), is_hard))

        # --- TEACHER_NO_GAPS ---
        elif ct == ConstraintType.TEACHER_NO_GAPS:
            total = 0
            satisfied = 0
            for dv in rule_days(data,constraint):
                periods_list = sorted(teacher_day_periods.get((t_id, dv), []))
                if len(periods_list) >= 2:
                    total += 1
                    gaps = gap_count(t_id, dv)
                    if gaps == 0:
                        satisfied += 1
            desc = f"{t_id} χωρίς κενά"
            results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, total, is_hard))

        # --- TEACHER_AVOID_FIRST_PERIOD / AVOID_FIRST_PERIOD ---
        elif ct in (ConstraintType.TEACHER_AVOID_FIRST_PERIOD, ConstraintType.AVOID_FIRST_PERIOD):
            selected_days = rule_days(data, constraint)
            total = len(selected_days)
            satisfied = sum(
                1 for dv in selected_days
                if not teacher_schedule.get((t_id, dv, 1), False)
            )
            desc = f"{t_id} αποφυγή 1ης ώρας"
            results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, total, is_hard))

        # --- AVOID_LAST_PERIOD ---
        elif ct == ConstraintType.AVOID_LAST_PERIOD:
            selected_days = rule_days(data, constraint)
            total = len(selected_days)
            satisfied = sum(
                1 for dv in selected_days
                if not teacher_schedule.get((t_id, dv, num_periods), False)
            )
            desc = f"{t_id} αποφυγή τελευταίας ώρας"
            results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, total, is_hard))

        # --- TEACHER_DAY_OFF ---
        elif ct == ConstraintType.TEACHER_DAY_OFF:
            day = getattr(constraint, "day", None)
            if day is not None:
                day_val = day.value if hasattr(day, "value") else str(day)
                periods_list = local_teacher_day_periods.get((t_id, day_val), [])
                results.append(
                    ConstraintComplianceResult(
                        constraint.id,
                        f"{t_id} ρεπό ({day_val})",
                        t_id,
                        0 if periods_list else 1,
                        1,
                        is_hard,
                    )
                )
            else:
                free_days = [dv for dv in day_values if not local_teacher_day_periods.get((t_id, dv), [])]
                results.append(
                    ConstraintComplianceResult(
                        constraint.id,
                        f"{t_id} τουλάχιστον μία ελεύθερη μέρα",
                        t_id,
                        1 if free_days else 0,
                        1,
                        is_hard,
                    )
                )

        elif ct == ConstraintType.TEACHER_DAILY_HOURS_TARGET:
            from src.services.teacher_daily_hours_target import target_hours_deviation, target_hours_description
            units, _ = target_hours_deviation(data, constraint, teacher_day_periods)
            total = max(num_periods, units)
            results.append(ConstraintComplianceResult(constraint.id, target_hours_description(constraint),
                t_id, total - units, total, is_hard))

        # Daily load rules apply only on worked days. With no applicable
        # days, percentage() is 100 by construction, not a failed 0/1.
        # --- MAX_DAILY_HOURS ---
        elif ct == ConstraintType.MAX_DAILY_HOURS:
            limit = getattr(constraint, "max_hours", None) or getattr(constraint, "period", None)
            if limit:
                total = 0
                satisfied = 0
                for dv in rule_days(data,constraint):
                    periods_list = teacher_day_periods.get((t_id, dv), [])
                    if periods_list:
                        total += 1
                        if len(periods_list) <= int(limit):
                            satisfied += 1
                desc = f"{t_id} έως {limit} ώρες/μέρα"
                results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, total, is_hard))

        # --- MIN_DAILY_HOURS ---
        elif ct == ConstraintType.MIN_DAILY_HOURS:
            minimum = getattr(constraint, "min_hours", None) or getattr(constraint, "period", None)
            if minimum:
                total = 0
                satisfied = 0
                for dv in rule_days(data,constraint):
                    periods_list = teacher_day_periods.get((t_id, dv), [])
                    if periods_list:
                        total += 1
                        if len(periods_list) >= int(minimum):
                            satisfied += 1
                desc = f"{t_id} τουλάχιστον {minimum} ώρες όταν έρχεται"
                results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, total, is_hard))

        elif ct == ConstraintType.MAX_GAPS_PER_WEEK:
            weekly_gaps = 0
            for dv in day_values:
                occupied = sorted(set(teacher_day_periods.get((t_id, dv), [])))
                if len(occupied) >= 2:
                    weekly_gaps += gap_count(t_id, dv)
            limit = constraint.max_weekly_gaps
            desc = f"{t_id} έως {limit} κενά/εβδομάδα (πραγματικά: {weekly_gaps})"
            results.append(ConstraintComplianceResult(constraint.id, desc, t_id,
                int(weekly_gaps <= limit), 1, is_hard))

        # --- TEACHER_MAX_GAPS ---
        elif ct == ConstraintType.TEACHER_MAX_GAPS:
            max_gaps = getattr(constraint, "desired_gaps", None)
            if max_gaps is not None:
                total = 0
                satisfied = 0
                for dv in rule_days(data,constraint):
                    periods_list = sorted(teacher_day_periods.get((t_id, dv), []))
                    if len(periods_list) >= 2:
                        total += 1
                        gaps = gap_count(t_id, dv)
                        if gaps <= int(max_gaps):
                            satisfied += 1
                desc = f"{t_id} έως {max_gaps} κενά/μέρα"
                results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, total, is_hard))

        # --- TEACHER_CONSECUTIVE_SUBJECT ---
        elif ct == ConstraintType.TEACHER_CONSECUTIVE_SUBJECT:
            subject_id = getattr(constraint, "subject_id", None)
            section_id = getattr(constraint, "section_id", None)
            block = getattr(constraint, "min_consecutive_periods", None)
            matching_reqs = [
                r for r in data.teaching_requirements
                if r.teacher_id == t_id and (not subject_id or r.subject_id == subject_id)
                and (not section_id or r.section_id == section_id)
            ]
            total = 0
            satisfied = 0
            for req in matching_reqs:
                found_block = False
                for dv in day_values:
                    if constraint.day and dv != constraint.day.value:
                        continue
                    periods_list = sorted(requirement_day_periods.get((req.id, dv), []))
                    if block:
                        found_block |= any(all(start + offset in periods_list for offset in range(block)) for start in periods_list)
                    if len(periods_list) >= 2:
                        total += 1
                        if periods_list[-1] - periods_list[0] + 1 == len(periods_list):
                            satisfied += 1
                if block:
                    total += 1
                    satisfied += int(found_block)
            desc = f"{t_id}: συνεχόμενες ώρες ίδιου μαθήματος"
            results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, max(total, 1), is_hard))

        # --- MIN_DAYS_BETWEEN_SUBJECT (teacher scope) ---
        elif ct == ConstraintType.MIN_DAYS_BETWEEN_SUBJECT:
            gap_days = int(getattr(constraint, "min_days_apart", None) or 2)
            subject_id = getattr(constraint, "subject_id", None)
            matching_reqs = [
                r for r in data.teaching_requirements
                if r.teacher_id == t_id and (not subject_id or r.subject_id == subject_id)
            ]
            total = 0
            satisfied = 0
            for req in matching_reqs:
                used_indexes = sorted(
                    idx for idx, dv in enumerate(day_values)
                    if requirement_day_periods.get((req.id, dv), [])
                )
                for first, second in zip(used_indexes, used_indexes[1:]):
                    total += 1
                    if second - first >= gap_days:
                        satisfied += 1
            desc = f"{t_id}: απόσταση ημερών μαθήματος ≥ {gap_days}"
            results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, total, is_hard))

        # --- TEACHER_DESIRED_GAPS ---
        elif ct == ConstraintType.TEACHER_DESIRED_GAPS:
            desired = getattr(constraint, "desired_gaps", 0) or 0
            total = 0
            satisfied = 0
            for dv in rule_days(data,constraint):
                total += 1
                satisfied += int(gap_count(t_id, dv) == desired)
            desc = f"{t_id} θέλει {desired} κενά/μέρα"
            results.append(ConstraintComplianceResult(constraint.id, desc, t_id, satisfied, max(total, 1), is_hard))

    return results


def teacher_compliance_summary(results: list[ConstraintComplianceResult]) -> dict[str, float]:
    """Average compliance per teacher."""
    teacher_scores: dict[str, list[float]] = defaultdict(list)
    for r in results:
        if r.teacher_id:
            teacher_scores[r.teacher_id].append(r.percentage)
    return {
        t_id: sum(scores) / len(scores) if scores else 100.0
        for t_id, scores in teacher_scores.items()
    }
