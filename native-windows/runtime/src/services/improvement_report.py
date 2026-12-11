"""Human-readable request receipts, derived from candidate data, never model claims."""
from src.services.constraint_compliance import evaluate_constraint_compliance
from src.services.external_school_calendar import external_overview


def _names(text, data):
    for collection in (data.teachers, data.subjects, data.sections, data.rooms):
        for item in sorted(collection, key=lambda x: len(x.id), reverse=True):
            text = text.replace(item.id, item.name)
    return text


def plan_description(plan, data):
    lines = []
    for action in plan.get("actions", []):
        kind = action.get("action_type")
        if kind == "set_teacher_workload_target":
            target = action["teacher_workload_target"]
            lines.append(f"{_names(target['teacher_id'], data)}: {target['daily_hours']} ώρες συνολικής διδασκαλίας ανά ημέρα "
                         f"({'υποχρεωτικό' if target['hard'] else 'προτίμηση'}). Το τοπικό ωράριο δεν αλλάζει.")
        elif kind == "create_constraint":
            rule = action["constraint"]
            name = _names(str(rule.get("teacher_id") or rule.get("teacher_name") or ""), data)
            if rule.get("constraint_type") == "teacher_max_period":
                detail = f"λήξη έως {rule.get('max_period')}η ώρα"
                if rule.get("min_days") is not None:
                    detail += f" για τουλάχιστον {rule['min_days']} ημέρα/ες"
            else:
                detail = str(rule.get("description") or "νέος κανόνας βάσει του αιτήματος")
            lines.append(f"{name}: {detail} · " + ("υποχρεωτικό" if rule.get("is_hard") else f"προτίμηση, βάρος {rule.get('weight')}"))
        elif kind == "update_solver_rules":
            lines.append("Προσαρμογή των δηλωμένων στόχων ποιότητας, με διατήρηση των υποχρεωτικών κανόνων και των μαθημάτων.")
    return "\n".join(lines) or "Νέα αναζήτηση βελτίωσης με τους υπάρχοντες κανόνες και τις ίδιες αναθέσεις."


def evaluate_requests(original, candidate, plan):
    results = []
    before = {r.constraint_id: r for r in evaluate_constraint_compliance(candidate, original.base_schedule)}
    after = {r.constraint_id: r for r in evaluate_constraint_compliance(candidate, candidate.base_schedule)}
    original_ids = {c.id for c in original.constraints}
    for rule in candidate.constraints:
        if rule.id in original_ids:
            continue
        a, b = after.get(rule.id), before.get(rule.id)
        label = _names(a.description if a else f"Νέος κανόνας για {getattr(rule, 'teacher_id', '') or 'το πρόγραμμα'}", candidate)
        satisfied = a.percentage >= 100 if a else None
        previous = round(b.percentage, 2) if b else None
        current = round(a.percentage, 2) if a else None
        message = f"{label}: {previous:g}% → {current:g}%" if b and a else f"{label}: δεν υπάρχει διαθέσιμη αυτόματη αξιολόγηση αυτού του κανόνα."
        results.append({"kind": "constraint", "id": rule.id, "message": message,
                        "satisfied": satisfied, "before": previous, "after": current})
    old_totals = {row["teacher_id"]: row for row in external_overview(candidate, schedule=original.base_schedule)["teachers"]}
    new_totals = {row["teacher_id"]: row for row in external_overview(candidate, schedule=candidate.base_schedule)["teachers"]}
    for action in plan.get("actions", []):
        if action.get("action_type") != "set_teacher_workload_target":
            continue
        target = action["teacher_workload_target"]; tid = target["teacher_id"]
        old = old_totals[tid]; new = new_totals[tid]
        b = {r["day"]: r["teaching_hours"] for r in old["days"]}
        a = {r["day"]: r["teaching_hours"] for r in new["days"]}
        complete = new["load_complete"]
        satisfied = all(n == target["daily_hours"] for n in a.values()) if complete else None
        status = "ικανοποιείται" if satisfied else "δεν ικανοποιείται πλήρως" if satisfied is False else "εκκρεμούν άγνωστες εξωτερικές ώρες"
        message = f"{new['teacher_name']} · στόχος {target['daily_hours']} συνολικών ωρών/ημέρα: " + "/".join(map(str,b.values())) + " → " + "/".join(map(str,a.values())) + f" · {status}. Ώρες στο σχολείο μας: {new['local_hours']}, σε άλλα σχολεία: {new['external_hours']}."
        results.append({"kind": "teacher_workload", "teacher_id": tid, "message": message,
                        "satisfied": satisfied, "before": b, "after": a, "load_complete": complete})
    return results


def preference_comparison(data, before_schedule, after_schedule):
    """Report existing supported soft rules, without changing weights or hardness.

    Percentages count satisfied compliance checks; costs use the registered
    weighted violation units. These are different measures, not solver scores.
    """
    from copy import deepcopy
    from src.domain.constraints import unsupported_constraint_guidance
    from src.services.editable_schedule_rules import active_constraints
    from src.services.emergency_rule_audit import audit_registered_rules
    snapshot = deepcopy(data)
    snapshot.sync_legacy_from_core()
    active_ids = {rule.id for rule in active_constraints(snapshot)}
    excluded = []
    rules = []
    for rule in snapshot.constraints:
        if rule.is_hard:
            continue
        reason = 'disabled' if rule.id not in active_ids else unsupported_constraint_guidance(rule)
        if reason:
            excluded.append({'id': rule.id, 'reason': reason})
        else:
            rules.append(rule)
    snapshot.constraints = [rule for rule in active_constraints(snapshot)
                            if unsupported_constraint_guidance(rule) is None]

    def measure(schedule):
        compliance = {row.constraint_id: row for row in evaluate_constraint_compliance(snapshot, schedule)}
        audited = {row['rule_id']: row for row in audit_registered_rules(snapshot, schedule)}
        values = {}
        for rule in rules:
            row = compliance.get(rule.id)
            if row is None:
                continue
            audit = audited.get(rule.id)
            units = audit['violation_units'] if audit else max(0, row.total - row.satisfied)
            values[rule.id] = {'percent': round(row.percentage, 2), 'cost': rule.weight * units,
                               'units': units, 'total': row.total, 'satisfied': row.satisfied,
                               'description': row.description}
        total_units = sum(row['total'] for row in values.values())
        good_units = sum(row['satisfied'] for row in values.values())
        from src.services.solver_continuation import improvement_quality
        quality = improvement_quality(snapshot, schedule)
        rule_cost = sum(row['cost'] for row in values.values())
        return values, {'satisfied': sum(row['percent'] >= 100 for row in values.values()),
                        'total': len(values), 'satisfaction_percent': round(100 * good_units / total_units, 2) if total_units else None,
                        'weighted_cost': quality.get('weighted_preference_cost', rule_cost + quality.get('workload_target_cost', 0)),
                        'rule_weighted_cost': rule_cost, 'teacher_gap_periods': quality['teacher_gap_periods'],
                        'violation_units': sum(row['units'] for row in values.values()),
                        'satisfied_units': good_units, 'evaluated_units': total_units}

    before, before_totals = measure(before_schedule)
    after, after_totals = measure(after_schedule)
    comparisons = []
    for rule in rules:
        if rule.id not in before or rule.id not in after:
            excluded.append({'id': rule.id, 'reason': 'No independent compliance measurement available'})
            continue
        b, a = before[rule.id], after[rule.id]
        comparisons.append({'id': rule.id, 'description': a['description'], 'weight': rule.weight,
                            'before_percent': b['percent'], 'after_percent': a['percent'],
                            'before_cost': b['cost'], 'after_cost': a['cost']})
    return {'before': before_totals, 'after': after_totals, 'rules': comparisons,
            'improved_rule_count': sum(row['after_cost'] < row['before_cost'] for row in comparisons),
            'worsened_rule_count': sum(row['after_cost'] > row['before_cost'] for row in comparisons),
            'unchanged_rule_count': sum(row['after_cost'] == row['before_cost'] for row in comparisons),
            'excluded_rules': excluded, 'measurement': 'supported_soft_rules_registered_units',
            'note': 'Η σταθμισμένη βελτίωση μπορεί να ανταλλάσσει προτιμήσεις· δεν εγγυάται 100% ικανοποίηση.'}


RESULT_FILENAME = 'accepted_improvement_summary.json'


def persist_improvement_result(manager, result):
    """Call after a successful commit. A receipt failure never undoes that commit."""
    from datetime import datetime, timezone
    from pathlib import Path
    from src.services.solver_continuation import input_fingerprint, schedule_fingerprint, _write
    keys = ('improvement_status', 'improved', 'saved', 'schedule_activated', 'message',
            'improvement_report', 'activation_report', 'previous_schedule_archive')
    receipt = {key: result[key] for key in keys if key in result}
    receipt.update(version=1, created_at=datetime.now(timezone.utc).isoformat(),
                   input_fingerprint=input_fingerprint(manager.data, include_runtime=True),
                   schedule_fingerprint=schedule_fingerprint(manager.data.base_schedule))
    _write(Path(manager.file_path).resolve().parent / RESULT_FILENAME, receipt)


def last_improvement_result_payload(*, path='school_data.json', data=None):
    """Read only: do not construct StateManager or repair/migrate profile files."""
    import json
    from pathlib import Path
    from src.data_models import SchoolScheduleInput
    from src.services.solver_continuation import input_fingerprint, schedule_fingerprint
    value = None
    try:
        source = Path(path).resolve()
        current = data if data is not None else SchoolScheduleInput.model_validate_json(source.read_bytes())
        receipt = json.loads((source.parent / RESULT_FILENAME).read_text(encoding='utf-8'))
        if (isinstance(receipt, dict) and receipt.get('version') == 1 and receipt.get('saved') is True
                and receipt.get('schedule_activated') is True
                and receipt.get('input_fingerprint') == input_fingerprint(current, include_runtime=True)
                and receipt.get('schedule_fingerprint') == schedule_fingerprint(current.base_schedule)):
            value = receipt
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return {'status': 'ok', 'saved': False, 'improvement_result': value}
