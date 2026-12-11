from __future__ import annotations

import html
from datetime import datetime
from typing import Any, Optional

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from src.data_models import Day
from src.services.period_times import (
    inline_period_label,
    period_windows as standard_period_windows,
)
from src.state_manager import StateManager


DAY_LABELS = {
    Day.MONDAY.value: "Δευτέρα",
    Day.TUESDAY.value: "Τρίτη",
    Day.WEDNESDAY.value: "Τετάρτη",
    Day.THURSDAY.value: "Πέμπτη",
    Day.FRIDAY.value: "Παρασκευή",
}
DAY_BY_WEEKDAY = {
    0: Day.MONDAY.value,
    1: Day.TUESDAY.value,
    2: Day.WEDNESDAY.value,
    3: Day.THURSDAY.value,
    4: Day.FRIDAY.value,
}


def _day_values(state_manager: StateManager) -> list[str]:
    days = list(getattr(state_manager.data.schedule_frame, "days", []) or [])
    if not days:
        days = [Day(value) for value in Day.list()]
    return [day.value if hasattr(day, "value") else str(day) for day in days]


def _period_values(state_manager: StateManager) -> list[int]:
    period_count = int(getattr(state_manager.data.schedule_frame, "periods_per_day", 7) or 7)
    return list(range(1, period_count + 1))


def _period_windows(
    now: datetime,
    period_values: list[int],
    first_period=None,
    lesson_minutes: int | None = None,
    break_minutes: int | None = None,
) -> list[tuple[int, datetime, datetime]]:
    return standard_period_windows(now.date(), period_values)


def _current_period(
    now: datetime,
    day_values: list[str],
    period_values: list[int],
    first_period=None,
    lesson_minutes: int | None = None,
    break_minutes: int | None = None,
) -> tuple[Optional[str], Optional[int], str]:
    day_value = DAY_BY_WEEKDAY.get(now.weekday())
    if day_value not in day_values:
        return None, None, "Σήμερα δεν υπάρχει ημέρα διδασκαλίας στο πρόγραμμα."

    windows = _period_windows(now, period_values, first_period, lesson_minutes, break_minutes)
    for period, start, end in windows:
        if start <= now < end:
            return day_value, period, f"{start.strftime('%H:%M')} - {end.strftime('%H:%M')}"

    if windows and now < windows[0][1]:
        return day_value, None, f"Πριν την 1η ώρα ({windows[0][1].strftime('%H:%M')})."
    if windows and now >= windows[-1][2]:
        return day_value, None, f"Μετά το τέλος της τελευταίας ώρας ({windows[-1][2].strftime('%H:%M')})."
    return day_value, None, "Διάλειμμα ή κενό ανάμεσα σε διδακτικές ώρες."


def _label_by_id(items: list[Any], fallback_field: str = "id") -> dict[str, str]:
    labels = {}
    for item in list(items or []):
        item_id = str(getattr(item, "id", "") or "").strip()
        if not item_id:
            continue
        name = str(getattr(item, "name", "") or "").strip()
        labels[item_id] = name or str(getattr(item, fallback_field, item_id) or item_id)
    return labels


def _room_label(room_id: Optional[str], room_by_id: dict[str, str]) -> str:
    if not room_id:
        return "Δεν έχει οριστεί"
    room_name = room_by_id.get(str(room_id), str(room_id))
    return f"{room_name} ({room_id})" if room_name != str(room_id) else str(room_id)


def _free_teacher_rows(state_manager: StateManager) -> list[dict[str, str]]:
    teachers = list(state_manager.data.teachers or [])
    teacher_by_id = _label_by_id(teachers)

    rows = [
        {
            "Καθηγητής": teacher_by_id.get(str(teacher.id), str(teacher.id)),
            "Κατάσταση": "Δεν έχει μάθημα",
            "Τμήμα": "-",
            "Μάθημα": "-",
            "Αίθουσα": "-",
            "Σημείωση": "",
        }
        for teacher in teachers
    ]
    return sorted(rows, key=lambda row: row["Καθηγητής"])


def _live_rows(state_manager: StateManager, day_value: Optional[str], period: Optional[int]) -> list[dict[str, str]]:
    if not day_value or period is None:
        return _free_teacher_rows(state_manager)

    teachers = list(state_manager.data.teachers or [])
    teacher_by_id = _label_by_id(teachers)
    subject_by_id = _label_by_id(list(state_manager.data.subjects or []))
    section_by_id = _label_by_id(list(state_manager.data.sections or []))
    room_by_id = _label_by_id(list(state_manager.data.rooms or []))
    requirement_by_id = {
        str(requirement.id): requirement
        for requirement in list(state_manager.data.teaching_requirements or [])
    }

    scheduled_by_teacher: dict[str, list[dict[str, str]]] = {}
    for entry in list(state_manager.data.base_schedule.entries() or []):
        entry_day = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
        if entry_day != day_value or int(entry.slot.period) != int(period):
            continue

        requirement = requirement_by_id.get(str(entry.assignment_id))
        section_id = str(getattr(entry, "section_id", "") or getattr(requirement, "section_id", "") or "")
        subject_id = str(getattr(entry, "subject_id", "") or getattr(requirement, "subject_id", "") or "")
        room_id = str(getattr(entry, "room_id", "") or getattr(requirement, "room_id", "") or "") or None
        base_record = {
            "Κατάσταση": "Σε μάθημα",
            "Τμήμα": section_by_id.get(section_id, section_id),
            "Μάθημα": subject_by_id.get(subject_id, subject_id),
            "Αίθουσα": _room_label(room_id, room_by_id),
            "Σημείωση": "",
        }

        for teacher_id, note in (
            (str(getattr(entry, "teacher_id", "") or ""), ""),
            (str(getattr(entry, "co_teacher_id", "") or ""), "Συνδιδασκαλία"),
        ):
            if not teacher_id:
                continue
            record = dict(base_record)
            record["Σημείωση"] = note
            scheduled_by_teacher.setdefault(teacher_id, []).append(record)

    rows = []
    all_teacher_ids = [str(teacher.id) for teacher in teachers]
    known_teacher_ids = set(all_teacher_ids)
    all_teacher_ids.extend(
        teacher_id
        for teacher_id in scheduled_by_teacher.keys()
        if teacher_id not in known_teacher_ids
    )

    for teacher_id in all_teacher_ids:
        teacher_name = teacher_by_id.get(teacher_id, teacher_id)
        records = scheduled_by_teacher.get(teacher_id, [])
        if not records:
            rows.append(
                {
                    "Καθηγητής": teacher_name,
                    "Κατάσταση": "Δεν έχει μάθημα",
                    "Τμήμα": "-",
                    "Μάθημα": "-",
                    "Αίθουσα": "-",
                    "Σημείωση": "",
                }
            )
            continue
        status = "Διπλή ανάθεση" if len(records) > 1 else records[0]["Κατάσταση"]
        for record in records:
            rows.append({"Καθηγητής": teacher_name, **record, "Κατάσταση": status})

    return sorted(rows, key=lambda row: (row["Κατάσταση"] != "Σε μάθημα", row["Καθηγητής"], row["Αίθουσα"]))


def _install_auto_refresh(seconds: int) -> None:
    safe_seconds = max(int(seconds or 30), 10)
    components.html(
        f"""
        <script>
        window.setTimeout(function() {{
          try {{ window.parent.location.reload(); }} catch (e) {{}}
        }}, {safe_seconds * 1000});
        </script>
        """,
        height=0,
        width=0,
    )


def _render_live_table(rows: list[dict[str, str]]) -> None:
    table_rows = []
    for row in rows:
        status = row["Κατάσταση"]
        status_class = "active" if status == "Σε μάθημα" else ("conflict" if status == "Διπλή ανάθεση" else "free")
        table_rows.append(
            "<tr>"
            f'<td class="teacher">{html.escape(row["Καθηγητής"])}</td>'
            f'<td><span class="live-chip {status_class}">{html.escape(status)}</span></td>'
            f'<td>{html.escape(row["Αίθουσα"])}</td>'
            f'<td>{html.escape(row["Τμήμα"])}</td>'
            f'<td>{html.escape(row["Μάθημα"])}</td>'
            f'<td>{html.escape(row["Σημείωση"])}</td>'
            "</tr>"
        )

    st.markdown(
        """
        <style>
        .live-table {
            width: 100%;
            border-collapse: separate;
            border-spacing: 0;
            overflow: hidden;
            border: 1px solid rgba(127, 127, 127, 0.18);
            border-radius: 8px;
        }
        .live-table th {
            text-align: left;
            font-size: 0.78rem;
            color: var(--text-secondary);
            font-weight: 650;
            padding: 0.7rem 0.75rem;
            border-bottom: 1px solid rgba(127, 127, 127, 0.18);
            background: rgba(127, 127, 127, 0.06);
        }
        .live-table td {
            padding: 0.72rem 0.75rem;
            border-bottom: 1px solid rgba(127, 127, 127, 0.12);
            vertical-align: middle;
        }
        .live-table tr:last-child td {
            border-bottom: none;
        }
        .live-table .teacher {
            font-weight: 650;
        }
        .live-chip {
            display: inline-flex;
            align-items: center;
            min-height: 1.65rem;
            padding: 0 0.65rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
            white-space: nowrap;
        }
        .live-chip.active {
            color: #0f6b2b;
            background: rgba(52, 199, 89, 0.18);
        }
        .live-chip.free {
            color: #5e6167;
            background: rgba(127, 127, 127, 0.12);
        }
        .live-chip.conflict {
            color: #9f3b00;
            background: rgba(255, 149, 0, 0.18);
        }
        </style>
        """
        + """
        <table class="live-table">
          <thead>
            <tr>
              <th>Καθηγητής</th>
              <th>Κατάσταση</th>
              <th>Αίθουσα</th>
              <th>Τμήμα</th>
              <th>Μάθημα</th>
              <th>Σημείωση</th>
            </tr>
          </thead>
          <tbody>
        """
        + "".join(table_rows)
        + "</tbody></table>",
        unsafe_allow_html=True,
    )


def _current_mode_has_active_slot(detected_day: Optional[str], detected_period: Optional[int]) -> bool:
    return bool(detected_day) and detected_period is not None


def render_live_page(state_manager: StateManager) -> None:
    st.header("Live")
    st.caption("Ζωντανή εικόνα καθηγητών ανά διδακτική ώρα, αίθουσα, τμήμα και μάθημα.")

    entries = list(state_manager.data.base_schedule.entries() or [])
    if not entries:
        st.warning("Δεν υπάρχει αποθηκευμένο εβδομαδιαίο πρόγραμμα. Δημιουργήστε ή αποδεχτείτε πρώτα πρόγραμμα από τη σελίδα Πρόγραμμα.")
        return

    day_values = _day_values(state_manager)
    period_values = _period_values(state_manager)
    now = datetime.now()

    with st.expander("Ρυθμίσεις Live", expanded=False):
        st.caption("Ωράριο διδακτικών ωρών")
        st.write(" · ".join(inline_period_label(period) for period in period_values))
        settings_cols = st.columns(1)
        with settings_cols[0]:
            refresh_seconds = st.number_input("Ανανέωση", min_value=10, max_value=300, value=30, step=10, key="live_refresh_seconds")

    auto_refresh = st.toggle("Αυτόματη ανανέωση", value=True, key="live_auto_refresh")
    if auto_refresh:
        _install_auto_refresh(int(refresh_seconds))

    detected_day, detected_period, detected_label = _current_period(
        now,
        day_values,
        period_values,
    )

    mode = st.radio(
        "Προβολή",
        ["Τρέχουσα ώρα", "Χειροκίνητη επιλογή"],
        horizontal=True,
        key="live_mode",
    )

    if mode == "Τρέχουσα ώρα" and _current_mode_has_active_slot(detected_day, detected_period):
        selected_day = detected_day
        selected_period = detected_period
    elif mode == "Χειροκίνητη επιλογή":
        manual_cols = st.columns([1.2, 1])
        day_index = day_values.index(detected_day) if detected_day in day_values else 0
        with manual_cols[0]:
            selected_day = st.selectbox(
                "Ημέρα",
                options=day_values,
                index=day_index,
                format_func=lambda value: DAY_LABELS.get(value, value),
                key="live_manual_day",
            )
        with manual_cols[1]:
            selected_period = st.selectbox(
                "Ώρα",
                options=period_values,
                index=period_values.index(detected_period) if detected_period in period_values else 0,
                format_func=inline_period_label,
                key="live_manual_period",
            )
    else:
        selected_day = detected_day
        selected_period = None
        st.info(detected_label)

    rows = _live_rows(state_manager, selected_day, int(selected_period) if selected_period is not None else None)
    active_count = sum(1 for row in rows if row["Κατάσταση"] in {"Σε μάθημα", "Διπλή ανάθεση"})
    free_count = sum(1 for row in rows if row["Κατάσταση"] == "Δεν έχει μάθημα")
    room_count = len({row["Αίθουσα"] for row in rows if row["Αίθουσα"] not in {"-", "Δεν έχει οριστεί"}})

    status_cols = st.columns(4)
    status_cols[0].metric("Ημέρα", DAY_LABELS.get(selected_day, selected_day) if selected_day else "Κλειστό")
    status_cols[1].metric("Ώρα", inline_period_label(selected_period) if selected_period is not None else "-")
    status_cols[2].metric("Σε μάθημα", active_count)
    status_cols[3].metric("Αίθουσες", room_count)
    st.caption(f"Τελευταία ενημέρωση: {now.strftime('%H:%M:%S')} | {detected_label}")

    filter_cols = st.columns([1.4, 1])
    with filter_cols[0]:
        query = st.text_input("Αναζήτηση καθηγητή", placeholder="π.χ. Παπαδόπουλος", key="live_teacher_search")
    with filter_cols[1]:
        only_active = st.checkbox("Μόνο όσοι έχουν μάθημα", value=False, key="live_only_active")

    filtered_rows = rows
    if only_active:
        filtered_rows = [row for row in filtered_rows if row["Κατάσταση"] in {"Σε μάθημα", "Διπλή ανάθεση"}]
    if query.strip():
        normalized_query = query.casefold().strip()
        filtered_rows = [row for row in filtered_rows if normalized_query in row["Καθηγητής"].casefold()]

    if not filtered_rows:
        st.info("Δεν βρέθηκαν καθηγητές με αυτά τα φίλτρα.")
    else:
        _render_live_table(filtered_rows)

    with st.expander("Προβολή ανά αίθουσα", expanded=False):
        room_rows = [
            row
            for row in rows
            if row["Κατάσταση"] in {"Σε μάθημα", "Διπλή ανάθεση"}
        ]
        room_rows.sort(key=lambda row: (row["Αίθουσα"], row["Καθηγητής"]))
        if room_rows:
            st.dataframe(
                pd.DataFrame(room_rows)[["Αίθουσα", "Καθηγητής", "Τμήμα", "Μάθημα", "Σημείωση"]],
                hide_index=True,
                width="stretch",
            )
        else:
            st.info("Δεν υπάρχουν ενεργά μαθήματα για αυτή την ώρα.")

    if free_count:
        st.caption(f"{free_count} καθηγητές δεν έχουν μάθημα στην επιλεγμένη ώρα.")
