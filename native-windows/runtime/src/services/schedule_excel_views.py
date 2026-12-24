"""Excel timetable with the five native schedule views and a linked first sheet."""
from collections import defaultdict
from io import BytesIO
import re

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from src.services.period_times import compact_period_label
from src.services.gel_exports import gel_group_targets
from src.services.schedule_entry_editor import map_assignment_sections_for_view
from src.services.schedule_excel_labels import short_subject, slot_text, teacher_initials
from src.services.external_schedule_display import external_teacher_slots, external_slot_text
from src.services.schedule_excel_navigation import build_home
from src.split_language_logic import get_split_language_code
from src.utils import is_foreign_language_section
from src.services.staffing_deficits import staffing_deficits
from src.services.subject_colors import workbook_legend, workbook_subject_cell
from src.services.schedule_excel_style import (
    day_break, finish, frame, internal_link, text_cell, unique_sheet,
)
from src.utils import filter_general_sections

DAY_LABELS = dict(zip(
    ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    ["Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή"],
))


def _base_name(section):
    match = re.match(r"^[A-Za-zΑ-Ωα-ω]+\d+", section.name.strip())
    return match.group(0) if match else (section.name or "Τμήμα χωρίς όνομα")


def _maps(data, schedule, actual_participants=False):
    sections = filter_general_sections(data.sections) or list(data.sections)
    visible = {s.id for s in sections}
    group_targets = gel_group_targets(data)
    bysection = {s.id: s for s in data.sections}
    teachers = {t.id: t.name for t in data.teachers}
    subjects = {s.id: s.name for s in data.subjects}
    rooms = {r.id: r.name for r in data.rooms}
    requirements = {r.id: r for r in data.teaching_requirements}
    teacher_slots, section_slots = defaultdict(list), defaultdict(list)
    days = [d.value for d in data.schedule_frame.days]
    order = {r.id: index for index, r in enumerate(data.teaching_requirements)}
    for assignment in sorted(schedule.scheduled_assignments, key=lambda a: order.get(a.requirement_id, len(order))):
        req = requirements.get(assignment.requirement_id)
        if not req:
            continue
        section = bysection.get(req.section_id)
        subject = subjects.get(req.subject_id, "Μάθημα που λείπει")
        section_label = (section.name if section else "") or "Τμήμα που λείπει"
        if section and section.is_teaching_group:
            if section.id not in group_targets and section.rotation is None and len(section.group_subject_ids or []) == 1:
                members = [_base_name(bysection[sid]) if sid in bysection else "Τμήμα που λείπει"
                           for sid in section.member_section_ids]
                section_label = f"{'+'.join(members)} ({subject})"
                lesson_label = section_label
            else:
                lesson_label = f"{section_label} · {subject}"
        else:
            code = get_split_language_code(req.section_id)
            split = section and is_foreign_language_section(section.id, section.name)
            lesson_label = subject
        if actual_participants and section and section.is_teaching_group:
            from src.services.pupil_membership import number_label
            counts = ", ".join(f"{bysection[sid].name if sid in bysection else "Τμήμα που λείπει"}: {count} μαθητές" +
                (" [" + number_label(section.member_student_numbers[sid]) + "]" if sid in section.member_student_numbers else "")
                for sid, count in section.member_student_counts.items() if count or section.id not in group_targets)
            if counts:
                section_label += " · " + counts
                lesson_label += " · " + counts
        mapped = group_targets.get(req.section_id) or map_assignment_sections_for_view(data, req.section_id, visible)
        for entry in assignment.entries:
            day, period = entry.slot.day.value, int(entry.slot.period)
            if day not in days or not 1 <= period <= data.schedule_frame.periods_per_day:
                continue
            co = entry.co_teacher_id if actual_participants else (entry.co_teacher_id or req.co_teacher_id)
            ids = list(dict.fromkeys(tid for tid in [entry.teacher_id if actual_participants else req.teacher_id, co] if tid))
            names = " + ".join(teachers.get(tid, "Εκπαιδευτικός που λείπει") for tid in ids)
            room_id = entry.room_id or req.room_id
            lesson = {"section": section_label, "subject": subject, "subject_id": req.subject_id,
                      "lesson": lesson_label, "teachers": names,
                      "room": rooms.get(room_id, "Αίθουσα που λείπει" if room_id else "")}
            if req.section_id in group_targets:
                lesson["gel_group"] = True
            for tid in ids:
                teacher_slots[tid, day, period].append(lesson)
            for sid in mapped:
                section_slots[sid, day, period].append(lesson)
    for key, overlays in external_teacher_slots(data).items():
        teacher_slots[key].extend(overlays)
    return sections, days, teacher_slots, section_slots


def _display_text(lessons, mode, compact):
    # A GEL class can have two distinct Maths groups in the same period.
    # Keep the group name and teacher on the same card even in compact mode.
    if lessons and all(lesson.get("gel_group") for lesson in lessons):
        lines = []
        for item in lessons:
            group = item["section"]
            course = short_subject(item["subject"]) if compact or mode == "report" else item["subject"]
            teacher = teacher_initials(item["teachers"]) if compact else item["teachers"]
            lines.append(f"{group}\n{course}" if mode in ("teacher", "report") else
                         f"{group} · {course}\n{teacher}")
        return "\n\n".join(lines)
    return slot_text(lessons, mode, compact)


def _slot(sheet, row, column, lessons, mode, compact=False):
    cell = text_cell(sheet, row, column, _display_text(lessons, mode, compact), left=mode != "report")
    if lessons:
        details = [external_slot_text(lesson) if lesson.get("external_kind") else
                   f"{lesson['section']} · {lesson['subject']}\n{lesson['teachers']}\nΑίθουσα: {lesson['room'] or '—'}"
                   for lesson in lessons]
        cell.comment = Comment("\n\n".join(details), "School Schedule AI")
    if mode == "report":
        cell.font = Font(name="Arial", size=9, bold=True, color="303238")
        cell.fill = PatternFill("solid", fgColor="F4F4F4")
    elif compact and lessons:
        cell.font = Font(name="Arial", size=10, bold=True, color="303238")
        cell.fill = PatternFill("solid", fgColor="EDF3FF")
    local = [lesson for lesson in lessons if not lesson.get("external_kind")]
    if local:
        workbook_subject_cell(cell, local)
    elif lessons:
        cell.font = Font(name="Arial", size=9 if mode == "report" else 10, italic=True, color="666666")
        cell.fill = PatternFill("solid", fgColor="EDEEF1")
    return cell


def _external_legend(sheet, columns):
    sheet.merge_cells(start_row=3, start_column=1, end_row=3, end_column=columns)
    text_cell(sheet, 3, 1, "Γκρι / πλάγια: άλλο σχολείο — δεν είναι μάθημα του σχολείου μας.", left=True)
    sheet.cell(3, 1).font = Font(name="Arial", size=9, italic=True, color="666666")
    sheet.row_dimensions[3].height = 24


def _teacher_report(book, data, days, slots):
    sheet = unique_sheet(book, "Συνολικό Εκπαιδευτικών")
    periods = data.schedule_frame.periods_per_day
    columns = 1 + len(days)*periods
    frame(sheet, f"{data.school_name} · Συνολικό Πρόγραμμα Εκπαιδευτικών", columns,
          freeze="B6", header_rows="4:5")
    if data.external_teaching:
        _external_legend(sheet, columns)
    sheet.column_dimensions["A"].width = 27
    sheet.merge_cells("A4:A5")
    text_cell(sheet, 4, 1, "Εκπαιδευτικός", header=True)
    for dayindex, day in enumerate(days):
        start = 2 + dayindex*periods
        sheet.merge_cells(start_row=4, start_column=start, end_row=4,
                          end_column=start+periods-1)
        text_cell(sheet, 4, start, DAY_LABELS.get(day, day), header=True)
        for period in range(1, periods+1):
            column = start+period-1
            text_cell(sheet, 5, column, compact_period_label(period), header=True)
            sheet.column_dimensions[get_column_letter(column)].width = 9.2
            sheet.cell(5, column).font = Font(name="Arial", size=7.5, bold=True, color="303238")
    sheet.row_dimensions[4].height = 18
    sheet.row_dimensions[5].height = 25.5
    for row, teacher in enumerate(data.teachers, 6):
        cell = text_cell(sheet, row, 1, teacher.name, header=True, left=True)
        cell.font = Font(name="Arial", size=9, bold=True, color="303238")
        sheet.row_dimensions[row].height = 33
        for dayindex, day in enumerate(days):
            for period in range(1, periods+1):
                cell = _slot(sheet, row, 2+dayindex*periods+period-1,
                             slots[teacher.id, day, period], "report")
                if any(item.get("external_kind") or item.get("gel_group") for item in slots[teacher.id, day, period]):
                    lines = sum(max(1, (len(line)+10)//11) for line in str(cell.value).splitlines())
                    sheet.row_dimensions[row].height = min(409, max(sheet.row_dimensions[row].height, lines*12+8))
    finish(sheet, columns, 5+len(data.teachers))
    return sheet


def _overview(book, data, sections, days, slots, label, compact=False):
    sheet = unique_sheet(book, label + (" · Σ" if compact else ""))
    columns = len(sections)+2
    frame(sheet, f"{data.school_name} · {label} · {'Συνοπτική' if compact else 'Αναλυτική'}", columns, freeze="C5")
    for column, label in enumerate(["Ημέρα", "Ώρα"]+[s.name for s in sections], 1):
        text_cell(sheet, 4, column, label, header=True)
        sheet.column_dimensions[get_column_letter(column)].width = (17 if compact else 24) if column > 2 else 17
    row = 5
    for day in days:
        day_break(sheet, row)
        first = row
        for period in range(1, data.schedule_frame.periods_per_day+1):
            text_cell(sheet, row, 1, DAY_LABELS.get(day, day) if row == first else "", header=True)
            text_cell(sheet, row, 2, compact_period_label(period), header=True)
            maxlines = 2
            for column, section in enumerate(sections, 3):
                cell = _slot(sheet, row, column, slots[section.id, day, period], "section", compact)
                lines = str(cell.value).splitlines()
                if any(item.get("gel_group") for item in slots[section.id, day, period]):
                    width = 14 if compact else 20
                    maxlines = max(maxlines, sum(max(1, (len(line)+width-1)//width) for line in lines))
                else:
                    maxlines = max(maxlines, len(lines))
            height = max(36 if compact else 54, maxlines*15)
            sheet.row_dimensions[row].height = min(409, height) if data.school_type == "gel" else height
            row += 1
        sheet.merge_cells(start_row=first, start_column=1, end_row=row-1, end_column=1)
    finish(sheet, columns, row-1)
    return sheet


def _individual(book, data, days, slots, entity, mode, compact=False):
    prefix = "Κ " if mode == "teacher" else "Τ "
    if mode == "section" and data.school_type == "gel" and entity.is_teaching_group:
        prefix = "Ο "
    sheet = unique_sheet(book, ("Σ " if compact else "")+prefix+entity.name)
    frame(sheet, entity.name + (" · Συνοπτική" if compact else " · Αναλυτική"), len(days)+1)
    if mode == "teacher" and any(row.teacher_id == entity.id for row in data.external_teaching):
        _external_legend(sheet, len(days)+1)
    text_cell(sheet, 4, 1, "Ώρα", header=True)
    sheet.column_dimensions["A"].width = 19
    for column, day in enumerate(days, 2):
        text_cell(sheet, 4, column, DAY_LABELS.get(day, day), header=True)
        sheet.column_dimensions[get_column_letter(column)].width = 23 if compact else 34
    for period in range(1, data.schedule_frame.periods_per_day+1):
        row = period+4
        text_cell(sheet, row, 1, compact_period_label(period), header=True)
        maxlines = 2
        for column, day in enumerate(days, 2):
            cell = _slot(sheet, row, column, slots[entity.id, day, period], mode, compact)
            maxlines = max(maxlines, sum(max(1, (len(line)+20)//21) for line in str(cell.value).splitlines()))
        height = max(44 if compact else 66, maxlines*16)
        sheet.row_dimensions[row].height = min(409, height) if data.school_type == "gel" else height
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToHeight = 1
    finish(sheet, len(days)+1, data.schedule_frame.periods_per_day+4)
    return sheet


def _group_views(book, data, days, slots):
    groups = [s for s in data.sections if s.is_teaching_group]
    if not groups:
        return
    home = book["Προβολές"]
    header = home.max_row + 3
    internal_link(home, 7, 4, "Ανά Ομάδα ΓΕΛ", home.title, f"A{header}")
    for column, label in enumerate(("Ανά Ομάδα ΓΕΛ", "Αναλυτική", "Συνοπτική"), 1):
        text_cell(home, header, column, label, header=True, left=column == 1)
    for row, group in enumerate(groups, header + 1):
        detailed = _individual(book, data, days, slots, group, "section")
        compact = _individual(book, data, days, slots, group, "section", True)
        internal_link(home, row, 1, group.name, detailed.title)
        internal_link(home, row, 2, "Αναλυτική", detailed.title)
        internal_link(home, row, 3, "Συνοπτική", compact.title)
        home.row_dimensions[row].height = 36


def export_schedule_views(data, schedule, *, actual_participants=False, include_staffing_notes=True, overview_title="Συνολικό Εβδομάδας"):
    """A macro-free workbook; the first sheet offers every native view."""
    book = Workbook()
    book.active.title = "Προβολές"
    sections, days, teacher_slots, section_slots = _maps(data, schedule, actual_participants)
    report = _teacher_report(book, data, days, teacher_slots)
    week = tuple(_overview(book, data, sections, days, section_slots, overview_title, compact)
                 for compact in [False, True])
    day_sheets = [(DAY_LABELS.get(day, day), *[
        _overview(book, data, sections, [day], section_slots, DAY_LABELS.get(day, day), compact)
        for compact in [False, True]]) for day in days]
    section_sheets = [(s.name, *[
        _individual(book, data, days, section_slots, s, "section", compact)
        for compact in [False, True]]) for s in sections]
    teacher_sheets = [(t.name, *[
        _individual(book, data, days, teacher_slots, t, "teacher", compact)
        for compact in [False, True]]) for t in data.teachers]
    deficits = staffing_deficits(data) if include_staffing_notes else []
    notes = None
    if deficits:
        notes = unique_sheet(book, "Ελλείψεις στελέχωσης")
        frame(notes, "Ακάλυπτες ώρες λόγω ελλιπών αναθέσεων", 4)
        for column, label in enumerate(["Τμήμα/υποομάδα", "Μάθημα", "Ακάλυπτες ώρες", "Σημείωση"], 1):
            text_cell(notes, 4, column, label, header=True)
        notes.column_dimensions["D"].width = 95
        for row, deficit in enumerate(deficits, 5):
            for column, value in enumerate([deficit['section_name'], deficit['subject_name'],
                                             deficit['missing_hours'], deficit['message']], 1):
                text_cell(notes, row, column, value, left=True)
            notes.row_dimensions[row].height = 45
        finish(notes, 4, len(deficits)+4)
    build_home(book, data, report, week, section_sheets, teacher_sheets, day_sheets, notes)
    if data.school_type == "gel":
        _group_views(book, data, days, section_slots)
    workbook_legend(book["Προβολές"], data.subjects)
    book.active = 0
    output = BytesIO()
    book.save(output)
    return output.getvalue()
