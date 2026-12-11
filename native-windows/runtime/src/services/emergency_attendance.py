"""Selected-day attendance from declared base-class memberships; never edit records."""
from src.services.pupil_coverage import pupil_schedule_rows
from types import SimpleNamespace


def validate_absent_sections(data, absent):
    bases = {s.id for s in data.sections if not s.is_teaching_group}
    if set(absent) - bases:
        raise ValueError("Επίλεξε υπάρχοντα βασικά τμήματα ως απόντα, όχι μαθητικές υποομάδες.")


def present_day_data(data, absent):
    validate_absent_sections(data, absent)
    if not absent:
        return data
    absent = set(absent)
    projected = data.model_copy(deep=True)
    for section in projected.sections:
        if not section.is_teaching_group:
            if section.id in absent:
                section.count = 0
            continue
        members = set(section.member_section_ids)
        if not members & absent:
            continue
        counts = dict(section.member_student_counts)
        if not counts and len(members) == 1:
            counts = {next(iter(members)): section.count}
        if members <= absent:
            counts = {member: 0 for member in members}
        else:
            if set(counts) != members or sum(counts.values()) != section.count:
                raise ValueError(f"Η μικτή ομάδα {section.name} χρειάζεται ακριβή πλήθη μαθητών ανά τμήμα πριν αφαιρεθεί η συμμετοχή απόντων.")
            counts = {member: 0 if member in absent else count for member, count in counts.items()}
        section.member_student_counts = counts
        section.member_student_numbers = {base: [] if base in absent else numbers
            for base, numbers in section.member_student_numbers.items()}
        section.count = sum(counts.values())
    return projected


def present_base_ids(section, absent):
    return set(section.member_section_ids if section.is_teaching_group else [section.id]) - set(absent)


def emergency_pupil_rows(data, schedule, day, absent):
    if not absent:
        return pupil_schedule_rows(data, schedule, allow_possible=True)
    fixed = SimpleNamespace(entries=lambda: [e for e in schedule.entries() if e.slot.day.value != day])
    fixed_rows, fixed_errors = pupil_schedule_rows(data, fixed, allow_possible=True)
    projected = present_day_data(data, absent).model_copy(deep=True)
    projected.schedule_frame.days = [d for d in data.schedule_frame.days if d.value == day]
    selected_rows, selected_errors = pupil_schedule_rows(projected, schedule, allow_possible=True)
    rows = [r for r in fixed_rows if r['day'] != day]
    rows.extend(r for r in selected_rows if r['section_id'] not in absent and r['count'] > 0)
    # All possible paths are checked when a partition intersection is unspecified.
    return rows, list(dict.fromkeys(fixed_errors + selected_errors))


def teachers_without_pupils(snapshot):
    """No teaching-presence demand when every own occurrence has absent pupils."""
    if not snapshot.absent_section_ids:
        return set()
    from src.services.emergency_occurrences import participants
    remaining = set().union(*(participants(e) for e in snapshot.surviving)) if snapshot.surviving else set()
    originals = set().union(*(participants(e) for e in snapshot.originals)) if snapshot.originals else set()
    fully_absent = {row['occurrence_id'] for row in snapshot.changes if row.get('all_pupils_absent')}
    return {teacher for teacher in originals - remaining if all(
        f'{snapshot.day}:{i}' in fully_absent for i, entry in enumerate(snapshot.originals)
        if teacher in participants(entry))}


def teachers_with_cancelled_day(snapshot):
    """Exempt teaching presence only when every original lesson was cancelled.

    Applies only to the selected emergency day. A lesson retained by a
    replacement is not cancelled. Missing baseline assignments stay strict.
    """
    from src.services.emergency_occurrences import participants
    originals = set().union(*(participants(e) for e in snapshot.originals)) if snapshot.originals else set()
    remaining = set().union(*(participants(e) for e in snapshot.surviving)) if snapshot.surviving else set()
    cancelled = {row['occurrence_id'] for row in snapshot.changes if row.get('kind') == 'cancelled'}
    return {teacher for teacher in originals - remaining if all(
        f'{snapshot.day}:{i}' in cancelled for i, entry in enumerate(snapshot.originals)
        if teacher in participants(entry))}
