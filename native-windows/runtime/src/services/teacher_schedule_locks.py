"""Whole-teacher locks freeze actual occurrence facts, including co-teaching."""
from collections import Counter
import json
from src.services.emergency_occurrences import participants
from src.solvers.common import assignment_shadow_ids


def locked_teacher_entries(data,schedule,teacher_ids):
    if not isinstance(teacher_ids,list) or any(not isinstance(t,str) for t in teacher_ids):
        raise ValueError("Το κλείδωμα χρειάζεται λίστα πραγματικών ID εκπαιδευτικών.")
    ids=set(teacher_ids)
    missing=ids-{t.id for t in data.teachers}
    if missing:raise ValueError("Άγνωστοι εκπαιδευτικοί για κλείδωμα: "+", ".join(sorted(missing)))
    if ids:
        counts=Counter(e.assignment_id for e in schedule.entries())
        shadow=assignment_shadow_ids(data)
        expected={r.id:int(r.hours_per_week) for r in data.teaching_requirements if r.id not in shadow}
        if any(counts[rid]!=hours for rid,hours in expected.items()) or set(counts)-set(expected):
            raise ValueError("Το κλείδωμα ολόκληρων εκπαιδευτικών απαιτεί πλήρες εβδομαδιαίο πρόγραμμα όλων των αναθέσεων.")
        inactive=[tid for tid in ids if not any(tid in participants(e) for e in schedule.entries())]
        if inactive:raise ValueError("Οι επιλεγμένοι εκπαιδευτικοί δεν έχουν διδασκαλίες στο πρόγραμμα: "+", ".join(sorted(inactive)))
    return [e.model_copy(deep=True) for e in schedule.entries() if ids.intersection(participants(e))]


def lock_errors(before,after,teacher_ids):
    def facts(schedule,tid):
        return sorted(e.model_dump_json() for e in schedule.entries() if tid in participants(e))
    return ["Η πρόταση άλλαξε κλειδωμένο πρόγραμμα εκπαιδευτικού "+tid+"." for tid in teacher_ids if facts(before,tid)!=facts(after,tid)]


def improve_unlocked_payload(raw):
    from src.services.schedule_report import report_input_manager
    from src.services.schedule_editor_optimizer import optimize_editor_payload
    try:
        payload=json.loads(raw or "{}") if isinstance(raw,str) else raw
        data=report_input_manager().data
        ids=payload.get("locked_teacher_ids",[])
        if not ids:raise ValueError("Επίλεξε τουλάχιστον έναν καθηγητή για κλείδωμα.")
        request=dict(source_data=data.model_dump(mode="json"),source_kind="base",edit_scope="week",
            schedule=payload.get("schedule") or data.base_schedule.model_dump(mode="json"),
            moves=[],locked_teacher_ids=ids,save=False)
        response=optimize_editor_payload(request)
        if response.get("status")=="ok":
            from src.services.constraint_weight_recommendations import origin_digest
            response.update(locked_teacher_ids=ids,origin_digest=origin_digest(data),lock_reference_schedule=request['schedule'])
            response["candidate"]={key:response[key] for key in ('base_schedule','locked_teacher_ids','origin_digest','lock_reference_schedule')}
        return response
    except (ValueError,TypeError) as exc:return dict(status="error",saved=False,errors=[str(exc)])
