"""Declared pupil partitions: partial groups never stand for a full class."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from src.services.pupil_coverage import (
    choose_pupil_family,
    pupil_partitions,
    pupil_schedule_rows,
    unfilled_complementary_base_ids,
)
from src.teaching_group_logic import occupied_section_ids_for_requirement


@dataclass
class PupilCoverage:
    cohorts: dict[str, list[str]]
    bundle_cohorts: list[set[str]]
    bundle_sections: list[set[str]]
    details: list[dict]
    exact_bases: set[str] = field(default_factory=set)
    possible_rows: dict = field(default_factory=dict)


def build_pupil_coverage(data, entries, bundles, allow_ambiguous=False, absent_section_ids=()):
    partitions = pupil_partitions(data)
    sections, families = partitions.sections, partitions.families
    requirements = {r.id: r for r in data.teaching_requirements}
    states, partial = [], defaultdict(set)
    for indices in bundles:
        full, base_ids = set(), set()
        groups_by_base = defaultdict(lambda: defaultdict(set))
        for index in indices:
            req = requirements[entries[index].assignment_id]
            section = sections[req.section_id]
            base_ids.update(set(occupied_section_ids_for_requirement(req, sections)) - set(absent_section_ids))
            if not section.is_teaching_group:
                full.add(section.id)
            else:
                for base in section.member_section_ids:
                    if base in absent_section_ids:
                        continue
                    family = section.parallel_group_id or section.id
                    if section.id in families[base].get(family, {}):
                        groups_by_base[base][family].add(section.id)
        for base, selected_families in groups_by_base.items():
            for family, selected in selected_families.items():
                amount = sum(families[base][family][gid] for gid in selected)
                if base not in full and amount < sections[base].count:
                    partial[base].add(family)
        states.append((full, groups_by_base, base_ids))
    cohorts, possible_rows = {}, {}
    for base in families:
        if base in absent_section_ids:
            continue
        try:
            family = choose_pupil_family(partitions, base, partial[base])
            cohorts[base] = [r[0] for r in partitions.cohorts(base, family)]
        except ValueError:
            if not allow_ambiguous:
                from src.services.pupil_possible_paths import possible_pupil_paths
                possible_rows[base] = possible_pupil_paths(partitions, base, partial[base])
                cohorts[base] = [row['cohort_id'] for row in possible_rows[base]]
                continue
            # Fixed days are never rewritten. Their registered-rule audit uses
            # exact per-day rows and explicitly diagnoses unknown compositions.
            cohorts[base] = [r[0] for f in families[base] for r in partitions.cohorts(base, f)]
    covered, occupied, details = [], [], []
    for indices, (full, groups_by_base, base_ids) in zip(bundles, states, strict=True):
        tokens = set()
        for base in base_ids:
            if base in partitions.exact:
                selected = set().union(*groups_by_base[base].values()) if groups_by_base[base] else set()
                matching = [r for r in partitions.exact[base] if base in full or selected.intersection(r['group_ids'])]
                if any(sum(base == entries[i].section_id or entries[i].section_id in r['group_ids'] for i in indices) > 1 for r in matching):
                    raise ValueError('Σύγκρουση μαθητών μέσα σε παράλληλα μαθήματα: ' + sections[base].name)
                tokens.update(r['cohort_id'] for r in matching)
                amount = sum(r['count'] for r in matching)
                details.append(dict(section_id=base, period=entries[indices[0]].slot.period,
                    covered_students=amount, total_students=sections[base].count,
                    full_class=amount == sections[base].count, group_ids=sorted(selected)))
                continue
            if base in full:
                tokens.update(cohorts[base])
                details.append(dict(section_id=base, period=entries[indices[0]].slot.period,
                                    covered_students=sections[base].count, total_students=sections[base].count, full_class=True))
                continue
            for family, selected in groups_by_base[base].items():
                counts = families[base][family]
                amount = sum(counts[group] for group in selected)
                complete = amount == sections[base].count
                if complete:
                    tokens.update(cohorts[base])
                elif base in possible_rows:
                    tokens.update(r['cohort_id'] for r in possible_rows[base] if selected.intersection(r['group_ids']))
                else:
                    tokens.update(f"{base}:{family}:{group}" for group in selected
                                  if f"{base}:{family}:{group}" in cohorts[base])
                details.append(dict(section_id=base, period=entries[indices[0]].slot.period,
                                    covered_students=amount, total_students=sections[base].count,
                                    full_class=complete, group_ids=sorted(selected)))
        covered.append(tokens)
        occupied.append(base_ids)
    # Several disjoint groups may now share a period. Report their union once.
    exact_details = {}
    for indices, tokens, bases in zip(bundles, covered, occupied, strict=True):
        for base in bases & partitions.exact.keys():
            day, period = entries[indices[0]].slot.day.value, entries[indices[0]].slot.period
            row = exact_details.setdefault((base, day, period), dict(tokens=set(), groups=set()))
            row['tokens'].update(tokens & set(cohorts[base]))
            row['groups'].update(entries[i].section_id for i in indices if entries[i].section_id != base)
    details = [r for r in details if r['section_id'] not in partitions.exact]
    for (base, day, period), row in sorted(exact_details.items()):
        count = sum(r['count'] for r in partitions.exact[base] if r['cohort_id'] in row['tokens'])
        details.append(dict(section_id=base, day=day, period=period, covered_students=count,
            total_students=sections[base].count, full_class=count == sections[base].count, group_ids=sorted(row['groups'])))
    return PupilCoverage(cohorts, covered, occupied, details, set(partitions.exact), possible_rows)


def emergency_minimum_overrides(data, snapshot, coverage):
    """Cap minimums at real available lessons after absences or staffing gaps."""
    from src.services.editable_schedule_rules import active_constraints
    from src.services.emergency_occurrences import schedule_of

    partitions = pupil_partitions(data)
    sections = partitions.sections
    affected = set()
    cancelled_groups = defaultdict(set)
    for change in snapshot.changes:
        if change['kind'] != 'cancelled':
            continue
        section = sections[change['section_id']]
        if not section.is_teaching_group:
            affected.update(coverage.cohorts.get(section.id, []))
        else:
            for base in section.member_section_ids:
                if base in coverage.possible_rows:
                    affected.update(r['cohort_id'] for r in coverage.possible_rows[base] if section.id in r['group_ids'])
                if base in partitions.exact:
                    affected.update(r['cohort_id'] for r in partitions.exact[base] if section.id in r['group_ids'])
                family = section.parallel_group_id or section.id
                cancelled_groups[base, family, change['original_period']].add(section.id)
                token = f'{base}:{family}:{section.id}'
                if token in coverage.cohorts.get(base, []):
                    affected.add(token)
    # A cancelled complete partition removes a lesson from every pupil,
    # even when the surviving day's rows use another declared partition.
    # Partial cancellations never imply unknown cross-partition membership.
    for (base, family, _), groups in cancelled_groups.items():
        counts = partitions.families[base][family]
        if sum(counts.get(group, 0) for group in groups) == sections[base].count:
            affected.update(coverage.cohorts.get(base, []))
    selected_available = Counter(token for tokens in coverage.bundle_cohorts for token in tokens)
    fixed_and_selected = schedule_of(snapshot.fixed + snapshot.surviving)
    from src.services.emergency_attendance import emergency_pupil_rows
    staffing_rows, staffing_errors = emergency_pupil_rows(data, fixed_and_selected, snapshot.day, snapshot.absent_section_ids)
    if staffing_errors:
        raise ValueError("\n".join(staffing_errors))
    unfilled_bases = unfilled_complementary_base_ids(data)
    row_by_key = {(row['cohort_id'], row['day']): row for row in staffing_rows}
    overrides, adjustment_map = {}, {}

    def apply(rule, token, day, available, name, reason):
        key = (rule.id, token, day)
        effective = min(overrides.get(key, rule.min_daily_periods), available)
        overrides[key] = effective
        if effective >= rule.min_daily_periods:
            return
        item = adjustment_map.setdefault(key, dict(
            rule_id=rule.id, cohort_id=token, name=name, day=day,
            configured_minimum=rule.min_daily_periods,
            effective_minimum=effective, available_lessons=available, reasons=[]))
        item['effective_minimum'] = min(item['effective_minimum'], effective)
        item['available_lessons'] = min(item['available_lessons'], available)
        if reason not in item['reasons']:
            item['reasons'].append(reason)

    for rule in active_constraints(data):
        if rule.constraint_type.value != 'school_early_finish' or not rule.min_daily_periods:
            continue
        for tokens in coverage.cohorts.values():
            for token in tokens:
                if token in affected:
                    row = row_by_key.get((token, snapshot.day))
                    name = row['name'] if row else sections.get(token.rsplit(':', 1)[-1], sections[token.split(':')[0]]).name
                    apply(rule, token, snapshot.day, selected_available[token], name, 'cancelled_lessons')
        for row in staffing_rows:
            if row['section_id'] in unfilled_bases and not row['uncertain']:
                apply(rule, row['cohort_id'], row['day'], len(row['periods']), row['name'],
                      'unfilled_complementary_staffing')
    adjustments = sorted(adjustment_map.values(), key=lambda row: (row['day'], row['name'], row['cohort_id']))
    return overrides, adjustments
