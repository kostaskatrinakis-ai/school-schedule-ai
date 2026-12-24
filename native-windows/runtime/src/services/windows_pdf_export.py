"""Windows PDF output: Unicode fonts, subject identity and one timetable per entity."""
from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from xml.sax.saxutils import escape

from src.state_manager import StateManager
from src.services.gel_exports import gel_group_targets
from src.services.subject_colors import hex_color, subject_style

DAYS = dict(zip(
    ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    ["Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή"],
))
PERIODS = ["08:15–09:00", "09:05–09:50", "10:00–10:45", "10:55–11:40", "11:50–12:35", "12:40–13:25", "13:30–14:10"]


def _fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    folder = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for regular, bold in [("arial.ttf", "arialbd.ttf"), ("segoeui.ttf", "segoeuib.ttf")]:
        if (folder / regular).is_file() and (folder / bold).is_file():
            pdfmetrics.registerFont(TTFont("SchoolRegular", str(folder / regular)))
            pdfmetrics.registerFont(TTFont("SchoolBold", str(folder / bold)))
            pdfmetrics.registerFontFamily("School", normal="SchoolRegular", bold="SchoolBold")
            return "SchoolRegular", "SchoolBold"
    raise ValueError("Δεν βρέθηκε γραμματοσειρά Arial ή Segoe UI των Windows για εξαγωγή ελληνικού PDF.")


def export_schedule_pdf(payload: dict[str, Any]) -> dict[str, Any]:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, PageBreak, KeepTogether

    data = StateManager().data
    if not data.base_schedule or not data.base_schedule.entries():
        raise ValueError("Δεν υπάρχει αποδεκτό πρόγραμμα για εξαγωγή σε PDF.")
    scope = str(payload.get("scope") or "section")
    if scope not in {"section", "teacher", "room", "subject"}:
        raise ValueError("Μη έγκυρη προβολή PDF.")
    target = str(payload.get("target_id") or "")
    collections = {"section": data.sections, "teacher": data.teachers, "room": data.rooms, "subject": data.subjects}
    names = {key: {item.id: item.name for item in items} for key, items in collections.items()}
    sections = {item.id: item for item in data.sections}
    entries = data.base_schedule.entries()
    projections = gel_group_targets(data) if scope == "section" else {}

    def belongs(entry, identifier):
        if scope == "teacher":
            return identifier in {entry.teacher_id, entry.co_teacher_id}
        if scope == "section":
            if entry.section_id in projections:
                return identifier in projections[entry.section_id]
            group = sections.get(entry.section_id)
            return identifier == entry.section_id or bool(group and identifier in group.member_section_ids)
        return getattr(entry, scope + "_id") == identifier

    targets = [entity for entity in collections[scope] if (not target or entity.id == target) and any(belongs(e, entity.id) for e in entries)]
    if not targets:
        raise ValueError("Δεν υπάρχουν μαθήματα για την επιλεγμένη εξαγωγή.")
    path = Path(str(payload.get("output_path") or payload.get("path") or "exports/schedule.pdf")).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    regular, bold = _fonts()
    body = ParagraphStyle("body", fontName=regular, fontSize=8, leading=10, textColor=colors.HexColor("#182230"))
    heading = ParagraphStyle("heading", fontName=bold, fontSize=16, leading=20)
    small = ParagraphStyle("small", fontName=regular, fontSize=8, leading=11)
    days = [str(getattr(day, "value", day)) for day in data.schedule_frame.days]
    periods = data.schedule_frame.periods_per_day
    story: list[Any] = []
    page_width, _ = landscape(A4)
    width = page_width - 48
    for entity in targets:
        if story:
            story.append(PageBreak())
        story.extend([Paragraph(escape(data.school_name or "School Schedule AI"), heading),
                      Paragraph(escape("Ωρολόγιο πρόγραμμα · " + entity.name), heading), Spacer(1, 12)])
        rows = [[Paragraph("Ώρα", body), *[Paragraph(DAYS.get(day, escape(day)), body) for day in days]]]
        style = [("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#CBD5E1")),
                 ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                 ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 5),
                 ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 7),
                 ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]
        for period in range(1, periods + 1):
            label = f"{period}η" + ("<br/>" + PERIODS[period-1] if period <= len(PERIODS) else "")
            row = [Paragraph(label, body)]
            for column, day in enumerate(days, 1):
                cell_entries = [e for e in entries if belongs(e, entity.id) and str(getattr(e.slot.day, "value", e.slot.day)) == day and e.slot.period == period]
                lines = []
                for entry in cell_entries:
                    subject = names["subject"].get(entry.subject_id, entry.subject_id)
                    identity = subject_style(entry.subject_id, subject)
                    teacher = names["teacher"].get(entry.teacher_id, entry.teacher_id)
                    if entry.co_teacher_id:
                        teacher += " + " + names["teacher"].get(entry.co_teacher_id, entry.co_teacher_id)
                    details = [f"{identity.glyph} {identity.cue} · {subject}", teacher]
                    if scope != "section" or entry.section_id != entity.id:
                        details.append(names["section"].get(entry.section_id, entry.section_id))
                    if entry.room_id:
                        details.append(names["room"].get(entry.room_id, entry.room_id))
                    lines.append("<br/>".join(escape(x) for x in details))
                row.append(Paragraph("<br/><br/>".join(lines) or "–", body))
                if cell_entries:
                    palette = subject_style(cell_entries[0].subject_id, names["subject"].get(cell_entries[0].subject_id, "")).colors()
                    style.append(("BACKGROUND", (column, period), (column, period), colors.HexColor("#" + hex_color(palette.surface))))
            rows.append(row)
        table = Table(rows, colWidths=[66] + [(width - 66) / len(days)] * len(days), repeatRows=1)
        table.setStyle(TableStyle(style))
        story.append(table)
        story.extend([Spacer(1, 10), Paragraph("Τα σύμβολα και οι κωδικοί διατηρούν την ταυτότητα κάθε μαθήματος και στην ασπρόμαυρη εκτύπωση.", small)])
    if "staffing_notes" in payload:
        notes = payload.get("staffing_notes") or []
    else:
        from src.services.staffing_deficits import staffing_deficits
        notes = [item["message"] for item in staffing_deficits(data) if item.get("message")]
    if notes:
        story.extend([PageBreak(), Paragraph("Σημειώσεις στελέχωσης", heading), Spacer(1, 12)])
        for note in notes:
            story.extend([Paragraph(escape(str(note)).replace("\n", "<br/>"), body), Spacer(1, 8)])
    # An interrupted export must not damage the user's existing file.
    with NamedTemporaryFile(prefix=".schedule-", suffix=".pdf", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
    pages = 0
    def footer(canvas, document):
        nonlocal pages
        pages += 1
        canvas.setFont(regular, 8)
        canvas.drawRightString(page_width - 24, 15, f"{document.page}")
    try:
        SimpleDocTemplate(str(temporary), pagesize=landscape(A4), rightMargin=24, leftMargin=24, topMargin=24, bottomMargin=30,
                          title=data.school_name or "School Schedule AI", author="School Schedule AI").build(story, onFirstPage=footer, onLaterPages=footer)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return {"status": "ok", "saved": True, "output_path": str(path), "pages": pages, "entities": len(targets),
            "message": f"Εξαγωγή PDF προγράμματος: {pages} σελίδες."}
