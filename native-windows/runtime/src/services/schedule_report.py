"""Read-only reports: selected timetable facts, active-rule audits and limitations."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from src.services.assignment_audit import build_assignment_audit
from src.services.editable_schedule_rules import active_constraints
from src.services.report_rule_evidence import audit_rule_evidence, value
from src.services.staffing_deficits import staffing_deficits
from src.services.teacher_schedule_report import build_teacher_reports, objective_context, report_basis
from src.solvers.common import assignment_shadow_ids


_GAP_RULE_TYPES = {'teacher_no_gaps', 'teacher_max_gaps', 'teacher_desired_gaps', 'max_gaps_per_week'}


def report_input_manager(path='school_data.json'):
    """Load one validated snapshot without StateManager migrations/mirror writes."""
    from src.data_models import SchoolScheduleInput
    from src.services.input_validator import validate_school_input, validation_issue_counts
    from src.services.school_data_store import validate
    source = Path(path)
    data = SchoolScheduleInput.model_validate(validate(source.read_bytes())) if source.exists() else SchoolScheduleInput()

    def counts(input_data=None):
        return validation_issue_counts(validate_school_input(input_data or data))

    return SimpleNamespace(data=data, get_validation_issue_counts=counts)


def _teacher_working_periods(data: Any) -> dict[str, dict[str, set[int]]]:
    working = defaultdict(lambda: defaultdict(set))
    for entry in data.base_schedule.entries():
        for teacher_id in {entry.teacher_id, entry.co_teacher_id} - {None, ''}:
            working[teacher_id][value(entry.slot.day)].add(int(entry.slot.period))
    return working


def compute_teacher_gaps(data: Any) -> dict[str, dict[str, Any]]:
    working = _teacher_working_periods(data)
    result = {}
    for teacher_id in dict.fromkeys([teacher.id for teacher in data.teachers] + list(working)):
        by_day = working[teacher_id]
        per_day = {day: max(periods)-min(periods)+1-len(periods) for day, periods in by_day.items() if periods}
        result[teacher_id] = dict(total_gaps=sum(per_day.values()), per_day=per_day,
                                  total_hours=sum(len(p) for p in by_day.values()), days_present=len(per_day))
    return result


def build_constraint_analysis(data: Any, gaps, unscheduled, evidence=None):
    evidence = audit_rule_evidence(data, data.base_schedule) if evidence is None else evidence
    satisfied, violations, unevaluated = [], [], []
    keys = ['constraint_id', 'constraint_type', 'scope', 'target_id', 'target', 'label', 'weight', 'is_hard', 'detail', 'days']
    for row in evidence:
        item = {key: row[key] for key in keys}
        if row['status'] == 'not_evaluated':
            unevaluated.append(dict(item, message=row['message']))
        elif row['status'] == 'satisfied':
            satisfied.append(item)
        else:
            violations.append(dict(item, violation_count=row['violation_units'],
                                   severity='error' if row['is_hard'] else 'warning',
                                   message=f"{row['label']} · {row['target']}: {row['message']}"))
    real_violations = len(violations)
    if unscheduled:
        missing = sum(row['missing_hours'] for row in unscheduled)
        violations.append(dict(constraint_id='assignment_coverage', constraint_type='assignment_coverage', scope='global',
                               target_id='', target='Κάλυψη αναθέσεων', label='Πλήρης κάλυψη αναθέσεων', weight=100,
                               is_hard=bool(data.solver_rules.enforce_assignment_coverage), violation_count=missing,
                               severity='warning', message=f'Δεν τοποθετήθηκαν {missing} ώρες καταχωρισμένων αναθέσεων.'))
    violations.sort(key=lambda row: (not row['is_hard'], -row['weight'], -row['violation_count']))
    satisfied.sort(key=lambda row: (not row['is_hard'], -row['weight']))
    constraints = active_constraints(data)
    return dict(summary=dict(constraint_count=len(constraints), total_constraints=len(constraints),
                             hard_count=sum(c.is_hard for c in constraints), soft_count=sum(not c.is_hard for c in constraints),
                             disabled_count=len(data.constraints)-len(constraints), unevaluated_count=len(unevaluated),
                             violation_count=len(violations), constraint_violation_count=real_violations,
                             satisfied_count=len(satisfied), hard_violation_count=sum(row['is_hard'] for row in violations),
                             high_weight_violation_count=sum(row['weight'] >= 50 for row in violations)),
                satisfied=satisfied, violations=violations, unevaluated=unevaluated,
                weight_suggestions=[])


def build_schedule_report(data: Any, schedule=None) -> dict[str, Any]:
    # Use the core report model: legacy assignment synchronization reconstructs
    # identities from requirements and must never replace observed entry facts.
    from src.domain.requests import SchoolScheduleInput as ReportInput
    data = data.model_copy(deep=True)
    if schedule is not None:
        data.base_schedule = schedule.model_copy(deep=True)
    data = ReportInput.model_validate({key: getattr(data, key) for key in ReportInput.model_fields})
    gaps = compute_teacher_gaps(data)
    names = {teacher.id: teacher.name or "Εκπαιδευτικός χωρίς όνομα" for teacher in data.teachers}
    per_teacher = [dict(teacher_id=tid, teacher_name=names.get(tid, "Εκπαιδευτικός που λείπει"), **info) for tid, info in gaps.items()]
    per_teacher.sort(key=lambda row: (-row['total_gaps'], row['teacher_name']))
    total_gaps = sum(row['total_gaps'] for row in per_teacher)
    average = round(total_gaps / len(per_teacher), 2) if per_teacher else 0.0
    above_average = [dict(teacher_id=row['teacher_id'], teacher_name=row['teacher_name'], total_gaps=row['total_gaps'],
                          reasons=[f"Παρατηρούνται {row['total_gaps']} εσωτερικά κενά έναντι μέσου όρου {average:.2f}.",
                                   'Η διαφορά είναι παρατήρηση του προγράμματος. Δεν έχει αποδειχθεί αιτία ή αναπόφευκτο ελάχιστο.'])
                     for row in per_teacher if row['total_gaps'] > average]
    entries_by_req = data.base_schedule.entries_by_assignment()
    subjects = {subject.id: subject.name for subject in data.subjects}
    section_names = {section.id: section.name for section in data.sections}
    shadow = assignment_shadow_ids(data)
    unscheduled = []
    for req in data.teaching_requirements:
        if req.id in shadow:
            continue
        missing = int(req.hours_per_week) - len(entries_by_req.get(req.id, []))
        if missing > 0:
            unscheduled.append(dict(requirement_id=req.id, teacher=names.get(req.teacher_id, "Εκπαιδευτικός που λείπει"),
                                    subject=subjects.get(req.subject_id, "Μάθημα που λείπει"), section=section_names.get(req.section_id, "Τμήμα που λείπει"),
                                    missing_hours=missing))
    unscheduled.sort(key=lambda row: -row['missing_hours'])
    evidence = audit_rule_evidence(data, data.base_schedule)
    gap_violations = [dict(teacher=names.get(row['target_id'], 'Εκπαιδευτικός που λείπει'), rule=row['label'],
                           actual_gaps=gaps.get(row['target_id'], {}).get('total_gaps', 0), is_hard=row['is_hard'])
                      for row in evidence if row['constraint_type'] in _GAP_RULE_TYPES and row['status'] == 'violated']
    staffing = staffing_deficits(data)
    from src.services.schedule_difficulties import difficulty_entities
    entities=difficulty_entities(data,data.base_schedule,gaps,unscheduled,evidence)
    from src.services.display_names import display_report
    return display_report(data, dict(staffing_deficits=staffing, general=dict(schedule_entry_count=len(data.base_schedule.entries()),
                teacher_count=len(per_teacher), section_count=len(data.sections), requirement_count=len(data.teaching_requirements)),
                gaps=dict(average_per_teacher=average, total=total_gaps, max=max((r['total_gaps'] for r in per_teacher), default=0), per_teacher=per_teacher),
                fairness=dict(above_average=above_average), difficulties=dict(unscheduled=unscheduled,
                unscheduled_total_hours=sum(row['missing_hours'] for row in unscheduled), gap_rule_violations=gap_violations, entities=entities),
                assignment_audit=build_assignment_audit(data), constraint_analysis=build_constraint_analysis(data, gaps, unscheduled, evidence),
                report_basis=report_basis(data, data.base_schedule), objectives=objective_context(data),
                subject_distribution=_distribution_report(data),
                teacher_reports=build_teacher_reports(data, data.base_schedule, evidence, staffing)))


def _distribution_report(data):
    from src.services.subject_distribution import audit_subject_distribution, POLICY_VERSION
    try:
        return {"policy_version": POLICY_VERSION, "rows": audit_subject_distribution(data, data.base_schedule), "errors": []}
    except ValueError as exc:
        return {"policy_version": POLICY_VERSION, "rows": [], "errors": str(exc).splitlines()}
