"""Read-only comparison of observed occurrences and frozen archive names."""
from collections import defaultdict
import json
from src.data_models import SchoolScheduleInput, WeeklySchedule
from src.services.emergency_occurrences import participants
from src.services.schedule_archive import read_archive_payload, resolve_archive_path
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement


def _facts(e):
    return (e.assignment_id,e.slot.day.value,e.slot.period,e.teacher_id,e.co_teacher_id or "",e.subject_id,e.section_id,e.room_id or "")


def _display(data,e):
    names={r.id:r.name for rows in (data.teachers,data.subjects,data.sections,data.rooms) for r in rows}
    return dict(assignment_id=e.assignment_id,day=e.slot.day.value,period=e.slot.period,
        teacher_id=e.teacher_id,co_teacher_id=e.co_teacher_id,subject_id=e.subject_id,section_id=e.section_id,room_id=e.room_id,
        teacher=names.get(e.teacher_id,e.teacher_id),co_teacher=names.get(e.co_teacher_id,""),
        subject=names.get(e.subject_id,e.subject_id),section=names.get(e.section_id,e.section_id),room=names.get(e.room_id,e.room_id or ""))


def compare_schedules(before_data,before,after_data,after,teacher_id=None,section_id=None):
    left,right=defaultdict(list),defaultdict(list)
    for e in before.entries():left[e.assignment_id].append(e)
    for e in after.entries():right[e.assignment_id].append(e)
    changes=[];unchanged=0
    day_order={d:i for i,d in enumerate(["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"])}
    def matches(data,e):
        if e is None:return False
        if teacher_id and teacher_id not in participants(e):return False
        if section_id:
            req=next((r for r in data.teaching_requirements if r.id==e.assignment_id),None)
            ids={e.section_id}
            if req:ids.update(occupied_section_ids_for_requirement(req,build_sections_by_id(data.sections)))
            if section_id not in ids:return False
        return True
    def add(old,new):
        if not(matches(before_data,old) or matches(after_data,new)):return
        changes.append(dict(id=str(len(changes)),kind="changed" if old and new else "removed" if old else "added",
            before=_display(before_data,old) if old else None,after=_display(after_data,new) if new else None))
    for rid in sorted(set(left)|set(right)):
        old=sorted(left[rid],key=_facts);new=sorted(right[rid],key=_facts)
        for e in old[:]:
            index=next((i for i,n in enumerate(new) if _facts(n)==_facts(e)),None)
            if index is not None:
                old.remove(e);new.pop(index);unchanged+=int(matches(before_data,e))
        # No persistent IDs for separate occurrences of one weekly assignment.
        while old and new:
            def cost(pair):
                a,b=pair
                return (int(a.slot!=b.slot),abs(day_order[a.slot.day.value]-day_order[b.slot.day.value]),
                        abs(a.slot.period-b.slot.period),_facts(a),_facts(b))
            a,b=min(((a,b) for a in old for b in new),key=cost)
            add(a,b);old.remove(a);new.remove(b)
        for e in old:add(e,None)
        for e in new:add(None,e)
    def choices(key):
        rows={r.id:dict(id=r.id,name=r.name) for data in (before_data,after_data) for r in getattr(data,key)}
        return sorted(rows.values(),key=lambda r:(r['name'],r['id']))
    return dict(changes=changes,unchanged_count=unchanged,teacher_choices=choices('teachers'),section_choices=choices('sections'),
        summary={kind:sum(c["kind"]==kind for c in changes) for kind in ("changed","added","removed")},
        pairing_note="Οι εμφανίσεις ίδιας ανάθεσης αντιστοιχίζονται πρώτα στην ίδια θέση και μετά στην πλησιέστερη. Δεν διαθέτουν χωριστό μόνιμο ID.")


def _source(data,descriptor):
    if not isinstance(descriptor,dict):raise ValueError("Επίλεξε πηγή για κάθε πρόγραμμα.")
    if descriptor.get("source")=="base":return data,data.base_schedule,"Τρέχον πρόγραμμα"
    if descriptor.get("source")=="archive":
        archive=read_archive_payload(resolve_archive_path(descriptor.get("path","")))
        if archive.get("kind")!="base":raise ValueError("Η σύγκριση δέχεται εβδομαδιαία προγράμματα.")
        frozen=SchoolScheduleInput.model_validate(archive["school_data"])
        return frozen,WeeklySchedule.model_validate(archive["schedule"]),archive["metadata"].get("saved_at","")
    if descriptor.get("source")=="schedule":return data,WeeklySchedule.model_validate(descriptor["schedule"]),descriptor.get("label","Πρόγραμμα")
    raise ValueError("Άγνωστη πηγή προγράμματος.")


def comparison_payload(raw,manager=None):
    from src.services.schedule_report import report_input_manager
    try:
        payload=json.loads(raw or "{}") if isinstance(raw,str) else raw
        manager=manager or report_input_manager()
        left,before,before_label=_source(manager.data,payload.get("before"))
        right,after,after_label=_source(manager.data,payload.get("after"))
        result=compare_schedules(left,before,right,after,payload.get("teacher_id"),payload.get("section_id"))
        return dict(status="ok",saved=False,before_label=before_label,after_label=after_label,**result)
    except (ValueError,KeyError,OSError) as exc:return dict(status="error",saved=False,errors=[str(exc)])
