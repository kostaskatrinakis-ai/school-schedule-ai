"""Navigable, selected-day-only emergency workbook with changes and coverage notes."""
from io import BytesIO
from openpyxl import load_workbook
from src.services.display_names import name
from src.services.emergency_occurrences import lesson_name, schedule_of
from src.services.emergency_rule_audit import DAY_NAMES
from src.services.schedule_excel_style import frame, text_cell, finish, internal_link
from src.services.schedule_excel_views import export_schedule_views
from src.services.emergency_attendance import present_day_data


def export_emergency_plan(data, plan):
    view_data = present_day_data(data, plan.absent_section_ids).model_copy(deep=True)
    if plan.absent_section_ids:
        view_data.sections = [s for s in view_data.sections if s.id not in plan.absent_section_ids and (not s.is_teaching_group or s.count > 0)]
        for section in view_data.sections:
            if section.is_teaching_group:
                section.member_section_ids = [m for m in section.member_section_ids if m not in plan.absent_section_ids]
                section.member_student_counts = {m:c for m,c in section.member_student_counts.items() if m not in plan.absent_section_ids}
                section.member_student_numbers = {m:n for m,n in section.member_student_numbers.items() if m not in plan.absent_section_ids}
                # GEL orientations, shared cores and general education can
                # have identical member classes. Preserve their distinct names.
                if data.school_type == "gel":
                    continue
                original = next(s for s in data.sections if s.id == section.id)
                if set(original.member_section_ids) != set(section.member_section_ids):
                    member_names = [s.name for s in data.sections if s.id in section.member_section_ids]
                    suffix = original.name[original.name.rfind('('):] if '(' in original.name else ''
                    section.name = '+'.join(member_names) + (' ' + suffix if suffix else '')
    view_data.schedule_frame.days = [plan.day]
    schedule = schedule_of([e.model_copy(deep=True) for e in plan.repaired_schedule.entries() if e.slot.day == plan.day])
    # Version2 records actual participants. Legacy records are filtered by their
    # day as well, and a declared absent co-teacher never appears in the workbook.
    for e in schedule.entries():
        if e.co_teacher_id in plan.absent_teacher_ids: e.co_teacher_id = None
    book = load_workbook(BytesIO(export_schedule_views(view_data, schedule, actual_participants=True,
        include_staffing_notes=False, overview_title="Συνολικό Ημέρας")))
    home = book.worksheets[0]
    for row in home:
        for cell in row:
            if isinstance(cell.value, str): cell.value = cell.value.replace("Εβδομάδας", "Ημέρας").replace("εβδομάδας", "ημέρας")
    notes = book.create_sheet("Αλλαγές και κάλυψη")
    frame(notes, "Έκτακτο — " + DAY_NAMES.get(plan.day.value, plan.day.value), 5)
    text_cell(notes, 3, 1, "Ξεχωριστή ημερήσια προβολή. Το κανονικό πρόγραμμα παραμένει ίδιο.", left=True)
    teachers = ", ".join(name(data, "teachers", tid) for tid in plan.absent_teacher_ids)
    sections = ", ".join(name(data, "sections", sid) for sid in plan.absent_section_ids)
    text_cell(notes, 4, 1, "Απόντες εκπαιδευτικοί: " + teachers, left=True)
    text_cell(notes, 5, 1, "Απόντα τμήματα: " + (sections or "—"), left=True)
    labels = ["Μάθημα / εκπαιδευτικός", "Αρχική ώρα", "Νέα ώρα", "Αλλαγή", "Αιτία"]
    for col, label in enumerate(labels, 1): text_cell(notes, 6, col, label, header=True)
    def change_label(change):
        if change.get("kind") == "cancelled": return "Ακυρώθηκε"
        if change.get("kind") == "primary_replaced": return "Αναπλήρωση από συνδιδάσκοντα"
        if change.get("kind") == "support_lost": return "Χωρίς συνδιδασκαλία ΕΑΕ"
        if change.get('kind') == 'attendance_changed':
            movement = ' · νωρίτερα' if change.get('new_period', 0) < change['original_period'] else ' · αργότερα' if change.get('new_period', 0) > change['original_period'] else ''
            return 'Μόνο παρόντες μαθητές' + movement
        if change.get("kind") != "moved": return "Διατηρήθηκε"
        return "Μετακινήθηκε νωρίτερα" if change.get("new_period", 0) < change.get("original_period", 0) else "Μετακινήθηκε αργότερα"
    requirements = {r.id: r for r in data.teaching_requirements}
    row = 7
    for change in plan.changes:
        # Older saved proposals may have resolved a class as its homeroom.
        # Render the original assignment when it still matches this change.
        label = change.get("label")
        req = requirements.get(change.get("assignment_id"))
        if req and req.section_id == change.get("section_id") and req.teacher_id == change.get("teacher_id"):
            label = lesson_name(data, req)
        for col, value in enumerate([label, change.get("original_period"), change.get("new_period") or "—", change_label(change), change.get("reason")], 1):
            text_cell(notes, row, col, value, left=True)
        row += 1
    row += 1
    for coverage in plan.pupil_coverage:
        if not coverage.get("full_class"):
            text_cell(notes, row, 1, name(data, "sections", coverage["section_id"])+f" · {coverage.get('period', '')}η ώρα", left=True)
            text_cell(notes, row, 2, f"{coverage['covered_students']}/{coverage['total_students']} μαθητές", left=True)
            text_cell(notes, row, 4, "Μερική κάλυψη ομάδας· οι υπόλοιποι μαθητές δεν εμφανίζονται ως καλυμμένοι.", left=True)
            row += 1
    for teacher, periods in plan.absent_teacher_periods.items():
        text_cell(notes, row, 1, f"{name(data, 'teachers', teacher)} · απουσία μόνο ώρες: " + ", ".join(map(str, periods)), left=True); row += 1
    for gap in plan.supervision_gaps:
        text_cell(notes, row, 1, gap["message"], left=True); row += 1
    if plan.target_date:
        text_cell(notes, row, 1, "Ημερομηνία: " + plan.target_date, left=True); row += 1
    for message in plan.diagnostics:
        text_cell(notes, row, 1, message, left=True); row += 1
    if plan.format_version < 2:
        text_cell(notes, row, 1, "Παλαιότερο αποθηκευμένο έκτακτο: δεν διαθέτει τον νέο έλεγχο κανόνων/κάλυψης. Δημιούργησε νέα πρόταση για επανέλεγχο.", left=True); row += 1
    notes.column_dimensions["A"].width = 55; notes.column_dimensions["D"].width = 65; notes.column_dimensions["E"].width = 55
    finish(notes, 5, row)
    link_row = home.max_row+2
    internal_link(home, link_row, 1, "Αλλαγές, ακυρώσεις, συνδιδασκαλία και κάλυψη μαθητών", notes.title)
    book.active = 0
    output = BytesIO(); book.save(output)
    return output.getvalue()
