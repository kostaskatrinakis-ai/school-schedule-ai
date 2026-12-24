"""GEL emergency duty cover, computed only from the selected day's final schedule."""
from collections import defaultdict, deque

from src.domain.enums import SchoolType
from src.services.duty_scheduler import _segment_weight, _segments_for_post
from src.services.editable_schedule_rules import active_constraints, target_days
from src.services.emergency_occurrences import participants
from src.services.external_school_calendar import external_calendar
from src.solvers.common import blocked_slots_for_constraint, is_slot_availability_constraint

PREFIX = "Έκτακτη εφημερία · "
LABELS = {"full": "όλη η ημέρα", "first": "1η βάρδια", "second": "2η βάρδια"}


def _blocked_periods(data, plan):
    day = plan.day.value
    day_index = data.schedule_frame.days.index(plan.day)
    blocked = defaultdict(set)
    for teacher, periods in plan.absent_teacher_periods.items():
        blocked[teacher].update(periods)
    for (teacher, weekday), cell in external_calendar(data).items():
        if weekday == day:
            blocked[teacher].update(cell["blocked"] | cell["travel"])
    for rule in active_constraints(data):
        if not rule.is_hard or rule.scope.value != "teacher" or day not in target_days(data, rule):
            continue
        if is_slot_availability_constraint(rule):
            blocked[rule.teacher_id].update(p + 1 for d, p in blocked_slots_for_constraint(data, rule) if d == day_index)
        elif rule.constraint_type.value == "teacher_max_period" and rule.min_days is None:
            limit = rule.max_period or rule.period
            if limit:
                blocked[rule.teacher_id].update(range(limit + 1, data.schedule_frame.periods_per_day + 1))
        elif rule.constraint_type.value == "teacher_start_period":
            blocked[rule.teacher_id].update(range(1, rule.period or 1))
        elif rule.constraint_type.value == "teacher_day_off" and rule.day == plan.day:
            blocked[rule.teacher_id].update(range(1, data.schedule_frame.periods_per_day + 1))
    return blocked


def _match(options):
    """Maximize covered shifts. Reassign only substitutes, never regular incumbents."""
    assigned, owner = {}, {}
    for start in sorted(options, key=lambda index: len(options[index])):
        queue = deque([start])
        reached_by = {}
        while queue:
            shift = queue.popleft()
            for teacher in options[shift]:
                if teacher in reached_by:
                    continue
                reached_by[teacher] = shift
                if teacher in owner:
                    queue.append(owner[teacher])
                    continue
                # The augmenting path ends at a free teacher. Reverse its assignments.
                while teacher is not None:
                    shift = reached_by[teacher]
                    previous = assigned.get(shift)
                    assigned[shift] = teacher
                    owner[teacher] = shift
                    teacher = previous
                queue.clear()
                break
    return assigned


def attach_emergency_duties(data, plan):
    """Create a separate, auditable daily roster without altering weekly duty records."""
    if data.school_type != SchoolType.GEL:
        return
    plan.diagnostics = [line for line in plan.diagnostics if not line.startswith(PREFIX)]
    assignments = [row.model_dump(mode="json") for row in data.duty_assignments if row.day == plan.day]
    if not assignments:
        return
    posts = {post.id: post for post in data.duty_posts}
    names = {t.id: t.name or t.id for t in data.teachers}
    n = data.schedule_frame.periods_per_day
    windows = {(post.id, segment): set(range(low, high + 1))
               for post in data.duty_posts for segment, low, high in _segments_for_post(post, n)}
    absent = set(plan.absent_teacher_ids)
    unavailable = absent | set(data.duty_excluded_teacher_ids) | {row["teacher_id"] for row in assignments}
    presence, load = defaultdict(set), defaultdict(float)
    for entry in plan.repaired_schedule.entries():
        if entry.slot.day == plan.day:
            for teacher in participants(entry):
                if teacher in names and teacher not in unavailable:
                    presence[teacher].add(entry.slot.period)
    for row in data.duty_assignments:
        load[row.teacher_id] += _segment_weight(row.segment)

    blocked = _blocked_periods(data, plan)
    options = {}
    for i, row in enumerate(assignments):
        teacher = row["teacher_id"]
        window = windows.get((row["post_id"], row["segment"]))
        if not teacher or (teacher not in absent and not any(
                window is None or p in window for p in plan.absent_teacher_periods.get(teacher, []))):
            continue
        options[i] = sorted((t for t, periods in presence.items()
                             if window and window & periods and not window & blocked[t]),
                            key=lambda t: (load[t], t))

    matched = _match(options)
    changes = []
    for i in options:
        row = assignments[i]
        post = posts.get(row["post_id"])
        title = (post.name or post.id) if post else row["post_id"]
        seat = f" · θέση {row['slot_index'] + 1}" if post and post.required_teachers > 1 else ""
        segment = LABELS.get(row["segment"], row["segment"])
        previous = row["teacher_id"]
        replacement = matched.get(i, "")
        row["teacher_id"] = replacement
        result = names[replacement] if replacement else "ΑΚΑΛΥΠΤΗ · δεν υπάρχει διαθέσιμος αναπληρωτής"
        message = f"{PREFIX}{title}{seat} · {segment} · {names.get(previous, previous)} → {result}"
        changes.append({**row, "original_teacher_id": previous, "message": message})
        plan.diagnostics.append(message)
    plan.validation.update(duty_assignments=assignments, duty_changes=changes)
