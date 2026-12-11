"""Move ordinary class assignments into both physical groups when a split is saved."""
from src.services.teaching_rotation import rotation_groups


def reconcile_rotation_assignments(previous, updated):
    new_ids = {section.id for section in updated.sections}
    removed = {section.id for section in previous.sections} - new_ids
    rotation_members = {sid for section in updated.sections if section.rotation for sid in section.member_section_ids}
    affected_old_groups = {section.id for section in previous.sections
                           if section.is_teaching_group and rotation_members.intersection(section.member_section_ids)}
    removed_assignments = [row for row in previous.teaching_requirements if row.section_id in removed & affected_old_groups]
    if removed_assignments:
        raise ValueError("Οι ομάδες που αντικαθίστανται έχουν ήδη αναθέσεις. Μετέφερε πρώτα τις αναθέσεις τους ή κράτησε τους ίδιους κωδικούς ομάδων.")
    requirements = list(updated.teaching_requirements)
    existing_ids = {row.id for row in requirements}
    changed_ids = set()
    for key, groups in rotation_groups(updated).items():
        if len(groups) != 2 or groups[0].rotation != groups[1].rotation:
            raise ValueError(f"Η εναλλαγή {key} χρειάζεται δύο ομάδες με την ίδια ρύθμιση.")
        config = groups[0].rotation
        members = set(groups[0].member_section_ids)
        for subject_id, expected_hours in config.subject_hours.items():
            base_rows = [row for row in requirements if row.section_id in members and row.subject_id == subject_id]
            if not base_rows:
                continue
            group_ids = {group.id for group in groups}
            if len(members) != 1 or len(base_rows) != 1 or any(row.section_id in group_ids and row.subject_id == subject_id for row in requirements):
                raise ValueError(f"Η ανάθεση {subject_id} υπάρχει ήδη σε περισσότερες εγγραφές. Όρισε τις ώρες ανά ομάδα πριν αποθηκεύσεις την εναλλαγή.")
            original = base_rows[0]
            if original.hours_per_week != expected_hours or original.is_co_teaching:
                raise ValueError(f"Η ανάθεση {subject_id} χρειάζεται έλεγχο πριν μεταφερθεί στις δύο ομάδες: αναμένονται {expected_hours} ώρες ανά ομάδα.")
            requirements.remove(original)
            for index, group in enumerate(groups):
                new_id = original.id
                if index:
                    new_id = f"{original.id}_GROUP_2"
                    suffix = 2
                    while new_id in existing_ids:
                        new_id = f"{original.id}_GROUP_2_{suffix}"
                        suffix += 1
                existing_ids.add(new_id)
                requirements.append(original.model_copy(update={"id": new_id, "section_id": group.id}))
            changed_ids.add(original.id)
    if changed_ids:
        updated.teaching_requirements = requirements
        schedules = [updated.base_schedule] + [plan.repaired_schedule for plan in updated.emergency_plans]
        for schedule in schedules:
            if schedule is not None:
                schedule.scheduled_assignments = [row for row in schedule.scheduled_assignments if row.requirement_id not in changed_ids]
        updated.sync_legacy_from_core()
    return updated
