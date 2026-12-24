from __future__ import annotations

import html
from datetime import datetime
from typing import Any

from src.services.schedule_entry_editor import (
    map_assignment_sections_for_view as map_assignment_sections_for_view_service,
)
from src.services.period_times import period_time_range
from src.services.gel_exports import gel_group_targets
from src.services.subject_colors import hex_color, subject_style
from src.services.teaching_group_builder import teaching_group_member_labels
from src.split_language_logic import get_split_language_code
from src.teaching_group_logic import is_teaching_group_section
from src.utils import filter_general_sections


DAY_LABELS = {
    "Monday": "Δευτέρα",
    "Tuesday": "Τρίτη",
    "Wednesday": "Τετάρτη",
    "Thursday": "Πέμπτη",
    "Friday": "Παρασκευή",
}

SUBJECT_ALIASES = {
    "Θρησκευτικά": "Θρησκ",
    "Αρχαία Ελληνική Γλώσσα": "Αρχαία",
    "Νεοελληνική Γλώσσα": "Γλώσσα",
    "Νεοελληνική Λογοτεχνία": "Λογοτ",
    "Ιστορία": "Ιστορ",
    "Κοινωνική και Πολιτική Αγωγή": "ΚΠΑ",
    "Οικιακή Οικονομία": "Οικ Οικ",
    "Μαθηματικά": "Μαθ",
    "Φυσική": "Φυσ",
    "Χημεία": "Χημ",
    "Βιολογία": "Βιολ",
    "Γεωγραφία": "Γεωγρ",
    "Αγγλικά": "Αγγλ",
    "Γαλλικά": "Γαλλ",
    "Γερμανικά": "Γερμ",
    "Πληροφορική": "Πληρ",
    "Τεχνολογία": "Τεχ",
    "Μουσική": "Μουσ",
    "Καλλιτεχνικά": "Καλλ",
    "Φυσική Αγωγή": "Γυμ",
}


def _escape(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _compact_subject(subject_name: str) -> str:
    clean_name = " ".join(str(subject_name or "").replace("[", " ").replace("]", " ").split())
    if clean_name in SUBJECT_ALIASES:
        return SUBJECT_ALIASES[clean_name]
    if len(clean_name) <= 14:
        return clean_name
    parts = [part for part in clean_name.replace("-", " ").split() if part]
    if len(parts) >= 2:
        return "".join(part[0] for part in parts[:3]).upper()
    return clean_name[:8]


def _section_short(label: str) -> str:
    text = str(label or "").strip()
    if not text:
        return "—"
    return text.split()[0]


def _subject_with_split_tag(subject_name: str, raw_section_id: str, mapped_section_id: str) -> str:
    if str(raw_section_id) == str(mapped_section_id):
        return subject_name
    lang_code = get_split_language_code(str(raw_section_id))
    return subject_name


def _empty_week(day_count: int, periods_per_day: int) -> list[list[list[dict[str, str]]]]:
    return [[[] for _ in range(periods_per_day)] for _ in range(day_count)]


def _build_public_schedule_maps(input_data) -> dict[str, Any]:
    input_data.sync_legacy_from_core()

    day_keys = [day.value if hasattr(day, "value") else str(day) for day in input_data.schedule_frame.days]
    day_labels = [DAY_LABELS.get(day_key, day_key) for day_key in day_keys]
    periods_per_day = int(input_data.schedule_frame.periods_per_day or 0)
    visible_sections = filter_general_sections(input_data.sections) or list(input_data.sections)
    visible_section_ids = {str(section.id) for section in visible_sections}
    group_targets = gel_group_targets(input_data)
    groups = [section for section in input_data.sections if section.id in group_targets]

    subjects = {str(subject.id): str(subject.name) for subject in input_data.subjects}
    teachers = {str(teacher.id): str(teacher.name) for teacher in input_data.teachers}
    sections_by_id = {str(section.id): section for section in input_data.sections}
    section_names = {str(section.id): str(section.name or "Τμήμα χωρίς όνομα") for section in input_data.sections}
    day_index = {day_key: idx for idx, day_key in enumerate(day_keys)}

    section_weeks = {
        str(section.id): _empty_week(len(day_keys), periods_per_day)
        for section in [*visible_sections, *groups]
    }
    teacher_weeks = {
        str(teacher.id): _empty_week(len(day_keys), periods_per_day)
        for teacher in input_data.teachers
    }

    for assignment in input_data.assignments:
        mapped_section_ids = group_targets.get(assignment.section_id) or map_assignment_sections_for_view_service(
            input_data,
            assignment.section_id,
            visible_section_ids,
        )
        if not mapped_section_ids:
            continue

        subject_name = subjects.get(str(assignment.subject_id), "Μάθημα που λείπει")
        teacher_name = teachers.get(str(assignment.teacher_id), "Εκπαιδευτικός που λείπει")
        raw_section = sections_by_id.get(str(assignment.section_id))
        mapped_section_labels = [
            section_names.get(str(section_id), "Τμήμα που λείπει")
            for section_id in mapped_section_ids
        ]
        if is_teaching_group_section(raw_section):
            teacher_section_label = str(getattr(raw_section, "name", "") or " + ".join(mapped_section_labels))
            if raw_section.id not in group_targets and not raw_section.rotation and len(raw_section.group_subject_ids or []) == 1:
                members = [sections_by_id[sid] for sid in raw_section.member_section_ids if sid in sections_by_id]
                teacher_section_label = f"{'+'.join(teaching_group_member_labels(members))} ({subject_name})"
        else:
            teacher_section_label = " + ".join(_section_short(label) for label in mapped_section_labels)

        for entry in assignment.schedule_entries:
            day_key = entry.get("day")
            period = entry.get("period")
            if day_key not in day_index:
                continue
            try:
                period_idx = int(period) - 1
            except Exception:
                continue
            if period_idx < 0 or period_idx >= periods_per_day:
                continue

            d_idx = day_index[day_key]
            teacher_ids = [str(assignment.teacher_id)]
            if input_data.school_type == "gel" and assignment.co_teacher_id:
                teacher_ids.append(assignment.co_teacher_id)
                teacher_name = " + ".join(teachers.get(tid, "Εκπαιδευτικός που λείπει") for tid in teacher_ids)
            for teacher_id in teacher_ids:
                if teacher_id not in teacher_weeks:
                    continue
                teacher_weeks[teacher_id][d_idx][period_idx].append(
                    {
                        "section": teacher_section_label,
                        "subject": subject_name,
                        "subject_id": str(assignment.subject_id),
                        "teacher": teacher_name,
                        "group": teacher_section_label if is_teaching_group_section(raw_section) else "",
                    }
                )

            for mapped_section_id in mapped_section_ids:
                section_id = str(mapped_section_id)
                if section_id not in section_weeks:
                    continue
                section_subject = _subject_with_split_tag(subject_name, assignment.section_id, section_id)
                section_weeks[section_id][d_idx][period_idx].append(
                    {
                        "section": section_names.get(section_id, "Τμήμα που λείπει"),
                        "subject": section_subject,
                        "subject_id": str(assignment.subject_id),
                        "teacher": teacher_name,
                        "group": teacher_section_label if is_teaching_group_section(raw_section) else "",
                    }
                )

    return {
        "day_keys": day_keys,
        "day_labels": day_labels,
        "periods_per_day": periods_per_day,
        "sections": visible_sections,
        "groups": groups,
        "teachers": list(input_data.teachers),
        "section_weeks": section_weeks,
        "teacher_weeks": teacher_weeks,
    }


def _lesson_cell(lessons: list[dict[str, str]], *, mode: str) -> str:
    if not lessons:
        return '<td class="ssp-empty"></td>'
    blocks = []
    for lesson in lessons:
        group_label = lesson.get("group", "")
        if mode == "teacher":
            primary = group_label or _section_short(lesson.get("section", ""))
            secondary = _compact_subject(lesson.get("subject", ""))
        elif mode == "section":
            primary = _compact_subject(lesson.get("subject", ""))
            if group_label:
                subject = lesson.get("subject", "")
                primary = group_label if group_label.endswith(f"({subject})") else f"{group_label} · {subject}"
            secondary = lesson.get("teacher", "")
        else:
            primary = group_label or _section_short(lesson.get("section", ""))
            secondary = f'{_compact_subject(lesson.get("subject", ""))} · {lesson.get("teacher", "")}'
        identity = subject_style(lesson.get("subject_id", ""), lesson.get("subject", ""))
        variants = {key: identity.colors(dark=dark, increased_contrast=increased)
                    for key, dark, increased in [("light", False, False), ("dark", True, False),
                                                  ("light-hc", False, True), ("dark-hc", True, True)]}
        variables = ";".join(f"--ssp-{variant}-{token}:#{hex_color(getattr(colors, token))}"
                             for variant, colors in variants.items()
                             for token in ("surface", "foreground", "accent"))
        label = lesson.get("subject", "")
        blocks.append(
            f'<div class="ssp-lesson" data-subject-id="{_escape(lesson.get("subject_id", ""))}" '
            f'title="{_escape(label)}" style="{variables}">'
            f'<span class="ssp-subject-cue" aria-hidden="true">{identity.glyph}</span>'
            f'<strong>{_escape(primary)}</strong>'
            f'<small>{_escape(secondary)}</small>'
            '</div>'
        )
    return f'<td>{"".join(blocks)}</td>'


def _period_header_cell(period: int, *, prefix: str | None = "Ώρα") -> str:
    label = f"{prefix} {period}".strip() if prefix else f"{period}η"
    return (
        f"<span>{_escape(label)}</span>"
        f"<small>{_escape(period_time_range(period))}</small>"
    )


def _render_person_or_section_week_table(
    title: str,
    week: list[list[list[dict[str, str]]]],
    day_labels: list[str],
    periods_per_day: int,
    *,
    mode: str,
) -> str:
    rows = []
    for period in range(1, periods_per_day + 1):
        cells = [f'<th class="ssp-period">{_period_header_cell(period)}</th>']
        for day_idx in range(len(day_labels)):
            cells.append(_lesson_cell(week[day_idx][period - 1], mode=mode))
        rows.append(f'<tr>{"".join(cells)}</tr>')
    headers = "".join(f"<th>{_escape(day)}</th>" for day in day_labels)
    return (
        f'<h3>{_escape(title)}</h3>'
        '<div class="ssp-scroll"><table class="ssp-table">'
        f'<thead><tr><th>Ώρα</th>{headers}</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody>'
        '</table></div>'
    )


def _render_week_by_sections_table(
    section_weeks: dict[str, list[list[list[dict[str, str]]]]],
    sections: list[Any],
    day_labels: list[str],
    periods_per_day: int,
    *,
    day_filter: int | None = None,
) -> str:
    headers = "".join(f"<th>{_escape(section.name or "Τμήμα χωρίς όνομα")}</th>" for section in sections)
    rows = []
    day_indices = [day_filter] if day_filter is not None else list(range(len(day_labels)))
    for day_idx in day_indices:
        for period in range(1, periods_per_day + 1):
            day_cell = (
                f'<th class="ssp-day" rowspan="{periods_per_day}">{_escape(day_labels[day_idx])}</th>'
                if period == 1
                else ""
            )
            cells = [day_cell, f'<th class="ssp-period">{_period_header_cell(period)}</th>']
            for section in sections:
                week = section_weeks.get(str(section.id), [])
                lessons = week[day_idx][period - 1] if week else []
                cells.append(_lesson_cell(lessons, mode="section"))
            rows.append(f'<tr>{"".join(cells)}</tr>')
    return (
        '<div class="ssp-scroll"><table class="ssp-table ssp-wide">'
        f'<thead><tr><th>Ημέρα</th><th>Ώρα</th>{headers}</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody>'
        '</table></div>'
    )


def _render_all_teachers_table(
    teacher_weeks: dict[str, list[list[list[dict[str, str]]]]],
    teachers: list[Any],
    day_labels: list[str],
    periods_per_day: int,
) -> str:
    day_headers = "".join(
        f'<th colspan="{periods_per_day}">{_escape(day)}</th>'
        for day in day_labels
    )
    period_headers = "".join(
        f'<th class="ssp-period">{_period_header_cell(period, prefix=None)}</th>'
        for _day in day_labels
        for period in range(1, periods_per_day + 1)
    )
    rows = []
    for teacher in teachers:
        week = teacher_weeks.get(str(teacher.id), [])
        cells = []
        for day_idx in range(len(day_labels)):
            for period_idx in range(periods_per_day):
                lessons = week[day_idx][period_idx] if week else []
                cells.append(_lesson_cell(lessons, mode="teacher"))
        rows.append(
            '<tr>'
            f'<th class="ssp-name">{_escape(teacher.name)}</th>'
            f'{"".join(cells)}'
            '</tr>'
        )
    return (
        '<div class="ssp-scroll"><table class="ssp-table ssp-all-teachers">'
        f'<thead><tr><th class="ssp-name" rowspan="2">Εκπαιδευτικός</th>{day_headers}</tr>'
        f'<tr>{period_headers}</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody>'
        '</table></div>'
    )


def _details_panel(items: list[tuple[str, str]]) -> str:
    details = []
    for idx, (label, body) in enumerate(items):
        open_attr = " open" if idx == 0 else ""
        details.append(
            f'<details class="ssp-details"{open_attr}>'
            f'<summary>{_escape(label)}</summary>'
            f'{body}'
            '</details>'
        )
    return "".join(details)


def build_public_schedule_html(input_data) -> str:
    from src.services.staffing_deficits import staffing_notes
    notes = staffing_notes(input_data)
    staffing_footer = ("<section><h3>Ακάλυπτες ώρες λόγω ελλιπών αναθέσεων</h3><ul>" + "".join("<li>" + _escape(note) + "</li>" for note in notes) + "</ul></section>") if notes else ""
    maps = _build_public_schedule_maps(input_data)
    day_labels = maps["day_labels"]
    periods_per_day = maps["periods_per_day"]
    sections = maps["sections"]
    teachers = maps["teachers"]
    section_weeks = maps["section_weeks"]
    teacher_weeks = maps["teacher_weeks"]
    updated_at = datetime.now().strftime("%d/%m/%Y %H:%M")

    group_css = group_input = group_label = group_panel = ""
    if maps["groups"]:
        group_items = [
            (group.name, _render_person_or_section_week_table(
                group.name, section_weeks[group.id], day_labels, periods_per_day, mode="section"
            ))
            for group in maps["groups"]
        ]
        group_css = (
            '#ssp-tab-groups:checked ~ .ssp-tab-labels label[for="ssp-tab-groups"] { background:#111827; color:#fff; }\n'
            '#ssp-tab-groups:checked ~ .ssp-panels .ssp-panel-groups { display:block; }\n'
            '.school-schedule-public .ssp-lesson strong { overflow-wrap:anywhere; }\n'
            '.school-schedule-public .ssp-details > .ssp-scroll { width:calc(100% - 24px); }\n'
            '@media print { .school-schedule-public .ssp-panel-groups details:not([open]) { display:none; } }\n'
        )
        group_input = '<input type="radio" id="ssp-tab-groups" name="ssp-tabs">\n'
        group_label = '<label for="ssp-tab-groups">Ανά Ομάδα ΓΕΛ</label>\n'
        group_panel = f'<section class="ssp-panel ssp-panel-groups">{_details_panel(group_items)}</section>\n'

    section_items = [
        (
            str(section.name or "Τμήμα χωρίς όνομα"),
            _render_person_or_section_week_table(
                str(section.name),
                section_weeks[str(section.id)],
                day_labels,
                periods_per_day,
                mode="section",
            ),
        )
        for section in sections
    ]
    teacher_items = [
        (
            str(teacher.name),
            _render_person_or_section_week_table(
                str(teacher.name),
                teacher_weeks[str(teacher.id)],
                day_labels,
                periods_per_day,
                mode="teacher",
            ),
        )
        for teacher in teachers
    ]
    day_items = [
        (
            day_label,
            _render_week_by_sections_table(
                section_weeks,
                sections,
                day_labels,
                periods_per_day,
                day_filter=day_idx,
            ),
        )
        for day_idx, day_label in enumerate(day_labels)
    ]

    return f"""
<div class="school-schedule-public">
<style>
.school-schedule-public {{ --ssp-border:#1f2937; --ssp-muted:#6b7280; --ssp-bg:#ffffff; --ssp-soft:#f3f4f6; color:#111827; font-family:Arial, Helvetica, sans-serif; }}
.school-schedule-public h2 {{ margin:0 0 4px; text-align:center; font-size:1.35rem; }}
.school-schedule-public .ssp-updated {{ margin:0 0 16px; text-align:center; color:var(--ssp-muted); font-size:.9rem; }}
.school-schedule-public .ssp-tabs > input {{ position:absolute; opacity:0; pointer-events:none; }}
.school-schedule-public .ssp-tab-labels {{ display:flex; flex-wrap:wrap; gap:8px; margin:16px 0; }}
.school-schedule-public .ssp-tab-labels label {{ padding:9px 14px; border:1px solid var(--ssp-border); border-radius:6px; background:var(--ssp-soft); cursor:pointer; font-weight:700; }}
.school-schedule-public .ssp-panel {{ display:none; }}
#ssp-tab-sections:checked ~ .ssp-tab-labels label[for="ssp-tab-sections"],
#ssp-tab-teachers:checked ~ .ssp-tab-labels label[for="ssp-tab-teachers"],
#ssp-tab-all-teachers:checked ~ .ssp-tab-labels label[for="ssp-tab-all-teachers"],
#ssp-tab-days:checked ~ .ssp-tab-labels label[for="ssp-tab-days"],
#ssp-tab-week:checked ~ .ssp-tab-labels label[for="ssp-tab-week"] {{ background:#111827; color:#fff; }}
#ssp-tab-sections:checked ~ .ssp-panels .ssp-panel-sections,
#ssp-tab-teachers:checked ~ .ssp-panels .ssp-panel-teachers,
#ssp-tab-all-teachers:checked ~ .ssp-panels .ssp-panel-all-teachers,
#ssp-tab-days:checked ~ .ssp-panels .ssp-panel-days,
#ssp-tab-week:checked ~ .ssp-panels .ssp-panel-week {{ display:block; }}
.school-schedule-public .ssp-scroll {{ width:100%; overflow-x:auto; margin:10px 0 18px; }}
.school-schedule-public .ssp-table {{ border-collapse:collapse; width:100%; min-width:720px; background:var(--ssp-bg); }}
.school-schedule-public .ssp-wide {{ min-width:980px; }}
.school-schedule-public .ssp-all-teachers {{ min-width:1900px; table-layout:fixed; }}
.school-schedule-public th, .school-schedule-public td {{ border:1px solid var(--ssp-border); padding:5px; text-align:center; vertical-align:middle; }}
	.school-schedule-public th {{ background:var(--ssp-soft); font-weight:800; }}
	.school-schedule-public .ssp-name {{ width:180px; min-width:180px; text-align:left; background:#fff; position:sticky; left:0; z-index:2; }}
	.school-schedule-public .ssp-period {{ white-space:nowrap; }}
	.school-schedule-public .ssp-period span {{ display:block; }}
	.school-schedule-public .ssp-period small {{ display:block; font-size:.68rem; color:var(--ssp-muted); line-height:1.1; }}
	.school-schedule-public .ssp-day {{ white-space:nowrap; }}
.school-schedule-public .ssp-empty {{ background:#fff; min-height:38px; }}
.school-schedule-public .ssp-lesson {{ --ssp-lesson-accent:var(--ssp-light-accent); --ssp-lesson-surface:var(--ssp-light-surface); --ssp-lesson-foreground:var(--ssp-light-foreground); color:var(--ssp-lesson-foreground); background:var(--ssp-lesson-surface); border-left:3px solid var(--ssp-lesson-accent); padding:3px; line-height:1.05; min-height:30px; display:flex; flex-direction:column; justify-content:center; gap:2px; }}
.school-schedule-public .ssp-subject-cue {{ font-size:.62rem; font-weight:700; color:var(--ssp-lesson-accent); }}
.school-schedule-public .ssp-lesson + .ssp-lesson {{ border-top:1px solid #9ca3af; margin-top:4px; padding-top:4px; }}
.school-schedule-public .ssp-lesson strong {{ display:block; font-size:.92rem; }}
.school-schedule-public .ssp-lesson small {{ display:block; font-size:.68rem; color:inherit; overflow-wrap:anywhere; }}
@media (prefers-color-scheme:dark) {{ .school-schedule-public .ssp-lesson {{ --ssp-lesson-accent:var(--ssp-dark-accent); --ssp-lesson-surface:var(--ssp-dark-surface); --ssp-lesson-foreground:var(--ssp-dark-foreground); }} }}
@media (prefers-contrast:more) {{ .school-schedule-public .ssp-lesson {{ --ssp-lesson-accent:var(--ssp-light-hc-accent); border-left-width:5px; }} }}
@media (prefers-color-scheme:dark) and (prefers-contrast:more) {{ .school-schedule-public .ssp-lesson {{ --ssp-lesson-accent:var(--ssp-dark-hc-accent); }} }}
@media print {{ .school-schedule-public .ssp-lesson {{ --ssp-lesson-accent:var(--ssp-light-accent); --ssp-lesson-surface:var(--ssp-light-surface); --ssp-lesson-foreground:var(--ssp-light-foreground); print-color-adjust:exact; }} }}
.school-schedule-public .ssp-details {{ border:1px solid #d1d5db; border-radius:6px; margin:8px 0; padding:0; }}
.school-schedule-public .ssp-details summary {{ padding:10px 12px; font-weight:800; cursor:pointer; background:#f9fafb; }}
.school-schedule-public .ssp-details > *:not(summary) {{ margin-left:12px; margin-right:12px; }}
{group_css}</style>
<h2>{_escape(input_data.school_name)}</h2>
<p class="ssp-updated">Ωρολόγιο πρόγραμμα · Τελευταία ενημέρωση: {_escape(updated_at)}</p>
<div class="ssp-tabs">
<input type="radio" id="ssp-tab-sections" name="ssp-tabs" checked>
{group_input}<input type="radio" id="ssp-tab-teachers" name="ssp-tabs">
<input type="radio" id="ssp-tab-all-teachers" name="ssp-tabs">
<input type="radio" id="ssp-tab-days" name="ssp-tabs">
<input type="radio" id="ssp-tab-week" name="ssp-tabs">
<div class="ssp-tab-labels">
<label for="ssp-tab-sections">Ανά Τμήμα</label>
{group_label}<label for="ssp-tab-teachers">Ανά Εκπαιδευτικό</label>
<label for="ssp-tab-all-teachers">Συνολικό Πρόγραμμα Εκπαιδευτικών</label>
<label for="ssp-tab-days">Ανά Ημέρα</label>
<label for="ssp-tab-week">Συνολικό Εβδομάδας</label>
</div>
<div class="ssp-panels">
<section class="ssp-panel ssp-panel-sections">{_details_panel(section_items)}</section>
{group_panel}<section class="ssp-panel ssp-panel-teachers">{_details_panel(teacher_items)}</section>
<section class="ssp-panel ssp-panel-all-teachers">{_render_all_teachers_table(teacher_weeks, teachers, day_labels, periods_per_day)}</section>
<section class="ssp-panel ssp-panel-days">{_details_panel(day_items)}</section>
<section class="ssp-panel ssp-panel-week">{_render_week_by_sections_table(section_weeks, sections, day_labels, periods_per_day)}</section>
</div>
</div>
{staffing_footer}
</div>
""".strip()
