"""Exact anonymous pupil sets and parallel teaching windows for a weekly GEL export."""
from collections import defaultdict

from src.services.gel_validation import checks, orientation_paths
from src.services.pupil_coverage import pupil_partitions


def compile_gel(data, plan):
    """Reuse the same FET subgroup name whenever the same pupils attend a class."""
    if any(s.rotation for s in data.sections):
        raise ValueError("Η εναλλαγή μαθημάτων δεν υποστηρίζεται από το FET για ΓΕΛ.")
    errors = [message for _, message in checks(data)]
    if errors:
        raise ValueError("\n".join(errors))
    partitions = pupil_partitions(data)
    groups = defaultdict(list)
    plan.pupil_routes = []
    by_section = defaultdict(set)
    for req in plan.rows.values():
        by_section[req.section_id].add(req.id)
    for number, base in enumerate(sorted(partitions.families), 1):
        if partitions.families[base] and base not in partitions.exact:
            raise ValueError(f"{base} · Το FET χρειάζεται ακριβή κατανομή των μαθητών στις ομάδες.")
        cohorts = partitions.exact.get(base, [dict(group_ids=[], count=partitions.sections[base].count)])
        for index, row in enumerate(cohorts, 1):
            name = f"GEL.{number}.{index}"
            if name in partitions.sections:
                raise ValueError(f"Το αναγνωριστικό {name} χρησιμοποιείται ήδη από τμήμα.")
            route = (base, *row["group_ids"])
            plan.pupil_routes.append(set().union(*(by_section[sid] for sid in route)))
            for sid in route:
                groups[sid].append((name, row["count"]))
    bands = defaultdict(set)
    for section in data.sections:
        if sum(n for _, n in groups[section.id]) != section.count:
            raise ValueError(f"{section.name} · Ασυμφωνία μαθητών κατά τη μεταφορά στο FET.")
        if section.is_teaching_group and section.parallel_group_id:
            bands[section.parallel_group_id].add(section.id)
    plan.student_sets = groups

    # Each path already needs 18 conflict-free hours. A common upper bound of
    # 18 on their union leaves FET free to pair subjects in any legal order.
    combined = orientation_paths(data)
    for main in combined:
        bands[main].update(bands.pop(main.removesuffix("_main") + "_core"))
    for band, members in sorted(bands.items()):
        if len(members) < 2:
            continue
        ids = set().union(*(by_section[sid] for sid in members))
        hours = {sum(plan.rows[rid].hours_per_week for rid in by_section[sid]) for sid in members}
        if band in combined and hours == {6, 12}:
            limit = 18
        elif band not in combined and len(hours) == 1:
            limit = next(iter(hours))
        else:
            raise ValueError("Οι παράλληλες ομάδες ΓΕΛ δεν έχουν συμβατά ωράρια.")
        plan.select(ids, plan.grid, limit)


def apply_daily_spread(plan, requirement_sets):
    """At least one hour on each of five days leaves exactly one extra hour.

    Select all occurrences together, so splitting an assignment across teachers
    or locking a saved timetable does not depend on the order of the six rows.
    """
    for ids in sorted(requirement_sets):
        for di in range(len(plan.days)):
            plan.select(ids, {(di, p) for p in range(plan.n)}, 1, mode="min")
