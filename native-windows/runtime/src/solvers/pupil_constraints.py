"""Pupil continuity/minimums use actual cohorts rather than class occupancy unions."""
from src.services.pupil_coverage import pupil_partitions, choose_pupil_family, unfilled_complementary_base_ids
from src.services.teaching_rotation import rotation_assignment_deficits
from src.teaching_group_logic import build_sections_by_id, requirement_parallel_sections


def regular_pupil_plan(data):
    partitions = pupil_partitions(data)
    synchronized = requirement_parallel_sections(data.teaching_requirements, build_sections_by_id(data.sections))
    complete_families = set()
    for key, gids in synchronized.items():
        groups = [partitions.sections[g] for g in gids]
        if len(gids) >= 2 and not rotation_assignment_deficits(data, groups):
            complete_families.add((key.removeprefix('GROUP::'), frozenset(gids)))
    plan = {}
    for base, families in partitions.families.items():
        partial = []
        for family, groups in families.items():
            complete = sum(groups.values()) == partitions.sections[base].count
            synchronized_groups = any(f == family and set(groups) <= gids for f, gids in complete_families)
            if not complete or (len(groups) > 1 and not synchronized_groups):
                partial.append(family)
        plan[base] = choose_pupil_family(partitions, base, partial)
    return partitions, plan


def add_pupil_working(model, data, raw, partitions, plan):
    working = {}
    days, n = len(data.schedule_frame.days), data.schedule_frame.periods_per_day
    for base, selected in plan.items():
        if base in partitions.exact:
            for di in range(days):
                for pi in range(n):
                    for row in partitions.exact[base]:
                        terms = [raw.get((sid, di, pi), 0) for sid in [base] + row['group_ids']]
                        active = model.NewBoolVar(f"pupil_work_{row['cohort_id']}_{di}_{pi}")
                        model.Add(sum(terms) <= 1)
                        model.AddMaxEquality(active, terms)
                        working[row['cohort_id'], di, pi] = active
            continue
        for di in range(days):
            for pi in range(n):
                full_terms = [raw.get((base, di, pi), 0)]
                for family, groups in partitions.families[base].items():
                    if sum(groups.values()) != partitions.sections[base].count:
                        continue
                    complete = model.NewBoolVar(f'pupil_full_{base}_{family}_{di}_{pi}')
                    model.AddMinEquality(complete, [raw.get((gid, di, pi), 0) for gid in groups])
                    full_terms.append(complete)
                for cid, _, _, gid in partitions.cohorts(base, selected):
                    active = model.NewBoolVar(f'pupil_work_{cid}_{di}_{pi}')
                    model.AddMaxEquality(active, full_terms + ([raw.get((gid, di, pi), 0)] if gid else []))
                    working[cid, di, pi] = active
    return working


def add_pupil_prefix(model, working, n, selected_days=None):
    for cid, di in {(cid, di) for cid, di, _ in working}:
        if selected_days is None or di in selected_days:
            for pi in range(1, n):
                model.Add(working[cid, di, pi] <= working[cid, di, pi-1])


def add_unfilled_rotation_end(model, data, raw, working, partitions, plan):
    """An unstaffed complementary slot is the actual end of its base class day."""
    from src.services.teaching_rotation import rotation_groups
    for groups in rotation_groups(data).values():
        primary = groups[0].rotation.primary_subject_id
        if not any(subject != primary for _, subject, _ in rotation_assignment_deficits(data, groups)):
            continue
        for group in groups:
            for base in group.member_section_ids:
                family = group.parallel_group_id or group.id
                cid = f'{base}:{family}:{group.id}'
                exact = base in partitions.exact and any(group.id in r['group_ids'] for r in partitions.exact[base])
                if not exact and (plan.get(base) != family or cid not in {key[0] for key in working}):
                    continue
                for di in range(len(data.schedule_frame.days)):
                    for pi in range(data.schedule_frame.periods_per_day-1):
                        other = model.NewBoolVar(f'rotation_other_{cid}_{di}_{pi}')
                        model.AddMaxEquality(other, [raw.get((g.id, di, pi), 0) for g in groups if g.id != group.id])
                        own = raw.get((group.id, di, pi), 0)
                        for later in range(pi+1, data.schedule_frame.periods_per_day):
                            for affected_cid, _, _, _ in partitions.cohorts(base, plan[base]):
                                model.Add(working[affected_cid, di, later] <= 1-other+own)


def pupil_weekly_capacity_errors(data, partitions=None, plan=None):
    """Prove a pupil-hour shortfall by an upper bound; no solve or relaxation."""
    from collections import Counter
    from src.services.editable_schedule_rules import active_constraints
    from src.solvers.common import assignment_shadow_ids
    minimum = max((getattr(r, 'min_daily_periods', 0) or 0 for r in active_constraints(data)
                   if r.is_hard and r.constraint_type.value == 'school_early_finish'), default=0)
    if not minimum:
        return []
    if partitions is None:
        partitions, plan = regular_pupil_plan(data)
    shadow = assignment_shadow_ids(data)
    hours = Counter()
    for requirement in data.teaching_requirements:
        if requirement.id not in shadow:
            hours[requirement.section_id] += requirement.hours_per_week
    needed = minimum * len(data.schedule_frame.days)
    errors = []
    preference_bases = unfilled_complementary_base_ids(data)
    for base, selected in plan.items():
        if base in preference_bases:
            continue  # Distribution target cannot require unstaffed lessons.
        if base in partitions.exact:
            for row in partitions.exact[base]:
                available = hours[base] + sum(hours[g] for g in row['group_ids'])
                if available < needed:
                    errors.append(f"{row['name']} ({row['count']} μαθητές): οι πραγματικές αναθέσεις καλύπτουν το πολύ {available} ώρες/εβδομάδα, ενώ απαιτούνται {needed}.")
            continue
        shared = hours[base]
        for family, groups in partitions.families[base].items():
            if family != selected and sum(groups.values()) == partitions.sections[base].count:
                shared += min(hours[g] for g in groups)
        for _, name, count, gid in partitions.cohorts(base, selected):
            available = shared + (hours[gid] if gid else 0)
            if available < needed:
                errors.append(f'{name} ({count} μαθητές): οι πραγματικές αναθέσεις καλύπτουν το πολύ '
                              f'{available} ώρες/εβδομάδα, ενώ το ελάχιστο {minimum} ανά ημέρα απαιτεί {needed}. '
                              'Οι ώρες της άλλης υποομάδας δεν προσμετρώνται. Χρειάζεται συμπλήρωση της στελέχωσης/αναθέσεων· ο κανόνας δεν χαλαρώνει.')
    return errors
