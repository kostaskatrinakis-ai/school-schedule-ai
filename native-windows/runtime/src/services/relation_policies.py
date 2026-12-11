"""Exact shared semantics for selected subject sets and teacher time regions."""
from src.services.emergency_occurrences import participants
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement

RELATION_TYPES = {"subject_set_daily_limit", "teacher_time_region_days"}


def relation_cells(data, rule):
    days = [d.value for d in data.schedule_frame.days]
    n = data.schedule_frame.periods_per_day
    for key, entities in (("teacher_ids", data.teachers), ("subject_ids", data.subjects), ("section_ids", data.sections)):
        missing = set(getattr(rule, key)) - {e.id for e in entities}
        if missing:
            raise ValueError(f"Περιορισμός {rule.id}: άγνωστα {key}: {', '.join(sorted(missing))}.")
    cells = {(s.day.value, s.period) for s in rule.time_slots}
    if any(d not in days or not 1 <= p <= n for d, p in cells):
        raise ValueError(f"Περιορισμός {rule.id}: ο χρονικός χάρτης περιέχει ώρες εκτός του ενεργού ωραρίου.")
    return cells or {(d, p) for d in days for p in range(1, n + 1)}


def relation_requirements(data, rule, section_id):
    sections = build_sections_by_id(data.sections)
    return {r.id for r in data.teaching_requirements if r.subject_id in rule.subject_ids and
            section_id in {r.section_id, *occupied_section_ids_for_requirement(r, sections)}}


def audit_relation(data, schedule, rule):
    cells = relation_cells(data, rule)
    days = [d.value for d in data.schedule_frame.days]
    entries = schedule.entries()
    observations = []
    if rule.constraint_type.value == "subject_set_daily_limit":
        for sid in rule.section_ids:
            reqs = relation_requirements(data, rule, sid)
            for day in days:
                periods = sorted({e.slot.period for e in entries if e.assignment_id in reqs and
                                  e.slot.day.value == day and (day, e.slot.period) in cells})
                observations.append(dict(target_id=sid, day=day, periods=periods,
                    actual=len(periods), limit=rule.max_count, excess=max(0, len(periods)-rule.max_count)))
    else:
        for tid in rule.teacher_ids:
            working = sorted({e.slot.day.value for e in entries if tid in participants(e) and
                              (e.slot.day.value, e.slot.period) in cells}, key=days.index)
            observations.append(dict(target_id=tid, days=working, actual=len(working),
                limit=rule.max_days, excess=max(0, len(working)-rule.max_days)))
    return dict(units=sum(r["excess"] for r in observations),
                days=sorted({d for r in observations if r["excess"] for d in ([r["day"]] if "day" in r else r["days"])}, key=days.index),
                observations=observations)
