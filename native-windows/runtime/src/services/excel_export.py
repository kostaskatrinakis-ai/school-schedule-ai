"""Excel export service for all data sections and schedule views."""
from __future__ import annotations

from io import BytesIO
import json
from collections import defaultdict
from typing import Optional

import pandas as pd

from src.data_models import SchoolScheduleInput, WeeklySchedule
from src.services.period_times import export_period_label, period_time_range
from src.services.display_names import name as display_name


def _to_xlsx(df: pd.DataFrame, sheet_name: str = "Sheet1") -> bytes:
    """Convert a DataFrame to xlsx bytes."""
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name=sheet_name, index=False)
        _hide_identity_columns(writer.sheets[sheet_name], df)
    return buffer.getvalue()


def _multi_sheet_xlsx(sheets: dict[str, pd.DataFrame]) -> bytes:
    """Multiple sheets in one xlsx."""
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, df in sheets.items():
            safe_name = name[:31]  # Excel limit
            df.to_excel(writer, sheet_name=safe_name, index=False)
            _hide_identity_columns(writer.sheets[safe_name], df)
    return buffer.getvalue()


def _hide_identity_columns(sheet, df):
    # Import still reads these columns, while the visible workbook uses names.
    from openpyxl.utils import get_column_letter
    technical = {"ID", "Target", "Parallel Group", "member_student_numbers", "sequence_requirement_ids",
                 "Τμήματα Βάσης", "Μαθητές ανά Τμήμα", "Μαθήματα Group"}
    for index, header in enumerate(df.columns, 1):
        if header in technical or str(header).endswith(("_id", "_ids")):
            sheet.column_dimensions[get_column_letter(index)].hidden = True


def export_teachers(data: SchoolScheduleInput) -> bytes:
    rows = []
    for t in data.teachers:
        rows.append({
            "ID": t.id,
            "Όνομα": t.name,
            "Ειδικότητα": getattr(t, "specialty", ""),
            "Email": getattr(t, "email", ""),
        })
    return _to_xlsx(pd.DataFrame(rows), "Καθηγητές")


def export_subjects(data: SchoolScheduleInput) -> bytes:
    rows = []
    for s in data.subjects:
        rows.append({
            "ID": s.id,
            "Όνομα": s.name,
            "Συντομογραφία": getattr(s, "abbreviation", ""),
        })
    return _to_xlsx(pd.DataFrame(rows), "Μαθήματα")


def export_sections(data: SchoolScheduleInput) -> bytes:
    rows = []
    for s in data.sections:
        member_section_ids = list(getattr(s, "member_section_ids", []) or [])
        member_student_counts = dict(getattr(s, "member_student_counts", {}) or {})
        group_subject_ids = list(getattr(s, "group_subject_ids", []) or [])
        rows.append({
            "ID": s.id,
            "Όνομα": getattr(s, "name", "Τμήμα χωρίς όνομα"),
            "Τάξη": getattr(s, "grade", ""),
            "Τμήματα που συμμετέχουν": ", ".join(display_name(data, "sections", identity) for identity in member_section_ids),
            "Κατανομή μαθητών": ", ".join(f"{display_name(data, 'sections', identity)}: {count}" for identity, count in member_student_counts.items()),
            "Μαθήματα ομάδας": ", ".join(display_name(data, "subjects", identity) for identity in group_subject_ids),
            "Υπεύθυνος καθηγητής": next((t.name for t in data.teachers if t.id == s.responsible_teacher_id), ""),
            "Μαθητές": getattr(s, "count", 0),
            "Teaching Group": bool(getattr(s, "is_teaching_group", False)),
            "Τμήματα Βάσης": ", ".join(str(section_id) for section_id in member_section_ids),
            "Μαθητές ανά Τμήμα": ", ".join(
                f"{section_id}:{member_student_counts[section_id]}"
                for section_id in sorted(member_student_counts)
            ),
            "Parallel Group": getattr(s, "parallel_group_id", "") or "",
            "member_student_numbers": json.dumps(s.member_student_numbers, ensure_ascii=False),
            "Μαθήματα Group": ", ".join(str(subject_id) for subject_id in group_subject_ids),
        })
    return _to_xlsx(pd.DataFrame(rows), "Τμήματα")


def export_assignments(data: SchoolScheduleInput) -> bytes:
    rows = []
    teacher_by_id = {t.id: t for t in data.teachers}
    subject_by_id = {s.id: s for s in data.subjects}
    for r in data.teaching_requirements:
        teacher = teacher_by_id.get(r.teacher_id)
        subject = subject_by_id.get(r.subject_id)
        rows.append({
            "ID": r.id,
            "Καθηγητής": teacher.name if teacher else "Εκπαιδευτικός που λείπει",
            "Μάθημα": subject.name if subject else "Μάθημα που λείπει",
            "Τμήμα": display_name(data, "sections", r.section_id),
            "Ώρες/Εβδ": r.hours_per_week,
            "Συνδιδασκαλία": display_name(data, "teachers", r.co_teacher_id),
        })
    return _to_xlsx(pd.DataFrame(rows), "Αναθέσεις")


def export_constraints(data: SchoolScheduleInput) -> bytes:
    rows = []
    for c in data.constraints:
        scope = getattr(getattr(c, "scope", None), "value", "")
        target_id = (
            getattr(c, "teacher_id", None)
            or getattr(c, "subject_id", None)
            or getattr(c, "section_id", None)
            or getattr(c, "room_id", None)
            or ""
        )
        day = getattr(c, "day", None)
        day_val = day.value if hasattr(day, "value") else str(day or "")
        rows.append({
            "ID": c.id,
            "Scope": scope,
            "Target": target_id,
            "Αφορά": next((display_name(data, collection, target_id) for collection in ("teachers", "subjects", "sections", "rooms") if any(item.id == target_id for item in getattr(data, collection))), "Σχολείο"),
            "Τύπος": c.constraint_type.value,
            "Ημέρα": day_val,
            "Περίοδος": getattr(c, "period", ""),
            "Max Period": getattr(c, "max_period", ""),
            "Desired Gaps": getattr(c, "desired_gaps", ""),
            "sequence_requirement_ids": json.dumps(getattr(c, "sequence_requirement_ids", []), ensure_ascii=False),
            "Σειρά μαθημάτων": " → ".join(
                next((subject.name for subject in data.subjects if subject.id == requirement.subject_id), "Μάθημα που λείπει")
                for rid in getattr(c, "sequence_requirement_ids", [])
                for requirement in data.teaching_requirements if requirement.id == rid),
            "is_enabled": c.is_enabled,
            "Hard": c.is_hard,
            "Βάρος": c.weight,
        })
    return _to_xlsx(pd.DataFrame(rows), "Περιορισμοί")


def _build_schedule_entries(data: SchoolScheduleInput, schedule: WeeklySchedule):
    """Build flat list of schedule entries with names."""
    req_by_id = {r.id: r for r in data.teaching_requirements}
    teacher_by_id = {t.id: t for t in data.teachers}
    subject_by_id = {s.id: s for s in data.subjects}

    entries = []
    for sa in schedule.scheduled_assignments:
        req = req_by_id.get(sa.requirement_id)
        if not req:
            continue
        teacher = teacher_by_id.get(req.teacher_id)
        primary_teacher_name = teacher.name if teacher else "Εκπαιδευτικός που λείπει"
        co_teacher_id = getattr(req, "co_teacher_id", None)
        co_teacher = teacher_by_id.get(co_teacher_id) if co_teacher_id else None
        co_teacher_name = display_name(data, "teachers", co_teacher_id)
        teacher_display = (
            f"{primary_teacher_name} + {co_teacher_name}"
            if co_teacher_name
            else primary_teacher_name
        )
        subject = subject_by_id.get(req.subject_id)
        for entry in sa.entries:
            day_val = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
            period = int(entry.slot.period)
            entries.append({
                "Ημέρα": day_val,
                "Ώρα": period,
                "Ωράριο": period_time_range(period),
                "Τμήμα": display_name(data, "sections", req.section_id),
                "Μάθημα": subject.name if subject else "Μάθημα που λείπει",
                "Καθηγητής": primary_teacher_name,
                "Συνδιδασκαλία": co_teacher_name,
                "Καθηγητές": teacher_display,
                "Αίθουσα": display_name(data, "rooms", entry.room_id),
            })
    return entries


def export_schedule_full(data: SchoolScheduleInput, schedule: WeeklySchedule) -> bytes:
    from src.services.schedule_excel_views import export_schedule_views
    return export_schedule_views(data, schedule)


# Every schedule viewing export now includes the same navigation workbook.
# The separate editable export retains its lossless import format.
export_schedule_by_section = export_schedule_full
export_schedule_by_teacher = export_schedule_full
export_schedule_by_day = export_schedule_full


_DAY_LABELS = {
    "Monday": "Δευτέρα",
    "Tuesday": "Τρίτη",
    "Wednesday": "Τετάρτη",
    "Thursday": "Πέμπτη",
    "Friday": "Παρασκευή",
    "Saturday": "Σάββατο",
    "Sunday": "Κυριακή",
}
_SEGMENT_LABELS = {"full": "Όλη η μέρα", "first": "1η βάρδια", "second": "2η βάρδια"}


def export_schedule_editable(data: SchoolScheduleInput, schedule: WeeklySchedule) -> bytes:
    """Επεξεργάσιμη μορφή προγράμματος με στήλη ID (ανάθεσης) για lossless εισαγωγή."""
    req_by_id = {r.id: r for r in data.teaching_requirements}
    teacher_by_id = {t.id: t for t in data.teachers}
    subject_by_id = {s.id: s for s in data.subjects}
    rows = []
    for sa in schedule.scheduled_assignments:
        req = req_by_id.get(sa.requirement_id)
        for entry in sa.entries:
            day_val = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
            teacher = teacher_by_id.get(req.teacher_id) if req else None
            co_teacher_id = entry.co_teacher_id or (getattr(req, "co_teacher_id", None) if req else None)
            co_teacher = teacher_by_id.get(co_teacher_id) if co_teacher_id else None
            subject = subject_by_id.get(req.subject_id) if req else None
            rows.append({
                "ID": sa.requirement_id,
                "Ημέρα": _DAY_LABELS.get(day_val, day_val),
                "Ώρα": int(entry.slot.period),
                "Τμήμα": display_name(data, "sections", req.section_id) if req else "Τμήμα που λείπει",
                "Μάθημα": subject.name if subject else "Μάθημα που λείπει",
                "Καθηγητής": teacher.name if teacher else "Εκπαιδευτικός που λείπει",
                "Συνδιδασκαλία": display_name(data, "teachers", co_teacher_id),
                "Αίθουσα": display_name(data, "rooms", entry.room_id),
            })
    from src.services.external_schedule_excel import append_external_reference
    return append_external_reference(_to_xlsx(pd.DataFrame(rows), "Πρόγραμμα"), data, _DAY_LABELS)


def export_emergency(data: SchoolScheduleInput) -> bytes:
    from src.services.emergency_excel import export_emergency_plan
    if len(data.emergency_plans) != 1:
        raise ValueError("Επίλεξε ένα έκτακτο πρόγραμμα για ημερήσια εξαγωγή.")
    return export_emergency_plan(data, data.emergency_plans[0])


def export_duties(data: SchoolScheduleInput) -> bytes:
    """Πρόγραμμα εφημεριών σε επίπεδη μορφή (μία γραμμή ανά θέση/βάρδια)."""
    teacher_name_by_id = {t.id: (t.name or t.id) for t in data.teachers}
    post_by_id = {p.id: p for p in data.duty_posts}
    day_order = [(d.value if hasattr(d, "value") else str(d)) for d in data.schedule_frame.days]
    rows = []
    for assignment in data.duty_assignments:
        post = post_by_id.get(assignment.post_id)
        day_value = assignment.day.value if hasattr(assignment.day, "value") else str(assignment.day)
        rows.append({
            "Πόστο": (post.name if post and post.name else assignment.post_id),
            "Ημέρα": _DAY_LABELS.get(day_value, day_value),
            "_day_order": day_order.index(day_value) if day_value in day_order else 99,
            "Θέση": assignment.slot_index + 1,
            "Βάρδια": _SEGMENT_LABELS.get(assignment.segment, assignment.segment),
            "Καθηγητής": teacher_name_by_id.get(assignment.teacher_id, assignment.teacher_id) if assignment.teacher_id else "—",
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(["_day_order", "Πόστο", "Θέση"]).drop(columns=["_day_order"])
    return _to_xlsx(df, "Εφημερίες")


def _with_staffing_notes(exporter, append_below=True):
    """Append notes below schedule sheets and to a separate report; never add lessons."""
    def export(data, schedule):
        from openpyxl import load_workbook
        from src.services.staffing_deficits import staffing_deficits
        rows = staffing_deficits(data)
        content = exporter(data, schedule)
        if not rows:
            return content
        workbook = load_workbook(BytesIO(content))
        for sheet in list(workbook.worksheets) if append_below else []:
            sheet.append([])
            sheet.append(['Ακάλυπτες ώρες λόγω ελλιπών αναθέσεων — δεν αποτελούν διδασκαλία ή εποπτεία'])
            for row in rows:
                sheet.append([row['message']])
        notes = workbook.create_sheet('Ελλείψεις στελέχωσης')
        notes.append(['Τμήμα/υποομάδα', 'Μάθημα', 'Ακάλυπτες ώρες', 'Σημείωση'])
        for row in rows:
            notes.append([row['section_name'], row['subject_name'], row['missing_hours'], row['message']])
        buffer = BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    return export


export_schedule_editable = _with_staffing_notes(export_schedule_editable, append_below=False)
