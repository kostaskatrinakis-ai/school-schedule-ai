"""Exact daily pupil paths from declared partitions, without invented intersections."""
from collections import defaultdict
from dataclasses import dataclass

from src.services.teaching_group_membership import teaching_group_membership_errors

DAY_NAMES = dict(Monday="Δευτέρα", Tuesday="Τρίτη", Wednesday="Τετάρτη", Thursday="Πέμπτη", Friday="Παρασκευή")


def unfilled_complementary_base_ids(data):
    """Base classes with missing declared non-primary rotation assignments.

    This pure staffing check uses actual weekly assignments, never a subject
    name or a teacher's mere presence in the catalogue. Its result applies to
    all actual pupil cohorts of the affected base classes. Their daily minimum
    is a distribution preference; pupil continuity and trailing departure stay
    hard. Absences and cancellations remain the emergency adapter's concern.
    """
    from src.services.teaching_rotation import rotation_groups, rotation_assignment_deficits
    affected = set()
    for groups in rotation_groups(data).values():
        if any(subject != section.rotation.primary_subject_id
               for section, subject, _ in rotation_assignment_deficits(data, groups)):
            affected.update(base for group in groups for base in group.member_section_ids)
    return affected


@dataclass
class PupilPartitions:
    sections: dict
    families: dict
    exact: dict

    def cohorts(self, base, family=None):
        section = self.sections[base]
        if base in self.exact:
            return [(r['cohort_id'], r['name'], r['count'], None) for r in self.exact[base]]
        if family is None:
            return [(base, section.name, section.count, None)]
        groups = self.families[base][family]
        rows = [(f"{base}:{family}:{gid}", self.sections[gid].name, count, gid)
                for gid, count in groups.items()]
        remaining = section.count - sum(groups.values())
        if remaining:
            rows.append((f"{base}:{family}:remaining", section.name + " (υπόλοιποι μαθητές)", remaining, None))
        return rows


def pupil_partitions(data):
    errors = teaching_group_membership_errors(data)
    if errors:
        raise ValueError("\n".join(errors))
    sections = {s.id: s for s in data.sections}
    families = {s.id: defaultdict(dict) for s in data.sections if not s.is_teaching_group}
    for group in data.sections:
        if not group.is_teaching_group:
            continue
        for base in group.member_section_ids:
            if base not in families:
                raise ValueError("Άγνωστο βασικό τμήμα στην ομάδα " + group.name)
            count = group.member_student_counts.get(base)
            # One base class makes the stored group total unambiguous.
            if count is None and len(group.member_section_ids) == 1:
                count = group.count
            if count is None:
                raise ValueError(f"Η ομάδα {group.name} χρειάζεται πλήθος μαθητών ανά βασικό τμήμα για έλεγχο ωρών και κενών.")
            if not 0 <= count <= sections[base].count:
                raise ValueError("Μη έγκυρο πλήθος μαθητών στην ομάδα " + group.name)
            if count:
                families[base][group.parallel_group_id or group.id][group.id] = count
    for base, partitions in families.items():
        for groups in partitions.values():
            if sum(groups.values()) > sections[base].count:
                raise ValueError("Οι ομάδες υπερβαίνουν τους μαθητές του " + sections[base].name)
    from src.services.pupil_membership import exact_cohorts
    return PupilPartitions(sections, families, exact_cohorts(sections, families))


def choose_pupil_family(partitions, base, partial_families, day=None):
    if base in partitions.exact:
        return None
    partial = sorted(set(partial_families))
    if len(partial) > 1:
        names = ", ".join(" / ".join(partitions.sections[g].name for g in partitions.families[base][f]) for f in partial)
        context = " — " + DAY_NAMES.get(day, day) if day else ""
        raise ValueError(f"Το {partitions.sections[base].name}{context} έχει μερική κάλυψη σε διαφορετικές κατανομές ({names}). Χρειάζεται η αντιστοίχιση μαθητών μεταξύ κατανομών για ασφαλή έλεγχο ελάχιστων ωρών και κενών.")
    return partial[0] if partial else next(iter(partitions.families[base]), None)


def pupil_schedule_rows(data, schedule, allow_possible=False):
    """Each row includes shared instruction and that cohort's own instruction."""
    try:
        partitions = pupil_partitions(data)
    except ValueError as exc:
        return [], str(exc).splitlines()
    reqs = {r.id: r for r in data.teaching_requirements}
    raw = defaultdict(set)
    for entry in schedule.entries():
        req = reqs.get(entry.assignment_id)
        if req:
            raw[req.section_id, entry.slot.day.value].add(int(entry.slot.period))
    rows, errors = [], []
    for base, families in partitions.families.items():
        total = partitions.sections[base].count
        for day in data.schedule_frame.days:
            d = day.value
            if base in partitions.exact:
                for row in partitions.exact[base]:
                    periods = set(raw[base, d])
                    for gid in row['group_ids']:
                        periods.update(raw[gid, d])
                    rows.append(dict(row, section_id=base, day=d, periods=sorted(periods), uncertain=False))
                continue
            full = set(raw[base, d])
            partial = set()
            for family, groups in families.items():
                periods = set().union(*(raw[g, d] for g in groups))
                for period in periods:
                    amount = sum(count for gid, count in groups.items() if period in raw[gid, d])
                    if amount == total:
                        full.add(period)
                    elif amount and period not in raw[base, d]:
                        partial.add(family)
            try:
                family = choose_pupil_family(partitions, base, partial, d)
            except ValueError as exc:
                if allow_possible:
                    from src.services.pupil_possible_paths import possible_pupil_paths
                    for row in possible_pupil_paths(partitions, base, partial):
                        periods = full | set().union(*(raw[g, d] for g in row['group_ids']))
                        rows.append(dict(row, section_id=base, day=d, periods=sorted(periods), uncertain=False))
                    continue
                errors.append(str(exc))
                rows.append(dict(section_id=base, cohort_id=base, name=partitions.sections[base].name,
                                 count=total, day=d, periods=sorted(full), uncertain=True))
                continue
            for cid, name, count, gid in partitions.cohorts(base, family):
                rows.append(dict(section_id=base, cohort_id=cid, name=name, count=count, day=d,
                                 periods=sorted(full | (raw[gid, d] if gid else set())), uncertain=False))
    return rows, errors


def minimum_pupil_errors(rows, minimum, data=None):
    """Hard minimum faults; unfilled complements make that floor a preference."""
    exempt = unfilled_complementary_base_ids(data) if data is not None else set()
    return [f"Ελάχιστες ημερήσιες περίοδοι μαθητών: {r['name']} — {DAY_NAMES.get(r['day'], r['day'])}, "
            f"{len(r['periods'])}/{minimum} ώρες ({'έως ' if r.get('potential') else ''}{r['count']} μαθητές)."
            for r in rows if not r['uncertain'] and (not exempt or r['section_id'] not in exempt) and len(r['periods']) < minimum]


def pupil_gap_errors(rows, days=None):
    errors = []
    for row in rows:
        if row['uncertain'] or (days is not None and row['day'] not in days):
            continue
        ps = row['periods']
        gaps = sorted(set(range(1, max(ps)+1)) - set(ps)) if ps else []
        if gaps:
            errors.append(f"Εσωτερικό ή αρχικό κενό μαθητών: {row['name']} — {DAY_NAMES.get(row['day'], row['day'])}, "
                          f"ώρες {', '.join(map(str, gaps))} ({'έως ' if row.get('potential') else ''}{row['count']} μαθητές).")
    return errors


def pupil_minimum_counts(data, rows, minimum, base_ids=None):
    """Keep the UI's base-class/day denominator; all cohorts must meet the rule."""
    cells = defaultdict(list)
    for row in rows:
        cells[row['section_id'], row['day']].append(row)
    expected = [(s.id, d.value) for s in data.sections if not s.is_teaching_group
                and (base_ids is None or s.id in base_ids) for d in data.schedule_frame.days]
    good = sum(bool(cells[key]) and all(not r['uncertain'] and len(r['periods']) >= minimum for r in cells[key]) for key in expected)
    return good, len(expected)


def unfilled_rotation_errors(data, schedule, rows):
    from src.services.teaching_rotation import rotation_groups, rotation_assignment_deficits
    raw = defaultdict(set)
    base_activity = defaultdict(set)
    sections = {s.id: s for s in data.sections}
    for entry in schedule.entries():
        raw[entry.section_id, entry.slot.day.value].add(entry.slot.period)
        section = sections.get(entry.section_id)
        if section:
            for base in section.member_section_ids if section.is_teaching_group else [section.id]:
                base_activity[base, entry.slot.day.value].add(entry.slot.period)
    errors = []
    for groups in rotation_groups(data).values():
        primary = groups[0].rotation.primary_subject_id
        if not any(subject != primary for _, subject, _ in rotation_assignment_deficits(data, groups)):
            continue
        for group in groups:
            for row in rows:
                if row['uncertain'] or not (group.id in row.get('group_ids', []) or row['cohort_id'].endswith(':'+group.id)):
                    continue
                other = set().union(*(raw[g.id, row['day']] for g in groups if g.id != group.id))
                for period in sorted(other - raw[group.id, row['day']]):
                    if any(p > period for p in base_activity[row['section_id'], row['day']]):
                        errors.append(f"Ακάλυπτη ώρα εναλλαγής πριν από μεταγενέστερο μάθημα: {row['name']} — "
                                      f"{DAY_NAMES.get(row['day'], row['day'])}, ώρα {period}. Η εναλλαγή πρέπει να είναι η τελευταία πραγματική ώρα του τμήματος.")
    return errors


def saved_pupil_messages(data):
    """Report existing timetable faults without blocking input for regeneration."""
    from src.services.editable_schedule_rules import active_constraints
    if not data.base_schedule.entries():
        return []
    rows, composition_errors = pupil_schedule_rows(data, data.base_schedule)
    errors = list(composition_errors)
    for rule in active_constraints(data):
        if rule.is_hard and getattr(rule, 'min_daily_periods', None):
            errors.extend(minimum_pupil_errors(rows, rule.min_daily_periods, data=data))
    preference_bases = unfilled_complementary_base_ids(data)
    continuity_rows = rows if data.solver_rules.avoid_student_gaps else [r for r in rows if r['section_id'] in preference_bases]
    errors.extend(pupil_gap_errors(continuity_rows))
    errors.extend(unfilled_rotation_errors(data, data.base_schedule, rows))
    return ['Αποθηκευμένο πρόγραμμα: '+e for e in dict.fromkeys(errors)]
