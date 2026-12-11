"""Pure weekly subject policy shared by CP-SAT, incumbent checks and reports.

The legacy solver flag keeps its stored identity and disabled state. Its active
scope now covers all weekly hours, aggregated along declared pupil paths.
Explicit saved subject_spread rules remain independent hard/soft decisions.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from urllib.parse import quote

from src.services.editable_schedule_rules import active_constraints
from src.solvers.common import assignment_shadow_ids

POLICY_VERSION = 1
POLICY_KEY = "weekly_subject_distribution"
SOLVER_FLAG = "enforce_different_days_for_short_subjects"


@dataclass(frozen=True)
class DistributionTarget:
    id: str
    section_id: str
    group_id: str | None
    subject_id: str
    requirement_ids: tuple[str, ...]
    weekly_hours: int
    label: str


def distribution_targets(data, subject_id=None):
    """Aggregate teacher-split requirements without combining parallel pupils.

    Each declared subgroup path includes the base class's shared lessons.
    Groups spanning base classes have a separate path for each base. Unknown
    intersections across partial families of the same subject are rejected.
    """
    shadow = assignment_shadow_ids(data)
    reqs = [r for r in data.teaching_requirements if r.id not in shadow
            and (subject_id is None or r.subject_id == subject_id)]
    sections = {s.id: s for s in data.sections}
    subjects = {s.id: s.name for s in data.subjects}
    by_section = defaultdict(list)
    for req in reqs:
        by_section[req.section_id].append(req)
    contexts = []
    for base in data.sections:
        if base.is_teaching_group:
            continue
        shared = list(by_section[base.id])
        partial = []
        for group in data.sections:
            if not group.is_teaching_group or base.id not in group.member_section_ids:
                continue
            amount = group.member_student_counts.get(base.id)
            if amount is None and len(group.member_section_ids) == 1:
                amount = group.count
            if amount == 0:
                continue
            if amount is None and by_section[group.id]:
                raise ValueError(f"Κατανομή μαθημάτων: η ομάδα {group.name} χρειάζεται πλήθος μαθητών από το {base.name}.")
            if amount == base.count:
                shared.extend(by_section[group.id])
            else:
                partial.append(group)
        families = defaultdict(set)
        for group in partial:
            for req in by_section[group.id]:
                families[req.subject_id].add(group.parallel_group_id or group.id)
        for sid, values in families.items():
            if len(values) > 1:
                raise ValueError(f"Κατανομή μαθημάτων: {base.name} · {subjects.get(sid, sid)} — "
                                 "χρειάζεται αντιστοίχιση μαθητών μεταξύ διαφορετικών μερικών ομάδων.")
        contexts.append((base.id, None, base.name, shared))
        for group in partial:
            contexts.append((base.id, group.id, f"{base.name} / {group.name}", shared + by_section[group.id]))
    # Standalone/legacy teaching sections retain their actual assignment identity.
    for group in data.sections:
        if group.is_teaching_group and not group.member_section_ids:
            contexts.append((group.id, group.id, group.name, by_section[group.id]))
    targets = []
    seen = set()
    for base, gid, name, rows in contexts:
        grouped = defaultdict(dict)
        for req in rows:
            grouped[req.subject_id][req.id] = req
        for sid, matching in sorted(grouped.items()):
            ids = tuple(sorted(matching))
            key = (base, sid, ids)
            if key in seen:
                continue
            seen.add(key)
            identity = ":".join(quote(v, safe="") for v in [base, gid or "", sid])
            targets.append(DistributionTarget(identity, base, gid, sid, ids,
                sum(int(r.hours_per_week) for r in matching.values()), f"{name} · {subjects.get(sid, sid)}"))
    return targets


def matching_block_rules(data, req):
    return [c for c in active_constraints(data)
            if c.constraint_type.value == "teacher_consecutive_subject" and c.is_hard
            and c.min_consecutive_periods and c.teacher_id == req.teacher_id
            and (not c.subject_id or c.subject_id == req.subject_id)
            and (not c.section_id or c.section_id == req.section_id)]


def distribution_plan(data, target, *, explicit_rule=None):
    days = [d.value for d in data.schedule_frame.days]
    hours = target.weekly_hours
    cap = max(1, -(-hours // max(1, len(days))))
    reqs = {r.id: r for r in data.teaching_requirements}
    blocks = {rid: matching_block_rules(data, reqs[rid]) if explicit_rule is None else []
              for rid in target.requirement_ids}
    day_caps = {d: max([cap] + [c.min_consecutive_periods for rules in blocks.values()
                               for c in rules if c.day is None or c.day.value == d]) for d in days}
    # An explicit minimum block permits repetitions only for its actual target.
    # No block count is invented: the existing consecutive rule still requires
    # at least one such block, and checks same-day continuity independently.
    minimum = min(hours, len(days)) if not any(blocks.values()) else -(-hours // max(day_caps.values(), default=cap))
    rule_id = explicit_rule.id if explicit_rule else f"{POLICY_KEY}:{target.id}"
    return dict(policy_version=POLICY_VERSION, policy_key=POLICY_KEY, rule_id=rule_id,
        constraint_type="subject_spread", source="constraint" if explicit_rule else "solver_rule",
        solver_flag=SOLVER_FLAG, target_id=target.id, section_id=target.section_id, group_id=target.group_id,
        subject_id=target.subject_id, requirement_ids=list(target.requirement_ids),
        label=target.label, weekly_hours=hours, daily_cap=cap, daily_caps=day_caps,
        minimum_days=minimum, minimum_days_enforced=bool(data.solver_rules.enforce_assignment_coverage),
        block_rule_ids=sorted({c.id for values in blocks.values() for c in values}),
        block_rules=blocks, is_hard=explicit_rule.is_hard if explicit_rule else True,
        weight=explicit_rule.weight if explicit_rule else 0)


def distribution_plans(data, *, explicit_rule=None, emergency_overrides=None):
    if explicit_rule is None and not getattr(data.solver_rules, SOLVER_FLAG):
        return []
    if explicit_rule is not None and not explicit_rule.is_enabled:
        return []
    plans = [distribution_plan(data, target, explicit_rule=explicit_rule)
             for target in distribution_targets(data, explicit_rule.subject_id if explicit_rule else None)]
    for plan in plans:
        override = (emergency_overrides or {}).get((plan["rule_id"], plan["target_id"]))
        if override:
            plan.update(override)
    return plans


def audit_subject_distribution(data, schedule, *, explicit_rule=None, check_minimum=True, emergency_overrides=None):
    """Versioned report rows over actual entries; does not mutate school data."""
    reqs = {r.id: r for r in data.teaching_requirements}
    actual = defaultdict(Counter)
    for entry in schedule.entries():
        actual[entry.assignment_id][entry.slot.day.value] += 1
    rows = []
    for plan in distribution_plans(data, explicit_rule=explicit_rule, emergency_overrides=emergency_overrides):
        blocks = plan.pop("block_rules")
        loads = {d: 0 if d in plan.get("excluded_days", []) else sum(actual[rid][d] for rid in plan["requirement_ids"])
                 for d in plan["daily_caps"]}
        excess = 0
        bad_days = []
        for day, load in loads.items():
            # Non-requested assignments cannot borrow another teacher's exception.
            ordinary = 0 if day in plan.get("excluded_days", []) else sum(actual[rid][day] for rid in plan["requirement_ids"]
                if not any(c.day is None or c.day.value == day for c in blocks[rid]))
            ordinary_cap = plan.get("ordinary_daily_caps", {}).get(day, plan["daily_cap"])
            amount = max(0, load-plan["daily_caps"][day], ordinary-ordinary_cap)
            excess += amount
            if amount:
                bad_days.append(day)
        used = sum(v > 0 for v in loads.values())
        missing = max(0, plan["minimum_days"]-used) if check_minimum and plan["minimum_days_enforced"] else 0
        units = excess + missing
        rows.append(dict(plan, teacher_ids=sorted({tid for rid in plan["requirement_ids"]
            for tid in [reqs[rid].teacher_id, reqs[rid].co_teacher_id] if tid}),
            daily_loads=loads, used_days=used, excess_periods=excess, missing_days=missing,
            violation_units=units, weighted_penalty=plan["weight"]*units, days=bad_days,
            status="violated" if units else "inherited_deviation" if plan.get("emergency_baseline") else "satisfied"))
    return rows


def distribution_errors(data, schedule, *, check_minimum=True, emergency_overrides=None):
    try:
        rows = audit_subject_distribution(data, schedule, check_minimum=check_minimum, emergency_overrides=emergency_overrides)
    except ValueError as exc:
        return str(exc).splitlines()
    return [f"Υποχρεωτική κατανομή μαθημάτων: {r['label']} — "
            + ("νέα ή χειρότερη απόκλιση από την αρχική εβδομάδα· " if r.get("emergency_baseline") else "")
            + f"{r['used_days']}/{r['minimum_days']} ημέρες, "
            f"{r['excess_periods']} ώρες πάνω από το ημερήσιο όριο. "
            "Η διαθεσιμότητα και οι κλειδωμένες θέσεις δεν χαλαρώνουν αυτόματα τον κανόνα."
            for r in rows if r["violation_units"]]
