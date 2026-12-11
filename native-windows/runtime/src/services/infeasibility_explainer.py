"""Εξήγηση αδυναμίας λύσης: ποιες ομάδες περιορισμών «φταίνε».

Όταν ο CP-SAT αποδείξει INFEASIBLE, ξανατρέχουμε σύντομα probes με μία ομάδα
περιορισμών χαλαρωμένη κάθε φορά. Αν ένα probe βγάλει λύση, η ομάδα που
αφαιρέθηκε συμμετέχει σίγουρα στη σύγκρουση. Πλήρως τοπικό και bounded:
περιορισμένος αριθμός probes με μικρό χρονικό όριο το καθένα.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Optional

from src.data_models import SchoolScheduleInput


_GLOBAL_RULE_PROBES: list[tuple[str, str]] = [
    ("enforce_teacher_daily_presence", "ο κανόνας «κάθε εκπαιδευτικός να έρχεται κάθε μέρα»"),
    ("enforce_different_days_for_short_subjects", "ο υποχρεωτικός κανόνας «κατανομή όλων των μαθημάτων στην εβδομάδα»"),
    ("avoid_student_gaps", "ο κανόνας «χωρίς κενά για τα τμήματα»"),
    ("enforce_max_continuous", "ο κανόνας «μέγιστες συνεχόμενες ώρες»"),
]


def _constraint_group_key(constraint: Any) -> tuple[str, str, str]:
    scope = getattr(getattr(constraint, "scope", None), "value", str(getattr(constraint, "scope", "")))
    type_value = getattr(getattr(constraint, "constraint_type", None), "value", str(getattr(constraint, "constraint_type", "")))
    target = (
        getattr(constraint, "teacher_id", None)
        or getattr(constraint, "subject_id", None)
        or getattr(constraint, "section_id", None)
        or getattr(constraint, "room_id", None)
        or ""
    )
    return (str(scope), str(type_value), str(target))


def _group_label(group_key: tuple[str, str, str], data: SchoolScheduleInput) -> str:
    scope, type_value, target = group_key
    name = target
    if scope == "teacher":
        match = next((teacher for teacher in data.teachers if teacher.id == target), None)
        name = match.name if match else target
    elif scope == "subject":
        match = next((subject for subject in data.subjects if subject.id == target), None)
        name = match.name if match else target
    elif scope == "section":
        match = next((section for section in data.sections if section.id == target), None)
        name = match.name if match else target
    elif scope == "room":
        match = next((room for room in data.rooms if room.id == target), None)
        name = match.name if match else target
    scope_labels = {
        "teacher": "εκπαιδευτικό",
        "subject": "μάθημα",
        "section": "τμήμα",
        "room": "αίθουσα",
        "global": "όλο το σχολείο",
    }
    return f"οι περιορισμοί «{type_value}» για {scope_labels.get(scope, scope)} {name}".strip()


def _quick_solve_is_feasible(data: SchoolScheduleInput, probe_time_seconds: float, replanning_request=None) -> Optional[bool]:
    try:
        from src.solvers import HAS_ORTOOLS
        from src.solvers.ortools_adapter import ORToolsSolverAdapter

        if not HAS_ORTOOLS:
            return None
        data = data.model_copy(deep=True)
        data.solver_rules.solver_workers = 1
        result = ORToolsSolverAdapter().solve(payload=data, max_time_seconds=probe_time_seconds, replanning_request=replanning_request)
        if result.status == "INFEASIBLE":
            return False
        return True if result.feasible else None
    except Exception:
        return None


def explain_infeasibility(
    input_data: SchoolScheduleInput,
    *,
    probe_time_seconds: float = 6.0,
    max_probes: int = 10,
    max_findings: int = 3,
    replanning_request=None,
    locked_teacher_ids=None,
) -> list[str]:
    """Επιστρέφει ελληνικά μηνύματα για το ποιες χαλαρώσεις ξεμπλοκάρουν το πρόγραμμα."""
    from src.solvers.pupil_constraints import pupil_weekly_capacity_errors
    try:
        pupil_shortfalls = pupil_weekly_capacity_errors(input_data)
    except ValueError as exc:
        return str(exc).splitlines()
    if pupil_shortfalls:
        return pupil_shortfalls
    findings: list[str] = []
    probes_used = 0
    def probe(data, request=replanning_request):
        return (_quick_solve_is_feasible(data,probe_time_seconds,request) if request is not None
                else _quick_solve_is_feasible(data,probe_time_seconds))
    if replanning_request is not None and locked_teacher_ids:
        from src.services.emergency_occurrences import participants
        names={t.id:t.name for t in input_data.teachers}
        for tid in sorted(set(locked_teacher_ids)):
            if probes_used>=max_probes or len(findings)>=max_findings:break
            remaining=set(locked_teacher_ids)-{tid}
            request=replanning_request.model_copy(deep=True)
            request.locked_entries=[e for e in request.locked_entries if tid not in participants(e) or remaining.intersection(participants(e))]
            probes_used+=1
            if probe(input_data,request):
                entries=[e for e in replanning_request.locked_entries if tid in participants(e)]
                places=', '.join(f'{e.assignment_id}: {e.slot.day.value} {e.slot.period}η' for e in entries)
                findings.append(f'Διαγνωστική δοκιμή: με ξεκλείδωμα του {names.get(tid,tid)} ({tid}), βρέθηκε εφικτό πρόγραμμα με όλους τους αυστηρούς κανόνες. Κλειδωμένες θέσεις: {places}. Δεν εφαρμόστηκε ξεκλείδωμα.')

    hard_groups: dict[tuple[str, str, str], list[Any]] = defaultdict(list)
    for constraint in input_data.constraints:
        if constraint.is_enabled and bool(getattr(constraint, "is_hard", True)):
            hard_groups[_constraint_group_key(constraint)].append(constraint)

    # Πρώτα οι ομάδες hard constraints του χρήστη: πιο πιθανός και πιο
    # διορθώσιμος ένοχος από τους global κανόνες.
    for group_key, group_constraints in sorted(hard_groups.items(), key=lambda item: -len(item[1])):
        if probes_used >= max_probes or len(findings) >= max_findings:
            break
        relaxed = input_data.model_copy(deep=True)
        removed_ids = {constraint.id for constraint in group_constraints}
        relaxed.constraints = [c for c in relaxed.constraints if c.id not in removed_ids]
        relaxed.sync_legacy_from_core()
        relaxed.sync_core_from_legacy()
        probes_used += 1
        feasible = probe(relaxed)
        if feasible:
            label = _group_label(group_key, input_data)
            from src.services.report_rule_evidence import rule_detail
            names={r.id:r.name for rows in (input_data.teachers,input_data.sections,input_data.subjects,input_data.rooms) for r in rows}
            details=[]
            for rule in group_constraints:
                targets=[names.get(i,i) for field in ['teacher_ids','subject_ids','section_ids'] for i in getattr(rule,field,[])]
                details.append(rule.id+' · '+rule_detail(rule)+(' · '+', '.join(targets) if targets else ''))
            findings.append(
                f"Σε διαγνωστική δοκιμή χωρίς {label} ({'; '.join(details)}), βρέθηκε εφικτό πρόγραμμα. Η ομάδα συμμετέχει στη σύγκρουση· δεν αποδείχθηκε ότι κάθε κανόνας της είναι απαραίτητο να χαλαρώσει. Οι αποθηκευμένοι κανόνες δεν άλλαξαν."
            )

    # Μετά οι global κανόνες solver.
    for rule_field, rule_label in _GLOBAL_RULE_PROBES:
        if probes_used >= max_probes or len(findings) >= max_findings:
            break
        if not bool(getattr(input_data.solver_rules, rule_field, False)):
            continue
        relaxed = input_data.model_copy(deep=True)
        setattr(relaxed.solver_rules, rule_field, False)
        relaxed.sync_legacy_from_core()
        relaxed.sync_core_from_legacy()
        probes_used += 1
        feasible = probe(relaxed)
        if feasible:
            findings.append(f"Αν απενεργοποιήσεις {rule_label}, βγαίνει εφικτό πρόγραμμα.")

    if findings:
        return ["Ανάλυση αδυναμίας λύσης (τοπικά probes):", *findings]
    if probes_used:
        return [
            "Ανάλυση αδυναμίας λύσης: καμία μεμονωμένη ομάδα περιορισμών δεν αρκεί για να ξεμπλοκάρει το πρόγραμμα. "
            "Πιθανό δομικό πρόβλημα χωρητικότητας (ώρες ανά τμήμα/εκπαιδευτικό σε σχέση με το πλέγμα) ή συνδυασμός πολλών περιορισμών μαζί."
        ]
    return []
