from __future__ import annotations

import html
import uuid
from typing import Optional, Set

import pandas as pd
import streamlit as st
from src.assistant_actions import apply_assistant_intent
from src.components.dnd_bridge import dnd_bridge
from src.data_models import (
    ConstraintType,
    Day,
    EmergencyPlan,
    ReplanningRequest,
    TeacherConstraint,
    WeeklySchedule,
)
from src.domain.constraints import SUPPORTED_CONSTRAINT_TYPES_BY_SCOPE
from src.nlp_engine import (
    CodexAssistantNLP,
    NLPConfigurationError,
    NLPDependencyError,
    NLPInferenceError,
)
from src.services.schedule_entry_editor import (
    apply_manual_schedule_move,
    map_assignment_section_for_view as map_assignment_section_for_view_service,
    map_assignment_sections_for_view as map_assignment_sections_for_view_service,
)
from src.services.period_times import export_period_label, period_time_range
from src.services.schedule_archive import (
    archive_base_schedule,
    archive_emergency_plan,
    list_schedule_archives,
    restore_base_schedule_archive,
    restore_emergency_plan_archive,
)
from src.solver_engine import SchoolScheduler, SolverDependencyError, apply_solution_to_input
from src.services.preference_scorer import explain_preference_fit
from src.state_manager import StateManager
from src.greek_curriculum import get_default_hours
from src.solvers.common import build_solve_result
from src.teaching_group_logic import (
    build_sections_by_id,
    effective_section_hours,
    is_teaching_group_section,
)
from src.ui.table_help import day_schedule_column_config, help_text
from src.split_language_logic import (
    get_base_section_id,
    get_split_language_code,
)
from src.utils import filter_general_sections, is_foreign_language_section

def _extract_split_language_code(section_id: str) -> Optional[str]:
    return get_split_language_code(section_id)


def _base_section_id_for_display(section_id: str, section_name: str = "") -> str:
    return get_base_section_id(section_id, section_name)


def _map_assignment_sections_for_view(input_data, section_id: str, visible_section_ids: Set[str]) -> list[str]:
    return map_assignment_sections_for_view_service(input_data, section_id, {str(item) for item in visible_section_ids})


def _subject_with_split_tag(subject_name: str, raw_section_id: str, mapped_section_id: str) -> str:
    if str(raw_section_id) == str(mapped_section_id):
        return subject_name
    lang = _extract_split_language_code(raw_section_id)
    if lang:
        return f"{subject_name} [{lang}]"
    return subject_name


def _schedule_entries_by_assignment(schedule_source) -> dict[str, list[dict]]:
    if schedule_source is None:
        return {}
    if isinstance(schedule_source, dict):
        return {str(key): list(value or []) for key, value in schedule_source.items()}

    schedule = getattr(schedule_source, "schedule", schedule_source)
    scheduled_assignments = getattr(schedule, "scheduled_assignments", None)
    if scheduled_assignments is None:
        legacy_slots = getattr(schedule_source, "assignment_slots", None)
        if isinstance(legacy_slots, dict):
            return {str(key): list(value or []) for key, value in legacy_slots.items()}
        return {}

    entries_by_assignment: dict[str, list[dict]] = {}
    for scheduled in scheduled_assignments:
        assignment_id = str(getattr(scheduled, "requirement_id", "") or "")
        if not assignment_id:
            continue
        entries_by_assignment[assignment_id] = []
        for entry in getattr(scheduled, "entries", []) or []:
            slot = getattr(entry, "slot", None)
            day = getattr(slot, "day", None)
            period = getattr(slot, "period", None)
            if day is None or period in (None, ""):
                continue
            entries_by_assignment[assignment_id].append(
                {
                    "day": day.value if hasattr(day, "value") else str(day),
                    "period": int(period),
                    "room_id": getattr(entry, "room_id", None),
                    "co_teacher_id": getattr(entry, "co_teacher_id", None),
                }
            )
    return entries_by_assignment


def _inline_solver_diagnostics(diagnostics: list[str], *, limit: int = 5) -> list[str]:
    prioritized: list[str] = []
    deferred: list[str] = []
    for diag in diagnostics or []:
        text = str(diag or "").strip()
        if not text:
            continue
        if text.startswith("Applied parallel same-time sync on") or text.startswith("Preference fit score"):
            deferred.append(text)
            continue
        prioritized.append(text)
    ordered = prioritized + deferred
    seen: set[str] = set()
    compact: list[str] = []
    for text in ordered:
        if text in seen:
            continue
        seen.add(text)
        compact.append(text)
        if len(compact) >= limit:
            break
    return compact


def _build_day_schedule_dataframe(input_data, schedule_source, day_key: str) -> pd.DataFrame:
    periods_per_day = int(input_data.periods_per_day or 0)
    visible_sections = filter_general_sections(input_data.sections) or list(input_data.sections)

    section_ids = [section.id for section in visible_sections]
    section_name_by_id = {section.id: section.name for section in input_data.sections}
    visible_section_ids = {str(section_id) for section_id in section_ids}
    assignment_by_id = {assignment.id: assignment for assignment in input_data.assignments}
    subject_name_by_id = {subject.id: subject.name for subject in input_data.subjects}
    teacher_name_by_id = {teacher.id: teacher.name for teacher in input_data.teachers}
    assignment_slots = _schedule_entries_by_assignment(schedule_source)

    rows = []
    for period in range(1, periods_per_day + 1):
        row = {"Ώρα": f"{period}"}
        for section_id in section_ids:
            row[section_name_by_id.get(section_id, section_id)] = "—"

        for assignment_id, entries in assignment_slots.items():
            assignment = assignment_by_id.get(assignment_id)
            if not assignment:
                continue

            mapped_section_ids = _map_assignment_sections_for_view(
                input_data,
                assignment.section_id,
                visible_section_ids,
            )
            if not mapped_section_ids:
                continue

            for entry in entries:
                if entry.get("day") != day_key:
                    continue
                try:
                    entry_period = int(entry.get("period"))
                except Exception:
                    continue
                if entry_period != period:
                    continue
                subject_name = subject_name_by_id.get(assignment.subject_id, assignment.subject_id)
                teacher_name = teacher_name_by_id.get(assignment.teacher_id, assignment.teacher_id)
                for mapped_section_id in mapped_section_ids:
                    section_col = section_name_by_id.get(mapped_section_id, mapped_section_id)
                    subject_label = _subject_with_split_tag(subject_name, assignment.section_id, mapped_section_id)
                    if is_teaching_group_section(next((section for section in input_data.sections if str(section.id) == str(assignment.section_id)), None)):
                        group_name = next(
                            (section.name for section in input_data.sections if str(section.id) == str(assignment.section_id)),
                            assignment.section_id,
                        )
                        subject_label = f"{subject_label} [{group_name}]"
                    current_value = row.get(section_col, "—")
                    lesson_text = f"{subject_label} ({teacher_name})"
                    if current_value and current_value != "—":
                        row[section_col] = f"{current_value} | {lesson_text}"
                    else:
                        row[section_col] = lesson_text
        rows.append(row)

    if not rows:
        return pd.DataFrame(columns=["Ώρα"])

    return pd.DataFrame(rows)


def _safe_day(day_value):
    if isinstance(day_value, Day):
        return day_value
    try:
        return Day(day_value)
    except Exception:
        return None


def _title_attr(message: str) -> str:
    return html.escape(message, quote=True)


def _period_help_text(period: int) -> str:
    return help_text(export_period_label(period), "Η διδακτική ώρα της ημέρας")


def _period_label_html(period: int, *, prefix: str | None = "Ώρα") -> str:
    label = f"{prefix} {period}".strip() if prefix else f"{period}η"
    return (
        f'<span class="period-label-main">{html.escape(label)}</span>'
        f'<span class="period-label-time">{html.escape(period_time_range(period))}</span>'
    )


def render_schedule_page(state_manager: StateManager):
    st.header("📅 Πρόγραμμα")
    st.caption("Χειροκίνητη προβολή + αυτόματη δημιουργία προγράμματος με OR-Tools primary solver και greedy fallback.")

    # --- Quick Global Export ---
    with st.expander("📤 Γρήγορη Εξαγωγή Δεδομένων (Excel)", expanded=False):
        c_exp1, c_exp2, c_exp3 = st.columns(3)
        from src.services.excel_export import export_teachers, export_subjects, export_sections, export_assignments
        with c_exp1:
            if state_manager.data.teachers:
                st.download_button("📄 Καθηγητές", data=export_teachers(state_manager.data), file_name="teachers.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="quick_exp_t")
        with c_exp2:
            if state_manager.data.subjects:
                st.download_button("📄 Μαθήματα", data=export_subjects(state_manager.data), file_name="subjects.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="quick_exp_s")
        with c_exp3:
            if state_manager.data.sections:
                st.download_button("📄 Τμήματα", data=export_sections(state_manager.data), file_name="sections.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="quick_exp_sec")
        if state_manager.data.teaching_requirements:
            st.download_button("📄 Αναθέσεις (Curriculum)", data=export_assignments(state_manager.data), file_name="assignments.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="quick_exp_a", use_container_width=True)

    all_sections = state_manager.data.sections
    subjects = state_manager.data.subjects
    teachers = state_manager.data.teachers
    days = state_manager.data.days
    day_map = {
        "Monday": "Δευτέρα",
        "Tuesday": "Τρίτη",
        "Wednesday": "Τετάρτη",
        "Thursday": "Πέμπτη",
        "Friday": "Παρασκευή",
    }
    day_keys = [d.value if hasattr(d, "value") else str(d) for d in days]
    day_labels = [day_map.get(dk, dk) for dk in day_keys]
    label_by_day_key = {day_keys[i]: day_labels[i] for i in range(len(day_keys))}

    with st.expander("🧠 Scheduling Philosophy", expanded=False):
        memory = state_manager.preference_memory
        weekly_profile = memory.weekly_schedule_profile
        replanning_profile = memory.replanning_profile
        st.write(f"Σύνολο αξιολογήσεων κανονικού προγράμματος: {weekly_profile.review_count}")
        st.write(f"Σύνολο αξιολογήσεων έκτακτου προγραμματισμού: {replanning_profile.review_count}")
        if weekly_profile.objective_weights:
            st.write("Ενεργά learned weights (weekly):")
            for key, value in sorted(weekly_profile.objective_weights.items()):
                st.write(f"- {key}: {value:.2f}")
        if weekly_profile.preferred_metrics:
            st.write("Preferred metrics από υψηλές αξιολογήσεις:")
            for key, value in sorted(weekly_profile.preferred_metrics.items()):
                st.write(f"- {key}: {value:.3f}")
        if memory.reviews:
            st.write("Τελευταίες αξιολογήσεις:")
            for review in memory.reviews[-5:][::-1]:
                st.write(f"- {review.schedule_kind} | rating={review.rating} | {review.comment or 'χωρίς σχόλιο'}")

    for key, default in {
        "schedule_ai_engine": None,
        "schedule_ai_engine_error": None,
        "schedule_ai_engine_model_path": "",
        "base_candidate_data": None,
        "base_candidate_result": None,
        "base_candidate_feedback_history": [],
        "emergency_candidate_data": None,
        "emergency_candidate_result": None,
        "emergency_candidate_day_key": None,
        "emergency_candidate_absent_ids": [],
        "emergency_candidate_unavailable_room_ids": [],
        "emergency_candidate_feedback_history": [],
        "last_solver_diagnostics": [],
        "manual_schedule_unsaved_changes": False,
        "manual_schedule_pending_change_count": 0,
    }.items():
        if key not in st.session_state:
            st.session_state[key] = default

    def _clear_base_candidate():
        st.session_state.base_candidate_data = None
        st.session_state.base_candidate_result = None
        st.session_state.base_candidate_feedback_history = []

    def _clear_emergency_candidate():
        st.session_state.emergency_candidate_data = None
        st.session_state.emergency_candidate_result = None
        st.session_state.emergency_candidate_day_key = None
        st.session_state.emergency_candidate_absent_ids = []
        st.session_state.emergency_candidate_unavailable_room_ids = []
        st.session_state.emergency_candidate_feedback_history = []

    def _mark_manual_schedule_unsaved() -> None:
        st.session_state.manual_schedule_unsaved_changes = True
        st.session_state.manual_schedule_pending_change_count = int(
            st.session_state.get("manual_schedule_pending_change_count", 0) or 0
        ) + 1

    def _clear_manual_schedule_unsaved() -> None:
        st.session_state.manual_schedule_unsaved_changes = False
        st.session_state.manual_schedule_pending_change_count = 0

    def _show_archive_record(record) -> None:
        if record is not None:
            st.caption(f"Αυτόματο Excel snapshot: {record.filename}")

    def _archive_base_schedule(action: str, action_label: str, *, schedule=None, source_data=None):
        try:
            return archive_base_schedule(
                source_data or state_manager.data,
                schedule=schedule,
                action=action,
                action_label=action_label,
            )
        except Exception as exc:
            st.warning(f"Δεν μπόρεσα να αποθηκεύσω Excel snapshot κανονικού προγράμματος: {exc}")
            return None

    def _archive_emergency_schedule(plan: EmergencyPlan, action: str, action_label: str, *, source_data=None):
        try:
            return archive_emergency_plan(
                source_data or state_manager.data,
                plan,
                action=action,
                action_label=action_label,
            )
        except Exception as exc:
            st.warning(f"Δεν μπόρεσα να αποθηκεύσω Excel snapshot έκτακτου προγράμματος: {exc}")
            return None

    def _save_manual_schedule_changes():
        should_archive = bool(st.session_state.get("manual_schedule_unsaved_changes"))
        state_manager.save_data(state_manager.data)
        record = None
        if should_archive:
            record = _archive_base_schedule(
                "manual_base_schedule_save",
                "Αποθήκευση χειροκίνητων αλλαγών κανονικού",
                schedule=state_manager.data.base_schedule,
                source_data=state_manager.data,
            )
        _clear_manual_schedule_unsaved()
        return record

    def _clear_saved_base_schedule():
        _archive_base_schedule(
            "before_delete_base_schedule",
            "Αρχειοθέτηση πριν τη διαγραφή κανονικού",
        )
        # Clear base schedule and sync models
        state_manager.data.base_schedule = WeeklySchedule(scheduled_assignments=[])
        state_manager.data.sync_legacy_from_core()
        
        # Clear state candidates
        _clear_base_candidate()
        _clear_emergency_candidate()
        _clear_manual_schedule_unsaved()
        st.session_state.last_solver_diagnostics = []
        
        # Save to disk
        state_manager.save_data(state_manager.data)

    def _render_base_schedule_restore():
        with st.expander("🔁 Επαναφόρτωση / Επαναφορά Κανονικού από Excel", expanded=False):
            archives = list_schedule_archives(kind="base")
            if not archives:
                st.caption("Δεν υπάρχουν ακόμη αποθηκευμένα Excel snapshots κανονικού προγράμματος.")
                return

            selected_archive = st.selectbox(
                "Επιλογή αποθηκευμένου κανονικού προγράμματος",
                options=archives,
                format_func=lambda record: record.display_label(),
                key="base_schedule_archive_restore_select",
            )
            st.caption(f"Αρχείο: {selected_archive.path}")
            if st.button("Επαναφορά Κανονικού Προγράμματος", key="restore_base_schedule_archive_btn", use_container_width=True):
                try:
                    restored_data = restore_base_schedule_archive(state_manager.data, selected_archive.path)
                    state_manager.save_data(restored_data)
                    _clear_manual_schedule_unsaved()
                    _clear_base_candidate()
                    _clear_emergency_candidate()
                    record = _archive_base_schedule(
                        "restored_base_schedule",
                        "Επαναφορά κανονικού από Excel",
                        schedule=state_manager.data.base_schedule,
                        source_data=state_manager.data,
                    )
                    st.success("Το κανονικό πρόγραμμα επαναφέρθηκε από το επιλεγμένο Excel.")
                    _show_archive_record(record)
                    st.rerun()
                except Exception as exc:
                    st.error(f"Αποτυχία επαναφοράς κανονικού προγράμματος: {exc}")

    def _render_emergency_schedule_restore():
        with st.expander("🔁 Επαναφόρτωση / Επαναφορά Έκτακτου από Excel", expanded=False):
            archives = list_schedule_archives(kind="emergency")
            if not archives:
                st.caption("Δεν υπάρχουν ακόμη αποθηκευμένα Excel snapshots έκτακτου προγράμματος.")
                return

            selected_archive = st.selectbox(
                "Επιλογή αποθηκευμένου έκτακτου προγράμματος",
                options=archives,
                format_func=lambda record: record.display_label(),
                key="emergency_schedule_archive_restore_select",
            )
            st.caption(f"Αρχείο: {selected_archive.path}")
            if st.button("Επαναφορά Έκτακτου Προγράμματος", key="restore_emergency_schedule_archive_btn", use_container_width=True):
                try:
                    restored_data, restored_plan = restore_emergency_plan_archive(state_manager.data, selected_archive.path)
                    state_manager.save_data(restored_data)
                    _clear_emergency_candidate()
                    record = _archive_emergency_schedule(
                        restored_plan,
                        "restored_emergency_schedule",
                        "Επαναφορά έκτακτου από Excel",
                        source_data=state_manager.data,
                    )
                    st.success(f"Το έκτακτο πρόγραμμα {restored_plan.id} επαναφέρθηκε από το επιλεγμένο Excel.")
                    _show_archive_record(record)
                    st.rerun()
                except Exception as exc:
                    st.error(f"Αποτυχία επαναφοράς έκτακτου προγράμματος: {exc}")

    def _build_fresh_base_candidate():
        candidate_data = state_manager.data.model_copy(deep=True)
        candidate_data.sync_core_from_legacy()
        candidate_data.base_schedule = WeeklySchedule()
        candidate_data.sync_legacy_from_core()
        candidate_data.sync_core_from_legacy()
        return candidate_data

    def _get_schedule_ai_engine():
        return CodexAssistantNLP()

    def _interpret_review_feedback(comment: str, rating: int):
        if not str(comment or "").strip():
            return None
        engine = _get_schedule_ai_engine()
        if engine is None:
            return None
        try:
            return engine.parse_preference_feedback(comment=str(comment).strip(), rating=int(rating))
        except Exception:
            return None

    def _run_solver(candidate_data, profile_kind: str = "base", replanning_request=None):
        can_solve, diagnostics = state_manager.can_solve(input_data=candidate_data)
        if not can_solve:
            return None, ["Αποτυχία pre-solve validation."] + diagnostics

        try:
            preference_profile = (
                state_manager.preference_memory.replanning_profile
                if profile_kind == "emergency"
                else state_manager.preference_memory.weekly_schedule_profile
            )
            scheduler = SchoolScheduler(
                candidate_data,
                preference_profile=preference_profile,
                replanning_request=replanning_request,
            )
            solve_result = scheduler.solve()
        except SolverDependencyError as exc:
            return None, [str(exc)]
        except Exception as exc:
            return None, [f"Αποτυχία solver: {exc}"]

        all_diagnostics = list(diagnostics) + list(solve_result.diagnostics)
        if not solve_result.feasible:
            all_diagnostics.append("Δεν βρέθηκε εφικτή λύση.")
        return solve_result, all_diagnostics

    st.subheader("⚙️ Περιορισμοί και Κανόνες")
    with st.expander("Προβολή / Αλλαγή Περιορισμών & Κανόνων", expanded=False):
        teacher_ids = [teacher.id for teacher in teachers]
        subject_ids = [subject.id for subject in state_manager.data.subjects]
        section_ids = [section.id for section in state_manager.data.sections]
        room_ids = [room.id for room in state_manager.data.rooms]
        constraint_rows = []
        for constraint in state_manager.data.constraints:
            day_value = (
                constraint.day.value if isinstance(getattr(constraint, "day", None), Day) else str(getattr(constraint, "day", "") or "")
            )
            periods_text = ",".join(str(period) for period in (getattr(constraint, "periods", None) or []))
            scope = getattr(getattr(constraint, "scope", None), "value", getattr(constraint, "scope", "teacher"))
            constraint_rows.append(
                {
                    "scope": scope,
                    "teacher_id": getattr(constraint, "teacher_id", ""),
                    "subject_id": getattr(constraint, "subject_id", ""),
                    "section_id": getattr(constraint, "section_id", ""),
                    "room_id": getattr(constraint, "room_id", ""),
                    "constraint_type": constraint.constraint_type.value,
                    "day": day_value,
                    "period": getattr(constraint, "period", None),
                    "periods": periods_text,
                    "is_hard": bool(constraint.is_hard),
                    "weight": int(constraint.weight),
                }
            )

        constraints_df = pd.DataFrame(
            constraint_rows,
            columns=["scope", "teacher_id", "subject_id", "section_id", "room_id", "constraint_type", "day", "period", "periods", "is_hard", "weight"],
        )

        edited_constraints_df = st.data_editor(
            constraints_df,
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key="constraints_editor_schedule",
            column_config={
                "scope": st.column_config.SelectboxColumn(
                    "Scope",
                    help="Παράδειγμα: teacher για καθηγητή, subject για μάθημα, section για τμήμα, room για αίθουσα",
                    options=[
                        scope.value
                        for scope, values in SUPPORTED_CONSTRAINT_TYPES_BY_SCOPE.items()
                        if values
                    ],
                    required=True,
                ),
                "teacher_id": st.column_config.SelectboxColumn("Καθηγητής", help="Παράδειγμα: PAPADOPOULOS_N", options=[""] + teacher_ids),
                "subject_id": st.column_config.SelectboxColumn("Μάθημα", help="Παράδειγμα: MATH", options=[""] + subject_ids),
                "section_id": st.column_config.SelectboxColumn("Τμήμα", help="Παράδειγμα: A1", options=[""] + section_ids),
                "room_id": st.column_config.SelectboxColumn("Αίθουσα", help="Παράδειγμα: LAB_PHYS", options=[""] + room_ids),
                "constraint_type": st.column_config.SelectboxColumn(
                    "Τύπος",
                    help="Παράδειγμα: unavailable, room_unavailable, specific_period_off",
                    options=sorted({ct.value for values in SUPPORTED_CONSTRAINT_TYPES_BY_SCOPE.values() for ct in values}),
                    required=True,
                ),
                "day": st.column_config.SelectboxColumn("Ημέρα", help="Παράδειγμα: Monday", options=[""] + day_keys),
                "period": st.column_config.NumberColumn("Περίοδος", help="Παράδειγμα: 1", min_value=1, max_value=12, step=1),
                "periods": st.column_config.TextColumn("Περίοδοι (π.χ. 1,2,3)", help="Παράδειγμα: 1,2,3"),
                "is_hard": st.column_config.CheckboxColumn("Hard", help="Ενεργό αν ο περιορισμός είναι υποχρεωτικός"),
                "weight": st.column_config.NumberColumn("Βάρος", help="Παράδειγμα: 10 ή 50 για soft περιορισμούς", min_value=1, max_value=100, step=1),
            },
        )

        c_constraints_save, c_constraints_info = st.columns([1.2, 2])
        with c_constraints_save:
            if st.button("💾 Αποθήκευση Περιορισμών", key="save_constraints_btn"):
                parsed_constraints = []
                parse_errors = []
                rows = edited_constraints_df.fillna("").to_dict(orient="records")
                for idx, row in enumerate(rows, start=1):
                    scope_value = str(row.get("scope", "teacher") or "teacher").strip().lower()
                    teacher_id = str(row.get("teacher_id", "")).strip()
                    subject_id = str(row.get("subject_id", "")).strip()
                    section_id = str(row.get("section_id", "")).strip()
                    room_id = str(row.get("room_id", "")).strip()
                    constraint_type_raw = str(row.get("constraint_type", "")).strip()
                    if not constraint_type_raw:
                        continue

                    try:
                        constraint_type = ConstraintType(constraint_type_raw)
                    except Exception:
                        parse_errors.append(f"Γραμμή {idx}: μη έγκυρος τύπος '{constraint_type_raw}'.")
                        continue

                    day_raw = str(row.get("day", "")).strip()
                    day_obj = _safe_day(day_raw) if day_raw else None

                    period_obj = None
                    period_raw = row.get("period")
                    if period_raw not in ("", None):
                        try:
                            period_obj = int(period_raw)
                        except Exception:
                            parse_errors.append(f"Γραμμή {idx}: μη έγκυρη period τιμή '{period_raw}'.")
                            continue

                    periods_obj = None
                    periods_raw = str(row.get("periods", "")).strip()
                    if periods_raw:
                        candidate_periods = []
                        for token in periods_raw.split(","):
                            token = token.strip()
                            if not token:
                                continue
                            try:
                                candidate_periods.append(int(token))
                            except Exception:
                                parse_errors.append(f"Γραμμή {idx}: μη έγκυρη τιμή periods '{token}'.")
                                candidate_periods = []
                                break
                        if candidate_periods:
                            periods_obj = sorted(set([p for p in candidate_periods if p > 0]))

                    try:
                        weight_value = int(row.get("weight") or 10)
                    except Exception:
                        weight_value = 10

                    try:
                        if scope_value == "teacher":
                            parsed_constraints.append(
                                TeacherConstraint(
                                    id=f"CTR_UI_{idx}",
                                    teacher_id=teacher_id,
                                    constraint_type=constraint_type,
                                    day=day_obj,
                                    period=period_obj,
                                    periods=periods_obj,
                                    is_hard=bool(row.get("is_hard", True)),
                                    weight=weight_value,
                                )
                            )
                        elif scope_value == "subject":
                            from src.data_models import SubjectConstraint

                            parsed_constraints.append(
                                SubjectConstraint(
                                    id=f"CTR_UI_{idx}",
                                    subject_id=subject_id,
                                    constraint_type=constraint_type,
                                    day=day_obj,
                                    period=period_obj,
                                    periods=periods_obj,
                                    is_hard=bool(row.get("is_hard", True)),
                                    weight=weight_value,
                                )
                            )
                        elif scope_value == "section":
                            from src.data_models import SectionConstraint

                            parsed_constraints.append(
                                SectionConstraint(
                                    id=f"CTR_UI_{idx}",
                                    section_id=section_id,
                                    constraint_type=constraint_type,
                                    day=day_obj,
                                    period=period_obj,
                                    periods=periods_obj,
                                    is_hard=bool(row.get("is_hard", True)),
                                    weight=weight_value,
                                )
                            )
                        elif scope_value == "room":
                            from src.data_models import RoomConstraint

                            parsed_constraints.append(
                                RoomConstraint(
                                    id=f"CTR_UI_{idx}",
                                    room_id=room_id,
                                    constraint_type=constraint_type,
                                    day=day_obj,
                                    period=period_obj,
                                    periods=periods_obj,
                                    is_hard=bool(row.get("is_hard", True)),
                                    weight=weight_value,
                                )
                            )
                        else:
                            from src.data_models import GlobalConstraint

                            parsed_constraints.append(
                                GlobalConstraint(
                                    id=f"CTR_UI_{idx}",
                                    constraint_type=constraint_type,
                                    day=day_obj,
                                    period=period_obj,
                                    periods=periods_obj,
                                    is_hard=bool(row.get("is_hard", True)),
                                    weight=weight_value,
                                )
                            )
                    except Exception as exc:
                        parse_errors.append(f"Γραμμή {idx}: {exc}")

                if parse_errors:
                    st.error("Σφάλματα στην αποθήκευση περιορισμών:")
                    for err in parse_errors:
                        st.write(f"- {err}")
                else:
                    state_manager.data.constraints = parsed_constraints
                    state_manager.save_data(state_manager.data)
                    st.success("Οι περιορισμοί αποθηκεύτηκαν.")
                    st.rerun()
        with c_constraints_info:
            st.caption(
                "Μπορείτε να προσθέσετε/διαγράψετε γραμμές. Οι τιμές αποθηκεύονται σε format που "
                "καταναλώνει άμεσα ο OR-Tools solver."
            )

        st.markdown("#### Κανόνες Solver")
        rules = state_manager.data.solver_rules
        c_rule_1, c_rule_2, c_rule_3 = st.columns(3)
        with c_rule_1:
            enforce_teacher_conflicts = st.checkbox(
                "No overlap καθηγητή", value=rules.enforce_teacher_conflicts, key="rule_teacher_conflicts"
            )
            enforce_section_conflicts = st.checkbox(
                "No overlap τμήματος", value=rules.enforce_section_conflicts, key="rule_section_conflicts"
            )
            enforce_room_conflicts = st.checkbox(
                "No overlap αίθουσας", value=rules.enforce_room_conflicts, key="rule_room_conflicts"
            )
        with c_rule_2:
            enforce_assignment_coverage = st.checkbox(
                "Πλήρης κάλυψη ωρών", value=rules.enforce_assignment_coverage, key="rule_assignment_coverage"
            )
            enforce_max_continuous = st.checkbox(
                "Max συνεχόμενες", value=rules.enforce_max_continuous, key="rule_max_continuous"
            )
            avoid_student_gaps = st.checkbox(
                "Συνεχόμενο πρόγραμμα μαθητών", value=getattr(rules, "avoid_student_gaps", True), key="rule_avoid_student_gaps"
            )
            enforce_lab_compatibility = st.checkbox(
                "Lab compatibility", value=rules.enforce_lab_compatibility, key="rule_lab_compatibility"
            )
        with c_rule_3:
            enforce_teacher_daily_presence = st.checkbox(
                "Καθηγητής κάθε μέρα", value=getattr(rules, "enforce_teacher_daily_presence", True), key="rule_teacher_daily"
            )
            enforce_different_days_short = st.checkbox(
                "Κατανομή όλων των μαθημάτων στην εβδομάδα", value=getattr(rules, "enforce_different_days_for_short_subjects", True), key="rule_diff_days_short"
            )
            max_continuous_hours = st.number_input(
                "Όριο συνεχόμενων",
                min_value=1,
                max_value=8,
                step=1,
                value=int(rules.max_continuous_hours),
                key="rule_max_continuous_hours",
            )
            if st.button("💾 Αποθήκευση Κανόνων", key="save_solver_rules_btn"):
                rules.enforce_teacher_conflicts = enforce_teacher_conflicts
                rules.enforce_section_conflicts = enforce_section_conflicts
                rules.enforce_room_conflicts = enforce_room_conflicts
                rules.enforce_assignment_coverage = enforce_assignment_coverage
                rules.enforce_max_continuous = enforce_max_continuous
                rules.avoid_student_gaps = avoid_student_gaps
                rules.enforce_lab_compatibility = enforce_lab_compatibility
                rules.max_continuous_hours = int(max_continuous_hours)
                rules.enforce_teacher_daily_presence = enforce_teacher_daily_presence
                rules.enforce_different_days_for_short_subjects = enforce_different_days_short
                state_manager.save_data(state_manager.data)
                st.success("Οι κανόνες solver αποθηκεύτηκαν.")
                st.rerun()

        st.markdown("#### Μετατροπή Φυσικής Γλώσσας σε Περιορισμούς/Κανόνες (OpenAI/Codex)")
        nl_constraints_prompt = st.text_area(
            "Περιγράψτε αλλαγή περιορισμών/κανόνων",
            placeholder="π.χ. Ο Παπαδόπουλος να μην έχει 1η ώρα την Τρίτη και αύξησε το max συνεχόμενων ωρών σε 4.",
            key="constraints_rules_nl_prompt",
        )
        if st.button("Μετατροπή με OpenAI/Codex", key="parse_constraints_rules_with_codex"):
            if not nl_constraints_prompt.strip():
                st.warning("Γράψτε πρώτα τι θέλετε να αλλάξει.")
            else:
                engine = _get_schedule_ai_engine()
                if engine is None:
                    st.error(
                        st.session_state.schedule_ai_engine_error
                        or "Χρειάζεται σύνδεση OpenAI/Codex από τις ρυθμίσεις AI Assistant."
                    )
                else:
                    try:
                        intent = engine.parse_intent(
                            user_text=nl_constraints_prompt.strip(),
                            history=[{"role": "user", "content": nl_constraints_prompt.strip()}],
                            state_data=state_manager.data,
                        )
                    except NLPInferenceError as exc:
                        st.error(f"Σφάλμα μετατροπής OpenAI/Codex: {exc}")
                    except Exception as exc:
                        st.error(f"Αποτυχία μετατροπής: {exc}")
                    else:
                        updated_data, execution_result = apply_assistant_intent(state_manager.data, intent)
                        if execution_result.needs_clarification:
                            st.warning(
                                execution_result.clarification_question
                                or intent.clarification_question
                                or "Χρειάζεται διευκρίνιση."
                            )
                        elif execution_result.errors:
                            st.error("Η μετατροπή απέτυχε:")
                            for err in execution_result.errors:
                                st.write(f"- {err}")
                        else:
                            state_manager.data.constraints = updated_data.constraints
                            state_manager.data.solver_rules = updated_data.solver_rules
                            state_manager.save_data(state_manager.data)
                            st.success("Οι περιορισμοί/κανόνες ενημερώθηκαν από το OpenAI/Codex.")
                            for ap in execution_result.applied:
                                st.write(f"- {ap}")
                            st.rerun()

        # ---------- Constraint Toggles ----------
        if state_manager.data.constraints:
            st.markdown("#### Ενεργοί Περιορισμοί")
            constraints_changed = False
            kept_constraints = []
            for idx, constraint in enumerate(state_manager.data.constraints):
                scope = getattr(getattr(constraint, "scope", None), "value", getattr(constraint, "scope", "teacher"))
                target_id = (
                    getattr(constraint, "teacher_id", None)
                    or getattr(constraint, "subject_id", None)
                    or getattr(constraint, "section_id", None)
                    or getattr(constraint, "room_id", None)
                    or ""
                )
                ctype = constraint.constraint_type.value if hasattr(constraint.constraint_type, "value") else str(constraint.constraint_type)
                day_val = ""
                if getattr(constraint, "day", None):
                    day_val = constraint.day.value if hasattr(constraint.day, "value") else str(constraint.day)
                period_val = getattr(constraint, "period", None) or ""
                label = f"{scope}: {target_id} — {ctype}"
                if day_val:
                    label += f" ({day_val})"
                if period_val:
                    label += f" [ώρα {period_val}]"
                is_enabled = st.checkbox(
                    label,
                    value=True,
                    key=f"constraint_toggle_{idx}",
                )
                if is_enabled:
                    kept_constraints.append(constraint)
                else:
                    constraints_changed = True
            if constraints_changed:
                if st.button("💾 Αποθήκευση Αλλαγών Περιορισμών", key="save_constraint_toggles_btn"):
                    state_manager.data.constraints = kept_constraints
                    state_manager.save_data(state_manager.data)
                    st.success("Οι περιορισμοί ενημερώθηκαν.")
                    st.rerun()

    state_manager.data.sync_core_from_legacy()
    # A schedule is considered to have entries only if actual slots are assigned
    current_weekly_has_entries = len(state_manager.data.base_schedule.entries()) > 0
    confirm_clear_base_schedule_key = "confirm_clear_base_schedule"

    st.subheader("🧠 Κανονικό Εβδομαδιαίο Πρόγραμμα")
    if current_weekly_has_entries:
        c_generate, c_delete, c_generate_info = st.columns([1.1, 0.95, 1.95])
    else:
        c_generate, c_generate_info = st.columns([1.2, 2.2])
    with c_generate:
        if st.button("Δημιουργία Κανονικού Προγράμματος", type="primary", use_container_width=True, key="generate_base_schedule_btn"):
            candidate_data = _build_fresh_base_candidate()
            solve_result, diagnostics = _run_solver(candidate_data)
            st.session_state.last_solver_diagnostics = diagnostics
            if solve_result and solve_result.feasible:
                st.session_state.base_candidate_data = candidate_data
                st.session_state.base_candidate_result = solve_result
                record = _archive_base_schedule(
                    "generated_base_candidate",
                    "Δημιουργία πρότασης κανονικού",
                    schedule=solve_result.schedule,
                    source_data=candidate_data,
                )
                st.success("Δημιουργήθηκε νέα πρόταση κανονικού προγράμματος. Επιλέξτε Αποδοχή ή Απόρριψη.")
                _show_archive_record(record)
            else:
                st.error("Δεν βρέθηκε εφικτή πρόταση κανονικού προγράμματος.")
                for diag in _inline_solver_diagnostics(diagnostics):
                    st.write(f"- {diag}")
    if current_weekly_has_entries:
        with c_delete:
            st.write("")
            if st.button("🗑️ Διαγραφή Αποθηκευμένου", use_container_width=True, key="delete_current_weekly_schedule_btn_top"):
                st.session_state[confirm_clear_base_schedule_key] = True
    with c_generate_info:
        st.info(
            "Το κανονικό πρόγραμμα δεν αλλάζει άμεσα. Η νέα δημιουργία γίνεται σε καθαρό προσωρινό schedule και απαιτεί ρητή αποδοχή για να γίνει αντικατάσταση."
        )
    if current_weekly_has_entries:
        saved_schedule_notice_col, saved_schedule_action_col = st.columns([2.0, 1.0])
        with saved_schedule_notice_col:
            st.warning("Υπάρχει ήδη αποθηκευμένο κανονικό πρόγραμμα. Μπορείτε να το κρατήσετε, να το αντικαταστήσετε με νέα αποδοχή ή να το διαγράψετε.")
        with saved_schedule_action_col:
            st.write("")
            if st.button("🗑️ Διαγραφή Τρέχοντος", use_container_width=True, key="delete_current_weekly_schedule_btn_banner"):
                st.session_state[confirm_clear_base_schedule_key] = True

    manual_schedule_unsaved = bool(st.session_state.get("manual_schedule_unsaved_changes"))
    manual_schedule_pending_count = int(st.session_state.get("manual_schedule_pending_change_count", 0) or 0)
    save_schedule_col, save_schedule_status_col = st.columns([1.1, 2.4], gap="small")
    with save_schedule_col:
        if st.button(
            "💾 Αποθήκευση Προγράμματος",
            key="save_current_weekly_schedule_btn",
            type="primary" if manual_schedule_unsaved else "secondary",
            width="stretch",
        ):
            record = _save_manual_schedule_changes()
            if manual_schedule_unsaved:
                st.success("Οι χειροκίνητες αλλαγές του προγράμματος αποθηκεύτηκαν στη βάση δεδομένων.")
            else:
                st.success("Το τρέχον πρόγραμμα συγχρονίστηκε στη βάση δεδομένων.")
            _show_archive_record(record)
            st.rerun()
    with save_schedule_status_col:
        if manual_schedule_unsaved:
            st.warning(
                f"Υπάρχουν {manual_schedule_pending_count} μη αποθηκευμένες χειροκίνητες αλλαγές "
                "από drag-and-drop."
            )
        elif current_weekly_has_entries:
            st.caption("Το κανονικό πρόγραμμα είναι συγχρονισμένο με τη βάση δεδομένων.")
        else:
            st.caption("Δεν υπάρχει ακόμη κανονικό πρόγραμμα με τοποθετήσεις για αποθήκευση.")

    _render_base_schedule_restore()

    if st.session_state.base_candidate_result is not None and st.session_state.base_candidate_data is not None:
        with st.expander("Πρόταση Κανονικού Προγράμματος (pending αποδοχή)", expanded=True):
            preview_day_key = st.selectbox(
                "Ημέρα προεπισκόπησης πρότασης",
                options=day_keys,
                format_func=lambda dk: label_by_day_key.get(dk, dk),
                key="base_candidate_preview_day",
            )
            preview_df = _build_day_schedule_dataframe(
                st.session_state.base_candidate_data,
                st.session_state.base_candidate_result.schedule,
                preview_day_key,
            )
            st.dataframe(
                preview_df,
                use_container_width=True,
                hide_index=True,
                column_config=day_schedule_column_config(list(preview_df.columns[1:])),
            )
            for line in explain_preference_fit(
                st.session_state.base_candidate_result.metrics,
                st.session_state.base_candidate_result.score_breakdown,
                state_manager.preference_memory.weekly_schedule_profile,
            ):
                st.caption(line)

            base_rating = st.slider(
                "Αξιολόγηση πρότασης κανονικού προγράμματος",
                min_value=1,
                max_value=5,
                value=3,
                key="base_candidate_rating",
            )
            base_comment = st.text_area(
                "Σχόλιο αξιολόγησης",
                key="base_candidate_rating_comment",
                placeholder="π.χ. έχει πολλά κενά στους μαθηματικούς αλλά καλή ισορροπία τμημάτων",
            )
            if st.button("⭐ Αποθήκευση Αξιολόγησης Πρότασης", key="save_base_candidate_review_btn", use_container_width=True):
                state_manager.record_schedule_review(
                    st.session_state.base_candidate_result,
                    rating=base_rating,
                    comment=base_comment,
                    schedule_kind="base",
                    input_data=st.session_state.base_candidate_data,
                    feedback_intent=_interpret_review_feedback(base_comment, base_rating),
                )
                st.success("Η αξιολόγηση αποθηκεύτηκε και ενημέρωσε τη scheduling philosophy.")
                st.rerun()

            c_accept, c_reject = st.columns(2)
            with c_accept:
                if st.button("✅ Αποδοχή Κανονικού Προγράμματος", use_container_width=True, key="accept_base_schedule_btn"):
                    final_data = st.session_state.base_candidate_data
                    final_result = st.session_state.base_candidate_result
                    total_written = apply_solution_to_input(final_data, final_result, overwrite=True)
                    state_manager.data = final_data
                    state_manager.save_data(state_manager.data)
                    _clear_manual_schedule_unsaved()
                    record = _archive_base_schedule(
                        "accepted_base_schedule",
                        "Αποδοχή κανονικού",
                        schedule=state_manager.data.base_schedule,
                        source_data=state_manager.data,
                    )
                    _clear_base_candidate()
                    st.success(f"Το κανονικό πρόγραμμα έγινε αποδεκτό ({total_written} τοποθετήσεις).")
                    _show_archive_record(record)
                    st.rerun()
            with c_reject:
                st.text_area(
                    "Τι δεν πήγε καλά στο κανονικό πρόγραμμα;",
                    key="base_candidate_feedback_text",
                    placeholder="Περιγράψτε τι θέλετε να βελτιωθεί για νέα πρόταση...",
                )
                if st.button("❌ Απόρριψη & Νέα Πρόταση", use_container_width=True, key="reject_base_schedule_btn"):
                    feedback_text = st.session_state.get("base_candidate_feedback_text", "").strip()
                    if not feedback_text:
                        st.warning("Χρειάζεται feedback για να φτιάξω νέα πρόταση.")
                    else:
                        candidate_data = st.session_state.base_candidate_data.model_copy(deep=True)
                        engine = _get_schedule_ai_engine()
                        if engine is None:
                            st.error(
                                st.session_state.schedule_ai_engine_error
                                or "Χρειάζεται σύνδεση OpenAI/Codex από τις ρυθμίσεις AI Assistant."
                            )
                        else:
                            try:
                                intent = engine.parse_intent(
                                    user_text=feedback_text,
                                    history=[{"role": "user", "content": feedback_text}],
                                    state_data=candidate_data,
                                )
                            except Exception as exc:
                                st.error(f"Αποτυχία κατανόησης feedback: {exc}")
                            else:
                                updated_data, execution_result = apply_assistant_intent(candidate_data, intent)
                                if execution_result.needs_clarification:
                                    st.warning(
                                        execution_result.clarification_question
                                        or intent.clarification_question
                                        or "Χρειάζεται διευκρίνιση για νέα πρόταση."
                                    )
                                elif execution_result.errors:
                                    st.error("Δεν μπόρεσα να εφαρμόσω το feedback:")
                                    for err in execution_result.errors:
                                        st.write(f"- {err}")
                                else:
                                    solve_result, diagnostics = _run_solver(updated_data)
                                    st.session_state.last_solver_diagnostics = diagnostics
                                    if solve_result and solve_result.feasible:
                                        st.session_state.base_candidate_data = updated_data
                                        st.session_state.base_candidate_result = solve_result
                                        st.session_state.base_candidate_feedback_history.append(feedback_text)
                                        record = _archive_base_schedule(
                                            "generated_base_candidate",
                                            "Δημιουργία νέας πρότασης κανονικού από feedback",
                                            schedule=solve_result.schedule,
                                            source_data=updated_data,
                                        )
                                        st.success("Δημιουργήθηκε νέα πρόταση κανονικού προγράμματος.")
                                        _show_archive_record(record)
                                        st.rerun()
                                    else:
                                        st.error("Το feedback οδήγησε σε μη εφικτή λύση. Δοκιμάστε πιο ήπια αλλαγή.")

    st.subheader("🚨 Έκτακτη Αλλαγή Προγράμματος (χωρίς αλλαγή στο κανονικό)")
    c_em_day, c_em_absent, c_em_rooms, c_em_note = st.columns([1, 1.1, 1.1, 1.6])
    with c_em_day:
        emergency_day_key = st.selectbox(
            "Ημέρα Έκτακτης Αλλαγής",
            options=day_keys,
            format_func=lambda dk: label_by_day_key.get(dk, dk),
            key="emergency_day_key_selector",
        )
    with c_em_absent:
        emergency_absent_teachers = st.multiselect(
            "Απόντες Καθηγητές",
            options=teachers,
            format_func=lambda t: f"{t.name} ({t.id})",
            key="emergency_absent_teachers_selector",
        )
    with c_em_rooms:
        emergency_unavailable_rooms = st.multiselect(
            "Μη διαθέσιμες Αίθουσες",
            options=state_manager.data.rooms,
            format_func=lambda room: f"{room.name} ({room.id})",
            key="emergency_unavailable_rooms_selector",
        )
    with c_em_note:
        emergency_note = st.text_area(
            "Πρόσθετες οδηγίες",
            placeholder="π.χ. αποφύγετε κενά στους μαθηματικούς",
            key="emergency_note_text",
        )

    if st.button("Έκτακτη Αλλαγή Προγράμματος", key="generate_emergency_schedule_btn", use_container_width=True):
        candidate_data = state_manager.data.model_copy(deep=True)
        candidate_data.sync_core_from_legacy()
        absent_ids = [teacher.id for teacher in emergency_absent_teachers]
        unavailable_room_ids = [room.id for room in emergency_unavailable_rooms]

        # For emergency changes, we allow some assignments to be dropped (soft coverage)
        # to handle absent teachers without immediate cover.
        candidate_data.solver_rules.enforce_assignment_coverage = False

        day_obj = _safe_day(emergency_day_key)
        for teacher_id in absent_ids:
            candidate_data.constraints.append(
                TeacherConstraint(
                    teacher_id=teacher_id,
                    constraint_type=ConstraintType.UNAVAILABLE,
                    day=day_obj,
                    is_hard=True,
                )
            )

        if emergency_note.strip():
            engine = _get_schedule_ai_engine()
            if engine is None:
                st.error(
                    st.session_state.schedule_ai_engine_error
                    or "Χρειάζεται σύνδεση OpenAI/Codex από τις ρυθμίσεις AI Assistant."
                )
                return
            try:
                intent = engine.parse_intent(
                    user_text=emergency_note.strip(),
                    history=[{"role": "user", "content": emergency_note.strip()}],
                    state_data=candidate_data,
                )
                candidate_data, execution_result = apply_assistant_intent(candidate_data, intent)
                if execution_result.needs_clarification:
                    st.warning(
                        execution_result.clarification_question
                        or intent.clarification_question
                        or "Χρειάζεται διευκρίνιση για την έκτακτη αλλαγή."
                    )
                    return
                if execution_result.errors:
                    st.error("Δεν μπόρεσα να εφαρμόσω τις πρόσθετες οδηγίες:")
                    for err in execution_result.errors:
                        st.write(f"- {err}")
                    return
            except Exception as exc:
                st.error(f"Αποτυχία επεξεργασίας οδηγιών έκτακτης αλλαγής: {exc}")
                return

        base_schedule = candidate_data.base_schedule
        locked_entries = [
            entry
            for entry in base_schedule.entries()
            if (entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)) != emergency_day_key
        ]
        replanning_request = ReplanningRequest(
            base_schedule=base_schedule.model_dump(),
            affected_day=day_obj,
            absent_teacher_ids=absent_ids,
            unavailable_room_ids=unavailable_room_ids,
            locked_entries=[e.model_dump() for e in locked_entries],
        )
        solve_result, diagnostics = _run_solver(candidate_data, profile_kind="emergency", replanning_request=replanning_request)
        st.session_state.last_solver_diagnostics = diagnostics
        if solve_result and solve_result.feasible:
            st.session_state.emergency_candidate_data = candidate_data
            st.session_state.emergency_candidate_result = solve_result
            st.session_state.emergency_candidate_day_key = emergency_day_key
            st.session_state.emergency_candidate_absent_ids = absent_ids
            st.session_state.emergency_candidate_unavailable_room_ids = unavailable_room_ids
            candidate_plan = EmergencyPlan(
                id=f"EMERG_CAND_{uuid.uuid4().hex[:8].upper()}",
                day=day_obj,
                absent_teacher_ids=list(absent_ids),
                unavailable_room_ids=list(unavailable_room_ids),
                modified_sections=sorted(
                    {
                        entry.section_id
                        for entry in solve_result.schedule.entries()
                        if (entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)) == emergency_day_key
                    }
                ),
                feedback_history=[emergency_note.strip()] if emergency_note.strip() else [],
                diagnostics=list(diagnostics),
                repaired_schedule=solve_result.schedule,
                replanning_metrics=solve_result.replanning_metrics,
            )
            record = _archive_emergency_schedule(
                candidate_plan,
                "generated_emergency_candidate",
                "Δημιουργία πρότασης έκτακτου",
                source_data=candidate_data,
            )
            st.success("Δημιουργήθηκε πρόταση έκτακτου προγράμματος. Το κανονικό πρόγραμμα δεν πειράχτηκε.")
            _show_archive_record(record)
        else:
            st.error("Δεν βρέθηκε εφικτό έκτακτο πρόγραμμα.")

    if st.session_state.emergency_candidate_result is not None and st.session_state.emergency_candidate_data is not None:
        with st.expander("Πρόταση Έκτακτου Προγράμματος (pending αποδοχή)", expanded=True):
            day_key = st.session_state.emergency_candidate_day_key
            st.caption(f"Ημέρα: {label_by_day_key.get(day_key, day_key)}")
            if st.session_state.emergency_candidate_absent_ids:
                st.caption(f"Απόντες: {', '.join(st.session_state.emergency_candidate_absent_ids)}")
            if st.session_state.emergency_candidate_unavailable_room_ids:
                st.caption(f"Μη διαθέσιμες αίθουσες: {', '.join(st.session_state.emergency_candidate_unavailable_room_ids)}")

            emergency_df = _build_day_schedule_dataframe(
                st.session_state.emergency_candidate_data,
                st.session_state.emergency_candidate_result.schedule,
                day_key,
            )
            st.dataframe(
                emergency_df,
                use_container_width=True,
                hide_index=True,
                column_config=day_schedule_column_config(list(emergency_df.columns[1:])),
            )
            for line in explain_preference_fit(
                st.session_state.emergency_candidate_result.metrics,
                st.session_state.emergency_candidate_result.score_breakdown,
                state_manager.preference_memory.replanning_profile,
            ):
                st.caption(line)
            if st.session_state.emergency_candidate_result.replanning_metrics:
                metrics = st.session_state.emergency_candidate_result.replanning_metrics
                st.caption(
                    "Stability metrics: "
                    f"preserved={metrics.preserved_entries}, changed={metrics.changed_entries}, "
                    f"cancelled={metrics.cancelled_entries}, added={metrics.added_entries}."
                )

            emergency_rating = st.slider(
                "Αξιολόγηση πρότασης έκτακτου προγράμματος",
                min_value=1,
                max_value=5,
                value=3,
                key="emergency_candidate_rating",
            )
            emergency_comment_review = st.text_area(
                "Σχόλιο αξιολόγησης έκτακτου προγράμματος",
                key="emergency_candidate_rating_comment",
                placeholder="π.χ. κράτησε πολύ καλά τα ήδη υπάρχοντα placements",
            )
            if st.button("⭐ Αποθήκευση Αξιολόγησης Έκτακτης Πρότασης", key="save_emergency_candidate_review_btn", use_container_width=True):
                state_manager.record_schedule_review(
                    st.session_state.emergency_candidate_result,
                    rating=emergency_rating,
                    comment=emergency_comment_review,
                    schedule_kind="emergency",
                    input_data=st.session_state.emergency_candidate_data,
                    feedback_intent=_interpret_review_feedback(emergency_comment_review, emergency_rating),
                )
                st.success("Η έκτακτη αξιολόγηση αποθηκεύτηκε.")
                st.rerun()

            c_e_acc, c_e_rej = st.columns(2)
            with c_e_acc:
                if st.button("✅ Αποδοχή Έκτακτου Προγράμματος", key="accept_emergency_btn", use_container_width=True):
                    result = st.session_state.emergency_candidate_result
                    selected_day = _safe_day(st.session_state.emergency_candidate_day_key)

                    plan = EmergencyPlan(
                        id=f"EMERG_{uuid.uuid4().hex[:8].upper()}",
                        day=selected_day,
                        absent_teacher_ids=list(st.session_state.emergency_candidate_absent_ids),
                        unavailable_room_ids=list(st.session_state.emergency_candidate_unavailable_room_ids),
                        modified_sections=sorted(
                            {
                                entry.section_id
                                for entry in result.schedule.entries()
                                if (entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day))
                                == st.session_state.emergency_candidate_day_key
                            }
                        ),
                        feedback_history=list(st.session_state.emergency_candidate_feedback_history),
                        diagnostics=list(result.diagnostics),
                        repaired_schedule=result.schedule,
                        replanning_metrics=result.replanning_metrics,
                    )
                    state_manager.data.emergency_plans.append(plan)
                    state_manager.save_data(state_manager.data)
                    record = _archive_emergency_schedule(
                        plan,
                        "accepted_emergency_schedule",
                        "Αποδοχή έκτακτου",
                        source_data=state_manager.data,
                    )
                    _clear_emergency_candidate()
                    st.success("Το έκτακτο πρόγραμμα αποθηκεύτηκε ξεχωριστά χωρίς να αλλάξει το κανονικό.")
                    _show_archive_record(record)
                    st.rerun()
            with c_e_rej:
                st.text_area(
                    "Τι δεν πήγε καλά στο έκτακτο πρόγραμμα;",
                    key="emergency_candidate_feedback_text",
                    placeholder="Περιγράψτε τις διορθώσεις για νέα έκτακτη πρόταση...",
                )
                if st.button("❌ Απόρριψη & Νέο Έκτακτο", key="reject_emergency_btn", use_container_width=True):
                    feedback_text = st.session_state.get("emergency_candidate_feedback_text", "").strip()
                    if not feedback_text:
                        st.warning("Χρειάζεται feedback για νέα έκτακτη πρόταση.")
                    else:
                        candidate_data = st.session_state.emergency_candidate_data.model_copy(deep=True)
                        engine = _get_schedule_ai_engine()
                        if engine is None:
                            st.error(
                                st.session_state.schedule_ai_engine_error
                                or "Χρειάζεται σύνδεση OpenAI/Codex από τις ρυθμίσεις AI Assistant."
                            )
                        else:
                            try:
                                intent = engine.parse_intent(
                                    user_text=feedback_text,
                                    history=[{"role": "user", "content": feedback_text}],
                                    state_data=candidate_data,
                                )
                            except Exception as exc:
                                st.error(f"Αποτυχία κατανόησης feedback: {exc}")
                            else:
                                updated_data, execution_result = apply_assistant_intent(candidate_data, intent)
                                if execution_result.needs_clarification:
                                    st.warning(
                                        execution_result.clarification_question
                                        or intent.clarification_question
                                        or "Χρειάζεται διευκρίνιση για νέα έκτακτη πρόταση."
                                    )
                                elif execution_result.errors:
                                    st.error("Δεν μπόρεσα να εφαρμόσω το feedback:")
                                    for err in execution_result.errors:
                                        st.write(f"- {err}")
                                else:
                                    updated_data.sync_core_from_legacy()
                                    replanning_request = ReplanningRequest(
                                        base_schedule=updated_data.base_schedule,
                                        affected_day=_safe_day(st.session_state.emergency_candidate_day_key),
                                        absent_teacher_ids=list(st.session_state.emergency_candidate_absent_ids),
                                        unavailable_room_ids=list(st.session_state.emergency_candidate_unavailable_room_ids),
                                        locked_entries=[
                                            entry
                                            for entry in updated_data.base_schedule.entries()
                                            if (entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day))
                                            != st.session_state.emergency_candidate_day_key
                                        ],
                                    )
                                    solve_result, diagnostics = _run_solver(
                                        updated_data,
                                        profile_kind="emergency",
                                        replanning_request=replanning_request,
                                    )
                                    st.session_state.last_solver_diagnostics = diagnostics
                                    if solve_result and solve_result.feasible:
                                        st.session_state.emergency_candidate_data = updated_data
                                        st.session_state.emergency_candidate_result = solve_result
                                        st.session_state.emergency_candidate_feedback_history.append(feedback_text)
                                        candidate_plan = EmergencyPlan(
                                            id=f"EMERG_CAND_{uuid.uuid4().hex[:8].upper()}",
                                            day=_safe_day(st.session_state.emergency_candidate_day_key),
                                            absent_teacher_ids=list(st.session_state.emergency_candidate_absent_ids),
                                            unavailable_room_ids=list(st.session_state.emergency_candidate_unavailable_room_ids),
                                            modified_sections=sorted(
                                                {
                                                    entry.section_id
                                                    for entry in solve_result.schedule.entries()
                                                    if (entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day))
                                                    == st.session_state.emergency_candidate_day_key
                                                }
                                            ),
                                            feedback_history=list(st.session_state.emergency_candidate_feedback_history),
                                            diagnostics=list(diagnostics),
                                            repaired_schedule=solve_result.schedule,
                                            replanning_metrics=solve_result.replanning_metrics,
                                        )
                                        record = _archive_emergency_schedule(
                                            candidate_plan,
                                            "generated_emergency_candidate",
                                            "Δημιουργία νέας πρότασης έκτακτου από feedback",
                                            source_data=updated_data,
                                        )
                                        st.success("Δημιουργήθηκε νέα έκτακτη πρόταση.")
                                        _show_archive_record(record)
                                        st.rerun()
                                    else:
                                        st.error("Το feedback οδήγησε σε μη εφικτή έκτακτη λύση.")

    _render_emergency_schedule_restore()

    if current_weekly_has_entries:
        current_weekly_data = state_manager.data.model_copy(deep=True)
        current_weekly_data.sync_core_from_legacy()
        current_weekly_result = build_solve_result(
            input_data=current_weekly_data,
            schedule=current_weekly_data.base_schedule,
            diagnostics=["Computed from the currently saved weekly schedule."],
            status="CURRENT",
            feasible=True,
            candidate_id="current_weekly_schedule",
            preference_profile=state_manager.preference_memory.weekly_schedule_profile,
        )

        # ── Constraint Compliance & Export ────────────────────
        from src.services.constraint_compliance import evaluate_constraint_compliance, teacher_compliance_summary
        from src.services.excel_export import (
            export_constraints,
            export_schedule_full,
            export_schedule_by_section,
            export_schedule_by_teacher,
            export_schedule_by_day,
        )

        compliance_results = evaluate_constraint_compliance(state_manager.data, state_manager.data.base_schedule)
        if compliance_results:
            with st.expander("📊 Τήρηση Περιορισμών", expanded=False):
                for cr in compliance_results:
                    hard_label = " [HARD]" if cr.is_hard else ""
                    st.markdown(f"{cr.label} **{cr.description}**{hard_label} — {cr.satisfied}/{cr.total} slots")
                st.markdown("---")
                st.markdown("**Μέσος όρος ανά στόχο:**")
                for teacher_id, avg in sorted(teacher_compliance_summary(compliance_results).items()):
                    icon = "🟢" if avg >= 80 else ("🟡" if avg >= 50 else "🔴")
                    st.markdown(f"{icon} **{teacher_id}**: {avg:.0f}%")

        with st.expander("📤 Εξαγωγή Προγράμματος σε Excel", expanded=False):
            exc1, exc2 = st.columns(2)
            with exc1:
                st.download_button(
                    "📄 Πλήρες Πρόγραμμα",
                    data=export_schedule_full(state_manager.data, state_manager.data.base_schedule),
                    file_name="schedule_full.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="export_schedule_full_btn",
                )
                st.download_button(
                    "📄 Ανά Τμήμα",
                    data=export_schedule_by_section(state_manager.data, state_manager.data.base_schedule),
                    file_name="schedule_by_section.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="export_schedule_by_section_btn",
                )
            with exc2:
                st.download_button(
                    "📄 Ανά Καθηγητή",
                    data=export_schedule_by_teacher(state_manager.data, state_manager.data.base_schedule),
                    file_name="schedule_by_teacher.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="export_schedule_by_teacher_btn",
                )
                st.download_button(
                    "📄 Ανά Ημέρα",
                    data=export_schedule_by_day(state_manager.data, state_manager.data.base_schedule),
                    file_name="schedule_by_day.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="export_schedule_by_day_btn",
                )
            if state_manager.data.constraints:
                st.download_button(
                    "📄 Εξαγωγή Περιορισμών",
                    data=export_constraints(state_manager.data),
                    file_name="constraints.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="export_constraints_btn",
                )

        with st.expander("⭐ Αξιολόγηση Τρέχοντος Κανονικού Προγράμματος", expanded=False):
            for line in explain_preference_fit(
                current_weekly_result.metrics,
                current_weekly_result.score_breakdown,
                state_manager.preference_memory.weekly_schedule_profile,
            ):
                st.caption(line)
            current_rating = st.slider(
                "Αξιολόγηση αποθηκευμένου προγράμματος",
                min_value=1,
                max_value=5,
                value=3,
                key="current_weekly_schedule_rating",
            )
            current_comment = st.text_area(
                "Σχόλιο για το τρέχον πρόγραμμα",
                key="current_weekly_schedule_comment",
                placeholder="π.χ. τελικά αυτή η διάταξη βολεύει πολύ καλύτερα τους καθηγητές",
            )
            if st.button("💾 Αποθήκευση Αξιολόγησης Τρέχοντος Προγράμματος", key="save_current_weekly_review_btn", use_container_width=True):
                state_manager.record_schedule_review(
                    current_weekly_result,
                    rating=current_rating,
                    comment=current_comment,
                    schedule_kind="base",
                    input_data=current_weekly_data,
                    feedback_intent=_interpret_review_feedback(current_comment, current_rating),
                )
                st.success("Η αξιολόγηση του τρέχοντος προγράμματος αποθηκεύτηκε.")
                st.rerun()

    if st.session_state.get(confirm_clear_base_schedule_key):
        warning_text = (
            "Επιβεβαίωση: Αν πατήσετε **OK**, θα διαγραφεί το αποδεκτό κανονικό πρόγραμμα. "
            "Οι αναθέσεις θα μείνουν όπως είναι ώστε να δημιουργήσετε νέο πρόγραμμα από την αρχή."
        )

        if hasattr(st, "dialog"):
            @st.dialog("⚠️ Επιβεβαίωση Διαγραφής Κανονικού Προγράμματος", width="small")
            def confirm_delete_base_schedule_dialog():
                st.error(warning_text)
                ok_col, cancel_col = st.columns(2)
                with ok_col:
                    if st.button("OK", type="primary", use_container_width=True, key="confirm_delete_base_schedule_ok"):
                        _clear_saved_base_schedule()
                        st.session_state.pop(confirm_clear_base_schedule_key, None)
                        st.success("Το κανονικό πρόγραμμα διαγράφηκε.")
                        st.rerun()
                with cancel_col:
                    if st.button("Cancel", use_container_width=True, key="confirm_delete_base_schedule_cancel"):
                        st.session_state.pop(confirm_clear_base_schedule_key, None)
                        st.rerun()

            confirm_delete_base_schedule_dialog()
        else:
            st.error(warning_text)
            ok_col, cancel_col = st.columns(2)
            with ok_col:
                if st.button("OK", type="primary", use_container_width=True, key="confirm_delete_base_schedule_ok_inline"):
                    _clear_saved_base_schedule()
                    st.session_state.pop(confirm_clear_base_schedule_key, None)
                    st.success("Το κανονικό πρόγραμμα διαγράφηκε.")
                    st.rerun()
            with cancel_col:
                if st.button("Cancel", use_container_width=True, key="confirm_delete_base_schedule_cancel_inline"):
                    st.session_state.pop(confirm_clear_base_schedule_key, None)
                    st.rerun()

    if state_manager.data.emergency_plans:
        with st.expander("📌 Αποθηκευμένα Έκτακτα Προγράμματα", expanded=False):
            plan_options = {
                f"{idx+1}. {label_by_day_key.get(plan.day.value if isinstance(plan.day, Day) else str(plan.day), str(plan.day))} - {plan.id}": idx
                for idx, plan in enumerate(state_manager.data.emergency_plans)
            }
            selected_plan_label = st.selectbox(
                "Επιλογή Έκτακτου Προγράμματος",
                options=list(plan_options.keys()),
                key="selected_saved_emergency_plan",
            )
            plan_idx = plan_options[selected_plan_label]
            selected_plan = state_manager.data.emergency_plans[plan_idx]
            selected_day_key = selected_plan.day.value if isinstance(selected_plan.day, Day) else str(selected_plan.day)
            if selected_plan.unavailable_room_ids:
                st.caption(f"Μη διαθέσιμες αίθουσες: {', '.join(selected_plan.unavailable_room_ids)}")
            saved_df = _build_day_schedule_dataframe(state_manager.data, selected_plan.repaired_schedule, selected_day_key)
            st.dataframe(
                saved_df,
                use_container_width=True,
                hide_index=True,
                column_config=day_schedule_column_config(list(saved_df.columns[1:])),
            )
            selected_plan_result = build_solve_result(
                input_data=state_manager.data,
                schedule=selected_plan.repaired_schedule,
                diagnostics=list(selected_plan.diagnostics) + ["Computed from a saved emergency plan."],
                status="SAVED_EMERGENCY",
                feasible=True,
                candidate_id=selected_plan.id,
                preference_profile=state_manager.preference_memory.replanning_profile,
                replanning_request=ReplanningRequest(
                    base_schedule=state_manager.data.base_schedule,
                    affected_day=_safe_day(selected_day_key),
                    absent_teacher_ids=list(selected_plan.absent_teacher_ids),
                    unavailable_room_ids=list(selected_plan.unavailable_room_ids),
                    locked_entries=[
                        entry
                        for entry in state_manager.data.base_schedule.entries()
                        if (entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)) != selected_day_key
                    ],
                ),
            )
            for line in explain_preference_fit(
                selected_plan_result.metrics,
                selected_plan_result.score_breakdown,
                state_manager.preference_memory.replanning_profile,
            ):
                st.caption(line)
            saved_emergency_rating = st.slider(
                "Αξιολόγηση αποθηκευμένου έκτακτου προγράμματος",
                min_value=1,
                max_value=5,
                value=3,
                key=f"saved_emergency_rating_{selected_plan.id}",
            )
            saved_emergency_comment = st.text_area(
                "Σχόλιο για το αποθηκευμένο έκτακτο πρόγραμμα",
                key=f"saved_emergency_comment_{selected_plan.id}",
                placeholder="π.χ. αυτή η έκτακτη λύση κράτησε σωστά σχεδόν όλο το βασικό πρόγραμμα",
            )
            if st.button("💾 Αποθήκευση Αξιολόγησης Έκτακτου Προγράμματος", key=f"save_saved_emergency_review_{selected_plan.id}", use_container_width=True):
                state_manager.record_schedule_review(
                    selected_plan_result,
                    rating=saved_emergency_rating,
                    comment=saved_emergency_comment,
                    schedule_kind="emergency",
                    input_data=state_manager.data.model_copy(deep=True),
                    feedback_intent=_interpret_review_feedback(saved_emergency_comment, saved_emergency_rating),
                )
                st.success("Η αξιολόγηση του αποθηκευμένου έκτακτου προγράμματος αποθηκεύτηκε.")
                st.rerun()
            if st.button("🗑️ Διαγραφή Έκτακτου Προγράμματος", key="delete_saved_emergency_plan_btn"):
                record = _archive_emergency_schedule(
                    selected_plan,
                    "before_delete_emergency_schedule",
                    "Αρχειοθέτηση πριν τη διαγραφή έκτακτου",
                    source_data=state_manager.data,
                )
                state_manager.data.emergency_plans = [
                    plan for i, plan in enumerate(state_manager.data.emergency_plans) if i != plan_idx
                ]
                state_manager.save_data(state_manager.data)
                st.success("Το έκτακτο πρόγραμμα διαγράφηκε.")
                _show_archive_record(record)
                st.rerun()

    if st.session_state.get("last_solver_diagnostics"):
        with st.expander("Τελευταία Solver Diagnostics"):
            for diag in st.session_state["last_solver_diagnostics"]:
                st.write(f"- {diag}")

    # Στην προβολή προγράμματος εμφανίζουμε μόνο τα βασικά τμήματα.
    # Τα split ξενόγλωσσα (_FR/_DE) συγχωνεύονται στη βασική τάξη (π.χ. A1).
    sections = filter_general_sections(all_sections)
    if not sections and all_sections:
        sections = all_sections
        if all(is_foreign_language_section(s.id, s.name) for s in all_sections):
            st.warning(
                "Υπάρχουν μόνο τμήματα ξένων γλωσσών (π.χ. A1_FR). "
                "Η προβολή γίνεται για όλα τα διαθέσιμα τμήματα."
            )

    if not sections:
        st.warning("Δεν υπάρχουν τμήματα. Προσθέστε τμήματα για να εμφανιστεί πρόγραμμα.")
        return

    visible_section_ids = {str(s.id) for s in sections}
    section_name_by_id_all = {str(section.id): section.name for section in all_sections}

    def _map_assignment_section_for_view(section_id: str, target_section_ids: Set[str]) -> Optional[str]:
        return map_assignment_section_for_view_service(state_manager.data, section_id, {str(item) for item in target_section_ids})

    def _qp_get_first(key: str):
        try:
            val = st.query_params.get(key)
        except Exception:
            return None
        if isinstance(val, list):
            return val[0] if val else None
        return val

    def _qp_set_if_changed(key: str, value: str) -> None:
        try:
            current = _qp_get_first(key)
            if current != value:
                st.query_params[key] = value
        except Exception:
            pass

    scope_options = [
        "Ανά Τμήμα",
        "Ανά Καθηγητή",
        "Συνολικό Πρόγραμμα Εκπαιδευτικών",
        "Συνολικό Εβδομάδας",
        "Ανά Ημέρα",
    ]
    scope_code_by_label = {
        "Ανά Τμήμα": "section",
        "Ανά Καθηγητή": "teacher",
        "Συνολικό Πρόγραμμα Εκπαιδευτικών": "teachers",
        "Συνολικό Εβδομάδας": "week",
        "Ανά Ημέρα": "day",
    }
    scope_label_by_code = {v: k for k, v in scope_code_by_label.items()}

    desired_scope_code = _qp_get_first("sched_scope") or "section"
    default_scope_label = scope_label_by_code.get(desired_scope_code, "Ανά Τμήμα")
    default_scope_index = scope_options.index(default_scope_label) if default_scope_label in scope_options else 0

    view_scope = st.radio(
        "Προβολή",
        options=scope_options,
        index=default_scope_index,
        horizontal=True,
        label_visibility="collapsed"
    )

    mode_options = ["Αναλυτική", "Συνοπτική"]
    mode_code_by_label = {"Αναλυτική": "analytic", "Συνοπτική": "compact"}
    mode_label_by_code = {v: k for k, v in mode_code_by_label.items()}
    desired_mode_code = _qp_get_first("sched_view") or "analytic"
    default_mode_label = mode_label_by_code.get(desired_mode_code, "Αναλυτική")
    default_mode_index = mode_options.index(default_mode_label) if default_mode_label in mode_options else 0

    view_mode = st.radio(
        "Τύπος Προβολής",
        options=mode_options,
        index=default_mode_index,
        horizontal=True,
        label_visibility="collapsed"
    )

    # Persist schedule view state (useful for reload-based DnD).
    _qp_set_if_changed("sched_scope", scope_code_by_label.get(view_scope, "section"))
    _qp_set_if_changed("sched_view", mode_code_by_label.get(view_mode, "analytic"))

    # Default to A1 if exists, else first section
    default_idx = 0
    for i, s in enumerate(sections):
        if str(s.id).upper() == "A1":
            default_idx = i
            break

    school_type_obj = state_manager.data.school_type or "gymnasium"
    school_type = school_type_obj.value if hasattr(school_type_obj, "value") else str(school_type_obj)
    subject_map = {s.id: s.name for s in subjects}
    teacher_map = {t.id: t.name for t in teachers}

    # Days / periods
    days = state_manager.data.days
    day_map = {
        "Monday": "Δευτέρα",
        "Tuesday": "Τρίτη",
        "Wednesday": "Τετάρτη",
        "Thursday": "Πέμπτη",
        "Friday": "Παρασκευή"
    }
    day_keys = [d.value if hasattr(d, "value") else str(d) for d in days]
    day_labels = [day_map.get(dk, dk) for dk in day_keys]
    periods_per_day = state_manager.data.periods_per_day

    theme_mode = st.session_state.get("theme_mode", "light")

    # Helper: neon palette for compact view
    palette = [
        "#a855f7",  # Neon Purple
        "#22c55e",  # Neon Green
        "#f97316",  # Neon Orange
        "#3b82f6",  # Bright Blue
        "#ec4899",  # Neon Pink
        "#eab308",  # Neon Yellow
        "#06b6d4",  # Cyan
        "#f43f5e",  # Rose Red
        "#8b5cf6",  # Violet
        "#14b8a6",  # Teal
    ]

    def color_for_subject(subject_id: str) -> str:
        if not subject_id:
            return "#A1A1A6"
        if "subject_color_map" not in st.session_state:
            st.session_state.subject_color_map = {}
        color_map = st.session_state.subject_color_map
        if subject_id not in color_map:
            idx = len(color_map) % len(palette)
            color_map[subject_id] = palette[idx]
        return color_map[subject_id]

    def hex_to_rgb(hex_color: str) -> tuple:
        hex_color = hex_color.lstrip("#")
        return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))

    def rgba(hex_color: str, alpha: float) -> str:
        r, g, b = hex_to_rgb(hex_color)
        return f"rgba({r}, {g}, {b}, {alpha})"

    def abbreviate_subject(name: str) -> str:
        if not name:
            return "—"
        
        # Remove any bracketed modifiers like [FR], [DE]
        import re
        name = re.sub(r'\[.*?\]', '', name).strip()
        
        if "|" in name:
            return " | ".join(abbreviate_subject(part.strip()) for part in name.split("|"))
        parts = [p for p in name.replace("-", " ").split() if p]
        if len(parts) >= 2:
            return "".join([p[0] for p in parts[:3]]).upper()
        return name[:4].upper()

    def teacher_initials(name: str) -> str:
        if not name:
            return ""
        if "|" in name:
            return " | ".join(teacher_initials(part.strip()) for part in name.split("|"))
        parts = [p for p in name.split() if p]
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()

    day_idx_by_key = {day_keys[i]: i for i in range(len(day_keys))}

    def build_section_schedule(section_id: str):
        week = [[None for _ in range(periods_per_day)] for _ in day_keys]
        overflow = []
        target_section_ids = {str(section_id)}
        section_assignments = [
            a
            for a in state_manager.data.assignments
            if _map_assignment_section_for_view(a.section_id, target_section_ids) == str(section_id)
        ]
        for a in section_assignments:
            mapped_section_id = _map_assignment_section_for_view(a.section_id, target_section_ids) or str(section_id)
            subject_label = _subject_with_split_tag(
                subject_map.get(a.subject_id, a.subject_id),
                raw_section_id=a.section_id,
                mapped_section_id=mapped_section_id,
            )
            for entry_idx, entry in enumerate(a.schedule_entries):
                day = entry.get("day")
                period = entry.get("period")
                item = {
                    "assignment_id": a.id,
                    "entry_idx": entry_idx,
                    "subject": subject_label,
                    "teacher": teacher_map.get(a.teacher_id, a.teacher_id),
                    "section": section_id,
                    "subject_id": a.subject_id,
                    "teacher_id": a.teacher_id
                }
                if day in day_idx_by_key and isinstance(period, int) and 1 <= period <= periods_per_day:
                    d_idx = day_idx_by_key[day]
                    p_idx = period - 1
                    if week[d_idx][p_idx] is None:
                        week[d_idx][p_idx] = item
                    else:
                        # Keep split-language lessons visible in the main cell
                        # instead of hiding them as overflow.
                        existing = week[d_idx][p_idx]
                        existing["subject"] = f"{existing.get('subject', '')} | {item['subject']}"
                        existing["teacher"] = f"{existing.get('teacher', '')} | {item['teacher']}"
                        merged_ids = existing.get("merged_assignment_ids", [existing.get("assignment_id")])
                        merged_ids.append(item["assignment_id"])
                        existing["merged_assignment_ids"] = merged_ids
                else:
                    overflow.append(item)

            missing = max(a.hours_per_week - len(a.schedule_entries), 0)
            for i in range(missing):
                overflow.append({
                    "assignment_id": a.id,
                    "entry_idx": len(a.schedule_entries) + i,
                    "subject": subject_label,
                    "teacher": teacher_map.get(a.teacher_id, a.teacher_id),
                    "section": section_id,
                    "subject_id": a.subject_id,
                    "teacher_id": a.teacher_id
                })

        return week, overflow

    def build_teacher_schedule():
        teacher_grid = {t.id: [[None for _ in range(periods_per_day)] for _ in day_keys] for t in teachers}
        overflow = []
        section_name_map = {str(s.id): s.name for s in sections}
        for a in state_manager.data.assignments:
            mapped_section_ids = _map_assignment_sections_for_view(state_manager.data, a.section_id, visible_section_ids)
            if not mapped_section_ids:
                continue
            if a.teacher_id not in teacher_grid:
                continue
            mapped_section_id = mapped_section_ids[0]
            if is_teaching_group_section(next((section for section in state_manager.data.sections if str(section.id) == str(a.section_id)), None)):
                section_label = next(
                    (section.name for section in state_manager.data.sections if str(section.id) == str(a.section_id)),
                    " + ".join(section_name_map.get(section_id, section_id) for section_id in mapped_section_ids),
                )
            else:
                section_label = " + ".join(section_name_map.get(section_id, section_id) for section_id in mapped_section_ids)
            if str(a.section_id) != str(mapped_section_id):
                lang_code = _extract_split_language_code(str(a.section_id))
                if lang_code:
                    section_label = f"{section_label} [{lang_code}]"
            for entry_idx, entry in enumerate(a.schedule_entries):
                day = entry.get("day")
                period = entry.get("period")
                item = {
                    "assignment_id": a.id,
                    "entry_idx": entry_idx,
                    "subject": subject_map.get(a.subject_id, a.subject_id),
                    "section": section_label,
                    "subject_id": a.subject_id,
                    "teacher_id": a.teacher_id,
                    "section_id": mapped_section_id
                }
                if day in day_idx_by_key and isinstance(period, int) and 1 <= period <= periods_per_day:
                    d_idx = day_idx_by_key[day]
                    p_idx = period - 1
                    if teacher_grid[a.teacher_id][d_idx][p_idx] is None:
                        teacher_grid[a.teacher_id][d_idx][p_idx] = item
                    else:
                        overflow.append(item)
                else:
                    overflow.append(item)
            missing = max(a.hours_per_week - len(a.schedule_entries), 0)
            for i in range(missing):
                overflow.append({
                    "assignment_id": a.id,
                    "entry_idx": len(a.schedule_entries) + i,
                    "subject": subject_map.get(a.subject_id, a.subject_id),
                    "section": section_label,
                    "subject_id": a.subject_id,
                    "teacher_id": a.teacher_id,
                    "section_id": mapped_section_id
                })
        return teacher_grid, overflow

    def report_subject_label(subject_name: str) -> str:
        clean_name = " ".join(str(subject_name or "").replace("[", " ").replace("]", " ").split())
        aliases = {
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
        return aliases.get(clean_name, clean_name if len(clean_name) <= 14 else abbreviate_subject(clean_name))

    def report_section_label(entry: dict) -> str:
        section_label = str(entry.get("section") or entry.get("section_id") or "").strip()
        section_id = str(entry.get("section_id") or "").strip()
        if section_label:
            first_token = section_label.split()[0]
            if first_token:
                return first_token
        return section_id or "—"

    def render_all_teachers_schedule_table(teacher_grid: dict) -> str:
        school_name = str(getattr(state_manager.data, "school_name", "") or "").strip()
        title_html = (
            f'<div class="teacher-report-school">{html.escape(school_name)}</div>'
            if school_name
            else ""
        )
        table_min_width = 190 + (len(day_labels) * periods_per_day * 68)
        day_header_cells = "".join(
            f'<th class="teacher-report-day" colspan="{periods_per_day}">{html.escape(day_label)}</th>'
            for day_label in day_labels
        )
        period_header_cells = "".join(
            f'<th class="teacher-report-period">{_period_label_html(period, prefix=None)}</th>'
            for _day_label in day_labels
            for period in range(1, periods_per_day + 1)
        )

        body_rows = []
        for teacher in teachers:
            teacher_id = str(teacher.id)
            week = teacher_grid.get(teacher.id) or teacher_grid.get(teacher_id) or []
            cells = []
            for day_idx in range(len(day_labels)):
                day_slots = week[day_idx] if day_idx < len(week) else []
                for period_idx in range(periods_per_day):
                    entry = day_slots[period_idx] if period_idx < len(day_slots) else None
                    if not entry:
                        cells.append('<td class="teacher-report-cell empty"></td>')
                        continue
                    entries = entry if isinstance(entry, list) else [entry]
                    lesson_blocks = []
                    lesson_titles = []
                    for item in entries:
                        section_text = report_section_label(item)
                        subject_text = report_subject_label(str(item.get("subject", "")))
                        full_subject = str(item.get("subject", "") or "").strip()
                        full_section = str(item.get("section", "") or section_text).strip()
                        lesson_titles.append(f"{full_section} - {full_subject}".strip(" -"))
                        lesson_blocks.append(
                            '<div class="teacher-report-lesson">'
                            f'<div class="teacher-report-section">{html.escape(section_text)}</div>'
                            f'<div class="teacher-report-subject">{html.escape(subject_text)}</div>'
                            '</div>'
                        )
                    title_attr = _title_attr(" | ".join(lesson_titles))
                    cells.append(
                        f'<td class="teacher-report-cell filled" title="{title_attr}">'
                        f'{"".join(lesson_blocks)}'
                        '</td>'
                    )
            body_rows.append(
                '<tr>'
                f'<th class="teacher-report-name">{html.escape(str(teacher.name))}</th>'
                f'{"".join(cells)}'
                '</tr>'
            )

        return (
            '<div class="teacher-report-wrap">'
            '<div class="teacher-report-titleblock">'
            f'{title_html}'
            '<div class="teacher-report-title">Συνολικό πρόγραμμα εκπαιδευτικών</div>'
            '</div>'
            f'<table class="teacher-report-table" style="min-width:{table_min_width}px;">'
            '<thead>'
            '<tr>'
            f'<th class="teacher-report-name teacher-report-corner" rowspan="2">Εκπαιδευτικός</th>{day_header_cells}'
            '</tr>'
            f'<tr>{period_header_cells}</tr>'
            '</thead>'
            f'<tbody>{"".join(body_rows)}</tbody>'
            '</table>'
            '</div>'
        )

    def apply_dnd_payload(payload: dict) -> bool:
        if not payload or payload.get("action") != "move":
            return False
        assignment_id = payload.get("assignment_id")
        entry_idx = payload.get("entry_idx")
        if assignment_id is None or entry_idx is None:
            return False

        assignment_map = {a.id: a for a in state_manager.data.assignments}
        target_assignment = assignment_map.get(assignment_id)
        if not target_assignment:
            return False

        target_teacher = payload.get("teacher_id")
        if target_teacher and target_assignment.teacher_id != target_teacher:
            return False

        target_section = payload.get("section_id")
        if target_section:
            mapped_target_section = _map_assignment_section_for_view(
                target_assignment.section_id,
                {str(target_section)},
            )
            if mapped_target_section != str(target_section):
                return False

        day_key = payload.get("day")
        period = payload.get("period")
        if period is not None:
            try:
                period = int(period)
            except Exception:
                period = None
        changed = apply_manual_schedule_move(
            input_data=state_manager.data,
            assignment_id=str(assignment_id),
            entry_idx=entry_idx,
            day_key=day_key,
            period=period,
            scope=payload.get("scope") or "section",
            visible_section_ids={str(item) for item in visible_section_ids},
        )
        if changed:
            _mark_manual_schedule_unsaved()
            st.toast("Η αλλαγή εφαρμόστηκε προσωρινά. Πατήστε Αποθήκευση Προγράμματος για να γραφτεί στη βάση.")
        return changed

    def maybe_apply_dnd_from_component() -> None:
        """
        Frontend -> Python bridge for DnD:
        A custom Streamlit component sends a JSON payload on drop.
        We apply it once (dedup by payload id) and render using the updated state.
        """
        payload = dnd_bridge(key="dnd_bridge")
        if not isinstance(payload, dict):
            return

        payload_id = payload.get("id")
        payload_fingerprint = payload_id or "|".join(
            str(payload.get(key, ""))
            for key in ("action", "assignment_id", "entry_idx", "day", "period", "scope", "teacher_id", "section_id")
        )
        if payload_fingerprint and st.session_state.get("last_dnd_id") == payload_fingerprint:
            return
        if payload_fingerprint:
            st.session_state.last_dnd_id = payload_fingerprint

        if apply_dnd_payload(payload):
            st.rerun()

    # Consume any pending DnD action before rendering the page, and ensure the DnD
    # component is mounted exactly once on this page.
    maybe_apply_dnd_from_component()

    if view_scope == "Ανά Τμήμα":
        desired_section_id = _qp_get_first("sched_section")
        if desired_section_id:
            for i, s in enumerate(sections):
                if str(s.id) == str(desired_section_id):
                    default_idx = i
                    break

        selected_section = st.selectbox(
            "Επιλογή Τμήματος",
            options=sections,
            format_func=lambda s: f"{s.name} ({s.id})",
            index=default_idx
        )
        _qp_set_if_changed("sched_section", str(selected_section.id))

        grade_key = selected_section.grade
        default_hours = get_default_hours(school_type, grade_key)
        total_weekly_hours = sum(default_hours.values()) if default_hours else 0

        selected_section_id_str = str(selected_section.id)
        selected_base_section_id = _base_section_id_for_display(selected_section_id_str, selected_section.name)
        current_assignments = [
            a
            for a in state_manager.data.assignments
            if _map_assignment_section_for_view(a.section_id, {selected_section_id_str}) == selected_section_id_str
        ]
        assigned_hours = effective_section_hours(
            base_section_id=selected_base_section_id,
            assignments=state_manager.data.assignments,
            sections_by_id=build_sections_by_id(state_manager.data.sections),
            section_name_by_id=section_name_by_id_all,
        )
        remaining_hours = total_weekly_hours - assigned_hours

        # Summary Metrics
        c1, c2, c3 = st.columns(3)
        with c1:
            st.metric("Σύνολο Ωρών/Εβδ.", total_weekly_hours)
        with c2:
            st.metric("Ανατεθειμένες Ώρες", assigned_hours)
        with c3:
            st.metric("Υπόλοιπο", remaining_hours)

        if total_weekly_hours == 0:
            st.info("Δεν υπάρχουν διαθέσιμες ώρες προγράμματος για αυτό το τμήμα.")
        elif remaining_hours < 0:
            st.warning("⚠️ Έχετε υπερβεί τις ώρες του εβδομαδιαίου προγράμματος.")

        st.divider()
        st.subheader(f"Προεπισκόπηση Προγράμματος: {selected_section.name}")

        if not current_assignments:
            st.info("Δεν υπάρχουν αναθέσεις για αυτό το τμήμα.")
            return

        total_slots = len(day_labels) * periods_per_day
        if assigned_hours > total_slots:
            st.warning(
                f"Οι αναθέσεις ({assigned_hours} ώρες) υπερβαίνουν τα διαθέσιμα slots "
                f"({total_slots}). Θα εμφανιστούν οι πρώτες {total_slots}."
            )
        st.caption("Οι split ξενόγλωσσες ώρες (FR/DE) υπολογίζονται χωρίς διπλομέτρηση στο σύνολο τμήματος.")

        week_slots, overflow_items = build_section_schedule(selected_section.id)



    def build_week_slots(entries):
        week = []
        idx = 0
        for _ in day_labels:
            day_slots = []
            for _ in range(periods_per_day):
                if idx < len(entries):
                    day_slots.append(entries[idx])
                    idx += 1
                else:
                    day_slots.append(None)
            week.append(day_slots)
        return week

    def render_analytic_table(week_slots, cell_mode="section"):
        rows_html = []
        for p in range(1, periods_per_day + 1):
            row_cells = [
                f'<td class="period" title="{_title_attr(_period_help_text(p))}">{_period_label_html(p)}</td>'
            ]
            for d_idx, _ in enumerate(day_labels):
                entry = week_slots[d_idx][p - 1]
                if entry:
                    if cell_mode == "teacher":
                        primary = entry.get("subject", "")
                        secondary = entry.get("section", "")
                    elif cell_mode == "section":
                        primary = entry.get("subject", "")
                        secondary = entry.get("teacher", "")
                    else:
                        primary = entry.get("subject", "")
                        secondary = entry.get("meta", "")
                    cell_html = (
                        '<td class="slot">'
                        f'<div class="subject">{html.escape(primary)}</div>'
                        f'<div class="teacher">{html.escape(secondary)}</div>'
                        '</td>'
                    )
                else:
                    cell_html = '<td class="slot empty">—</td>'
                row_cells.append(cell_html)
            rows_html.append(f"<tr>{''.join(row_cells)}</tr>")

        header_cells = "".join(
            [
                f'<th title="{_title_attr(help_text(d, "Ημέρα του εβδομαδιαίου προγράμματος"))}">{html.escape(d)}</th>'
                for d in day_labels
            ]
        )
        return (
            '<table class="timetable">'
            f'<thead><tr><th title="{_title_attr(help_text("1", "Παράδειγμα διδακτικής ώρας"))}">Ώρα</th>{header_cells}</tr></thead>'
            f'<tbody>{"".join(rows_html)}</tbody>'
            "</table>"
        )

    st.markdown(
        """
        <style>
        .schedule-theme[data-theme="light"] {
            --text-color: #1d1d1f;
            --text-secondary: #6b7280;
            --secondary-bg: #f5f5f7;
            --card-bg: #ffffff;
            --border-color: rgba(60, 60, 67, 0.2);
        }
        .schedule-theme[data-theme="dark"] {
            --text-color: #f5f5f7;
            --text-secondary: #a1a1aa;
            --secondary-bg: #262730;
            --card-bg: #151a24;
            --border-color: rgba(255, 255, 255, 0.12);
        }
        .timetable {
            width: 100%;
            border-collapse: separate;
            border-spacing: 6px;
        }
        .timetable th {
            text-align: center;
            font-weight: 600;
            padding: 10px 8px;
            background: var(--secondary-bg);
            border: 1px solid var(--border-color);
            border-radius: 10px;
        }
        .timetable td {
            vertical-align: top;
            padding: 10px 8px;
            background: var(--card-bg);
            border: 1px solid var(--border-color);
            border-radius: 12px;
            min-height: 64px;
        }
        .timetable td.period {
            text-align: center;
            font-weight: 600;
            background: var(--secondary-bg);
            min-width: 96px;
            vertical-align: middle;
        }
        .period-label-main,
        .period-label-time {
            display: block;
            line-height: 1.12;
            white-space: nowrap;
        }
        .period-label-time {
            margin-top: 2px;
            font-size: 0.72em;
            color: var(--text-secondary);
            font-weight: 650;
        }
        .timetable th.teacher-name {
            text-align: left;
            padding-left: 12px;
            white-space: nowrap;
        }
        .timetable th.day-header {
            text-align: left;
            padding-left: 12px;
            font-weight: 700;
            white-space: nowrap;
        }
        .timetable td.empty {
            color: #777;
            text-align: center;
        }
        .timetable .subject {
            font-weight: 600;
            margin-bottom: 6px;
        }
        .timetable .teacher {
            font-size: 0.85rem;
            opacity: 0.8;
        }
        .teacher-report-wrap {
            width: 100%;
            overflow-x: auto;
            padding: 14px;
            background: #ffffff;
            color: #111111;
            border: 2px solid #111111;
            border-radius: 4px;
        }
        .teacher-report-titleblock {
            text-align: center;
            margin-bottom: 10px;
            color: #111111;
        }
        .teacher-report-school {
            font-size: 1.15rem;
            font-weight: 800;
            line-height: 1.15;
            text-transform: uppercase;
        }
        .teacher-report-title {
            font-size: 1rem;
            font-weight: 700;
            line-height: 1.2;
        }
        .teacher-report-table {
            width: 100%;
            table-layout: fixed;
            border-collapse: collapse;
            background: #ffffff;
            color: #111111;
            font-family: Arial, Helvetica, sans-serif;
        }
        .teacher-report-table th,
        .teacher-report-table td {
            border: 1px solid #111111;
        }
        .teacher-report-day {
            height: 24px;
            padding: 3px 4px;
            text-align: center;
            font-size: 0.86rem;
            font-weight: 700;
            background: #f4f4f4;
        }
        .teacher-report-period {
            width: 68px;
            height: 34px;
            text-align: center;
            font-size: 0.68rem;
            font-weight: 700;
            background: #fafafa;
        }
        .teacher-report-period .period-label-time {
            color: #555555;
        }
        .teacher-report-name {
            position: sticky;
            left: 0;
            z-index: 2;
            width: 190px;
            min-width: 190px;
            max-width: 190px;
            padding: 4px 8px;
            text-align: left;
            vertical-align: middle;
            font-size: 0.78rem;
            font-weight: 700;
            line-height: 1.1;
            background: #ffffff;
            overflow-wrap: anywhere;
        }
        .teacher-report-corner {
            z-index: 4;
            text-align: center;
            background: #f4f4f4;
        }
        .teacher-report-cell {
            width: 68px;
            height: 42px;
            min-height: 42px;
            padding: 2px;
            text-align: center;
            vertical-align: middle;
            background: #ffffff;
        }
        .teacher-report-cell.empty {
            background: #ffffff;
        }
        .teacher-report-lesson + .teacher-report-lesson {
            margin-top: 2px;
            padding-top: 2px;
            border-top: 1px solid #777777;
        }
        .teacher-report-section {
            font-size: 0.96rem;
            font-weight: 800;
            line-height: 1;
            white-space: nowrap;
        }
        .teacher-report-subject {
            margin-top: 1px;
            font-size: 0.52rem;
            font-weight: 600;
            line-height: 1.05;
            overflow-wrap: anywhere;
        }
        </style>
        """,
        unsafe_allow_html=True
    )

    st.markdown(
        """
        <style>
        .dashboard-container {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            display: grid;
            grid-template-columns: 3fr 1fr;
            gap: 24px;
            padding: 10px 0;
            margin-top: 10px;
        }
        .glass-card {
            background: var(--glass-bg);
            backdrop-filter: blur(12px);
            -webkit-backdrop-filter: blur(12px);
            border: 1px solid var(--glass-border);
            border-radius: 24px;
            box-shadow: 0 8px 32px rgba(0, 0, 0, 0.04);
            overflow: hidden;
            display: flex;
            flex-direction: column;
            transition: transform 0.2s ease, box-shadow 0.2s ease;
        }
        .glass-card:hover {
            box-shadow: 0 12px 40px rgba(0, 0, 0, 0.06);
        }
        .card-header {
            padding: 24px 28px;
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            border-bottom: 1px solid var(--glass-border);
            background: var(--card-header-bg);
        }
        .card-title {
            margin: 0;
            font-size: 1.4rem;
            font-weight: 700;
            color: var(--text-color);
            letter-spacing: -0.02em;
        }
        .card-title-small {
            margin: 0;
            font-size: 1.1rem;
            font-weight: 600;
            color: var(--text-color);
        }
        .card-subtitle {
            margin: 4px 0 0 0;
            font-size: 0.9rem;
            color: var(--text-secondary);
            font-weight: 500;
        }
        .badge-pill {
            background: var(--accent-color);
            color: white;
            padding: 6px 16px;
            border-radius: 20px;
            font-weight: 600;
            font-size: 0.9rem;
            box-shadow: 0 4px 12px rgba(0, 122, 255, 0.25);
        }
        .card-body {
            padding: 24px;
            overflow-x: auto;
        }
        .table-container {
            min-width: 600px;
        }
        .premium-table {
            width: 100%;
            border-collapse: separate;
            border-spacing: 0;
            table-layout: fixed;
        }
        .premium-table th.corner-header {
            width: 92px;
        }
        .premium-table th {
            padding: 0 6px 16px;
            text-align: center;
        }
        .premium-table th.hour-header {
            width: 92px;
        }
        .period-pill {
            display: inline-flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 2px;
            min-width: 82px;
            min-height: 38px;
            padding: 6px 8px;
            border-radius: 12px;
            background: var(--secondary-bg);
            border: 1px solid var(--border-color);
            color: var(--text-color);
        }
        .day-pill {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 8px 14px;
            border-radius: 999px;
            background: var(--secondary-bg);
            color: var(--text-color);
            font-weight: 600;
            font-size: 0.9rem;
            border: 1px solid var(--border-color);
            white-space: nowrap;
        }
        .slot-cell {
            padding: 6px;
            vertical-align: top;
            height: 85px;
            min-width: 110px;
        }
        .stats-grid {
            padding: 24px;
            display: grid;
            grid-template-columns: 1fr;
            gap: 16px;
        }
        .stat-item {
            display: flex;
            justify-content: space-between;
            align-items: center;
            background: var(--secondary-bg);
            padding: 12px 16px;
            border-radius: 14px;
        }
        .stat-label {
            color: var(--text-secondary);
            font-size: 0.9rem;
            font-weight: 500;
        }
        .stat-value {
            font-weight: 700;
            font-size: 1.1rem;
            color: var(--text-color);
        }
        .text-blue { color: var(--accent-color); }
        .text-orange { color: var(--warning-color); }
        .divider {
            height: 1px;
            background: var(--border-color);
            opacity: 0.6;
            margin: 0 24px;
        }
        .legend-area {
            padding: 24px;
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
        }
        .legend-chip {
            display: inline-flex;
            align-items: center;
            padding: 6px 12px;
            background: var(--accent-bg, var(--card-bg));
            border: 1px solid var(--border-color);
            border-radius: 100px;
            box-shadow: 0 2px 5px rgba(0,0,0,0.02);
            gap: 8px;
            transition: transform 0.1s;
        }
        .legend-chip:hover {
            transform: scale(1.03);
            background: var(--secondary-bg);
        }
        .chip-icon {
            width: 10px;
            height: 10px;
            border-radius: 50%;
        }
        .chip-main {
            font-weight: 600;
            font-size: 0.85rem;
            color: var(--text-color);
        }
        .chip-meta {
            font-size: 0.75rem;
            color: var(--text-secondary);
        }
        .empty-msg {
            font-style: italic;
            color: var(--text-secondary);
            font-size: 0.9rem;
        }
        @media (max-width: 1000px) {
            .dashboard-container {
                grid-template-columns: 1fr;
            }
            .side-section {
                order: -1;
            }
            .stats-grid {
                grid-template-columns: repeat(3, 1fr);
            }
        }
        </style>
        """,
        unsafe_allow_html=True
    )

    st.markdown(
        """
        <style>
        .slot-card {
            background: var(--card-bg);
            border: 1px solid var(--accent);
            border-radius: 16px;
            height: 100%;
            width: 100%;
            padding: 8px;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: all 0.3s cubic-bezier(0.25, 0.8, 0.25, 1);
            position: relative;
            overflow: hidden;
            cursor: grab;
            user-select: none;
            box-shadow: 0 4px 20px var(--glow), 0 0 0 1px rgba(255,255,255,0.1) inset;
        }
        .slot-card:active {
            cursor: grabbing;
        }
        .slot-card.dragging {
            opacity: 0.7;
            transform: scale(0.98);
        }
        .slot-card.selected {
            outline: 3px solid var(--accent-color);
            outline-offset: 2px;
            box-shadow: 0 0 0 3px rgba(10,132,255,0.25), 0 12px 40px var(--glow);
        }
        .slot-card:hover {
            transform: translateY(-4px) scale(1.02);
            box-shadow: 0 12px 40px var(--glow), 0 0 0 1px var(--accent) inset;
            z-index: 10;
        }
        .slot-card::before {
            content: '';
            position: absolute;
            top: -50%;
            left: -50%;
            width: 200%;
            height: 200%;
            background: linear-gradient(120deg, rgba(255,255,255,0.15), rgba(255,255,255,0.0));
            transform: rotate(30deg);
            opacity: 0.4;
        }
        .slot-content {
            display: flex;
            flex-direction: column;
            align-items: flex-start;
            gap: 2px;
            width: 100%;
            padding-left: 10px;
        }
        .slot-subject {
            font-weight: 700;
            font-size: 0.95rem;
            color: var(--text-color);
            line-height: 1.2;
        }
        .slot-teacher {
            font-size: 0.75rem;
            color: var(--text-secondary);
            font-weight: 500;
            text-transform: uppercase;
            letter-spacing: 0.03em;
        }
        .empty-slot {
            width: 100%;
            height: 100%;
            border-radius: 16px;
            border: 2px dashed var(--border-color);
            opacity: 0.35;
            background: transparent;
        }
        .slot-dropzone {
            width: 100%;
            height: 100%;
        }
        .slot-dropzone.drop-target {
            outline: 2px dashed var(--accent-color);
            outline-offset: 2px;
            border-radius: 16px;
        }
        .overflow-panel {
            margin-top: 20px;
            padding-top: 12px;
            border-top: 1px dashed var(--border-color);
        }
        .overflow-title {
            font-size: 0.85rem;
            font-weight: 600;
            color: var(--text-secondary);
            margin-bottom: 8px;
        }
        .overflow-bin {
            min-height: 64px;
            border: 2px dashed var(--border-color);
            border-radius: 14px;
            padding: 10px;
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            align-items: center;
        }
        .overflow-bin.drop-target {
            border-color: var(--accent-color);
            box-shadow: 0 0 0 2px rgba(10,132,255,0.2);
        }
        .overflow-empty {
            color: var(--text-secondary);
            font-size: 0.85rem;
        }
        </style>
        """,
        unsafe_allow_html=True
    )

    if view_scope == "Ανά Τμήμα" and view_mode == "Αναλυτική":
        st.markdown(
            f'<div class="schedule-theme" data-theme="{theme_mode}">{render_analytic_table(week_slots, cell_mode="section")}</div>',
            unsafe_allow_html=True
        )
        st.caption("Η προβολή δείχνει τα τρέχοντα schedule entries (χειροκίνητα ή από solver).")
        return

    if view_scope == "Συνολικό Πρόγραμμα Εκπαιδευτικών":
        if not teachers:
            st.info("Δεν υπάρχουν εκπαιδευτικοί.")
            return
        teacher_grid, _overflow_items = build_teacher_schedule()
        st.markdown(
            f'<div class="schedule-theme" data-theme="{theme_mode}">{render_all_teachers_schedule_table(teacher_grid)}</div>',
            unsafe_allow_html=True
        )
        st.caption("Η προβολή δείχνει όλους τους εκπαιδευτικούς σε ενιαίο εβδομαδιαίο πίνακα, με στήλες ανά ημέρα και διδακτική ώρα.")
        return

    if view_scope == "Ανά Καθηγητή":
        if not teachers:
            st.info("Δεν υπάρχουν καθηγητές.")
            return
        teacher_grid, overflow_items = build_teacher_schedule()
        teacher_ids = [str(t.id) for t in teachers]

        desired_teacher_id = _qp_get_first("sched_teacher")
        selected_teacher_idx = teacher_ids.index(str(desired_teacher_id)) if str(desired_teacher_id) in teacher_ids else 0
        selected_teacher = st.selectbox(
            "Επιλογή Καθηγητή",
            options=teachers,
            format_func=lambda t: t.name,
            index=selected_teacher_idx
        )
        _qp_set_if_changed("sched_teacher", str(selected_teacher.id))
        selected_teacher_week = teacher_grid[selected_teacher.id]
        selected_overflow_items = [i for i in overflow_items if i.get("teacher_id") == selected_teacher.id]
        selected_teacher_assignments = [
            a
            for a in state_manager.data.assignments
            if a.teacher_id == selected_teacher.id
            and _map_assignment_section_for_view(a.section_id, visible_section_ids) is not None
        ]

        total_weekly_hours = int(selected_teacher.max_weekly_hours or 0)
        assigned_hours = sum(a.hours_per_week for a in selected_teacher_assignments)
        remaining_hours = total_weekly_hours - assigned_hours

        c1, c2, c3 = st.columns(3)
        with c1:
            st.metric("Σύνολο Ωρών/Εβδ.", total_weekly_hours)
        with c2:
            st.metric("Ανατεθειμένες Ώρες", assigned_hours)
        with c3:
            st.metric("Υπόλοιπο", remaining_hours)

        if remaining_hours < 0:
            st.warning("⚠️ Έχετε υπερβεί τις διαθέσιμες ώρες του καθηγητή.")

        st.divider()

        if view_mode == "Αναλυτική":
            st.subheader(f"Προεπισκόπηση Προγράμματος: {selected_teacher.name}")
            st.markdown(
                f'<div class="schedule-theme" data-theme="{theme_mode}">{render_analytic_table(selected_teacher_week, cell_mode="teacher")}</div>',
                unsafe_allow_html=True
            )
            st.caption("Η προβολή δείχνει τα τρέχοντα schedule entries (χειροκίνητα ή από solver).")
            return

        unique_subjects = []
        for a in selected_teacher_assignments:
            if a.subject_id not in [u["id"] for u in unique_subjects]:
                unique_subjects.append({"id": a.subject_id, "name": subject_map.get(a.subject_id, a.subject_id)})

        legend_html = []
        for subj in unique_subjects:
            color = color_for_subject(subj["id"])
            bg = rgba(color, 0.15)
            short = abbreviate_subject(subj["name"])
            legend_html.append(
                f'<div class="legend-chip" style="--accent:{color};--accent-bg:{bg};">'
                f'<div class="chip-icon" style="background:{color};"></div>'
                f'<span class="chip-main">{html.escape(short)}</span>'
                f'<span class="chip-meta">{html.escape(subj["name"])}</span>'
                f'</div>'
            )

        header_cells = "".join(
            [
                f'<th title="{_title_attr(help_text(d, "Ημέρα του προγράμματος"))}"><div class="day-pill" title="{_title_attr(help_text(d, "Ημέρα του προγράμματος"))}">{html.escape(d)}</div></th>'
                for d in day_labels
            ]
        )
        row_html = []
        for period_idx in range(1, periods_per_day + 1):
            cells = []
            for day_idx, _day_label in enumerate(day_labels, start=1):
                day_key = day_keys[day_idx - 1]
                entry = selected_teacher_week[day_idx - 1][period_idx - 1]
                if entry:
                    color = color_for_subject(entry.get("subject_id", ""))
                    bg_color = rgba(color, 0.05) if theme_mode == "light" else rgba(color, 0.1)
                    glow_color = rgba(color, 0.4)
                    subj_short = abbreviate_subject(entry.get("subject", ""))
                    sec_short = entry.get("section_id", "")
                    cells.append(
                        f'<td class="slot-cell p-1">'
                        f'<div class="slot-dropzone" data-day-key="{day_key}" data-period="{period_idx}" '
                        f'data-teacher-id="{html.escape(selected_teacher.id)}">'
                        f'<div class="slot-card draggable-card" draggable="true" '
                        f'data-assignment-id="{html.escape(entry["assignment_id"])}" '
                        f'data-entry-idx="{entry["entry_idx"]}" '
                        f'data-teacher-id="{html.escape(selected_teacher.id)}" '
                        f'data-section-id="{html.escape(entry.get("section_id",""))}" '
                        f'style="--accent:{color}; --card-bg:{bg_color}; --glow:{glow_color};">'
                        f'<div class="slot-content">'
                        f'<span class="slot-subject">{html.escape(subj_short)}</span>'
                        f'<span class="slot-teacher">{html.escape(sec_short)}</span>'
                        f'</div>'
                        f'</div>'
                        f'</div>'
                        f'</td>'
                    )
                else:
                    cells.append(
                        f'<td class="slot-cell empty">'
                        f'<div class="slot-dropzone empty" data-day-key="{day_key}" data-period="{period_idx}" '
                        f'data-teacher-id="{html.escape(selected_teacher.id)}">'
                        f'<div class="empty-slot"></div>'
                        f'</div>'
                        f'</td>'
                    )
            row_html.append(
                f'<tr><th class="hour-header" title="{_title_attr(_period_help_text(period_idx))}"><div class="period-pill" title="{_title_attr(_period_help_text(period_idx))}">{_period_label_html(period_idx, prefix=None)}</div></th>{"".join(cells)}</tr>'
            )

        grid_html = (
            '<div class="table-container">'
            '<table class="premium-table">'
            f'<thead><tr><th class="corner-header"></th>{header_cells}</tr></thead>'
            f'<tbody>{"".join(row_html)}</tbody>'
            '</table>'
            '</div>'
        )

        overflow_html = []
        for item in selected_overflow_items:
            color = color_for_subject(item.get("subject_id", ""))
            bg_color = rgba(color, 0.05) if theme_mode == "light" else rgba(color, 0.1)
            glow_color = rgba(color, 0.4)
            subj_short = abbreviate_subject(item.get("subject", ""))
            sec_short = item.get("section_id", "")
            overflow_html.append(
                f'<div class="slot-card draggable-card" draggable="true" '
                f'data-assignment-id="{html.escape(item["assignment_id"])}" '
                f'data-entry-idx="{item["entry_idx"]}" '
                f'data-teacher-id="{html.escape(selected_teacher.id)}" '
                f'data-section-id="{html.escape(item.get("section_id",""))}" '
                f'style="--accent:{color}; --card-bg:{bg_color}; --glow:{glow_color}; width:120px; height:70px;">'
                f'<div class="slot-content">'
                f'<span class="slot-subject">{html.escape(subj_short)}</span>'
                f'<span class="slot-teacher">{html.escape(sec_short)}</span>'
                f'</div>'
                f'</div>'
            )

        compact_html = f"""
        <div class="schedule-theme" data-theme="{theme_mode}" data-scope="teacher">
        <div class="dashboard-container">
          <div class="glass-card main-section">
            <div class="card-header">
              <div class="header-content">
                <h2 class="card-title">Weekly Schedule</h2>
                <p class="card-subtitle">Συνοπτική προβολή εβδομάδας • Καθηγητής</p>
              </div>
              <div class="header-action">
                <span class="badge-pill">{html.escape(selected_teacher.name)}</span>
              </div>
            </div>
            <div class="card-body">
              {grid_html}
              <div class="overflow-panel">
                <div class="overflow-title">Εκτός grid (drag εδώ όταν είναι γεμάτο)</div>
                <div class="overflow-bin" data-teacher-id="{html.escape(selected_teacher.id)}">
                  {''.join(overflow_html) if overflow_html else '<div class="overflow-empty">Δεν υπάρχουν μαθήματα εκτός grid</div>'}
                </div>
              </div>
            </div>
          </div>

          <div class="glass-card side-section">
            <div class="card-header">
              <h3 class="card-title-small">Επισκόπηση</h3>
            </div>
            <div class="stats-grid">
               <div class="stat-item">
                 <span class="stat-label">Σύνολο</span>
                 <span class="stat-value">{total_weekly_hours}</span>
               </div>
               <div class="stat-item">
                 <span class="stat-label">Αναθέσεις</span>
                 <span class="stat-value text-blue">{assigned_hours}</span>
               </div>
               <div class="stat-item">
                 <span class="stat-label">Υπόλοιπο</span>
                 <span class="stat-value text-orange">{remaining_hours}</span>
               </div>
            </div>

            <div class="divider"></div>

            <div class="card-header">
              <h3 class="card-title-small">Μαθήματα</h3>
            </div>
            <div class="legend-area">
              {''.join(legend_html) if legend_html else '<div class="empty-msg">No assignments yet</div>'}
            </div>
          </div>
        </div>
        </div>
        """
        compact_html = "".join([line.strip() for line in compact_html.splitlines()])
        st.markdown(compact_html, unsafe_allow_html=True)
        st.caption("Η προβολή δείχνει τα τρέχοντα schedule entries (χειροκίνητα ή από solver).")
        return

    def render_week_table(day_filter=None, compact=False):
        header_cells = "".join(
            [
                f'<th title="{_title_attr(help_text(s.id, "Τμήμα του σχολείου, π.χ. A1 ή B2"))}">{html.escape(s.id)}</th>'
                for s in sections
            ]
        )
        rows_html = []
        day_indices = [day_filter] if day_filter is not None else list(range(len(day_labels)))
        for day_idx in day_indices:
            day_label = day_labels[day_idx]
            for p in range(1, periods_per_day + 1):
                day_cell = (
                    f'<th class="day-header" rowspan="{periods_per_day}" title="{_title_attr(help_text(day_label, "Ημέρα του προγράμματος"))}">{html.escape(day_label)}</th>'
                    if p == 1
                    else ''
                )
                row_cells = [
                    day_cell,
                    f'<td class="period" title="{_title_attr(_period_help_text(p))}">{_period_label_html(p)}</td>',
                ]
                for s in sections:
                    entry = week_slots_map.get(s.id, [])[day_idx][p - 1]
                    if entry:
                        if compact:
                            subj_short = abbreviate_subject(entry.get("subject", ""))
                            t_init = teacher_initials(entry.get("teacher", ""))
                            color = color_for_subject(entry.get("subject_id", ""))
                            bg_color = rgba(color, 0.05) if theme_mode == "light" else rgba(color, 0.1)
                            glow_color = rgba(color, 0.4)
                            cell_html = (
                                '<td class="slot">'
                                f'<div class="slot-dropzone" data-day-key="{day_keys[day_idx]}" data-period="{p}" '
                                f'data-section-id="{html.escape(s.id)}">'
                                f'<div class="slot-card draggable-card" draggable="true" '
                                f'data-assignment-id="{html.escape(entry["assignment_id"])}" '
                                f'data-entry-idx="{entry["entry_idx"]}" '
                                f'data-section-id="{html.escape(s.id)}" '
                                f'data-teacher-id="{html.escape(entry.get("teacher_id",""))}" '
                                f'style="--accent:{color}; --card-bg:{bg_color}; --glow:{glow_color};">'
                                f'<div class="slot-content">'
                                f'<span class="slot-subject">{html.escape(subj_short)}</span>'
                                f'<span class="slot-teacher">{html.escape(t_init)}</span>'
                                f'</div>'
                                f'</div>'
                                f'</div>'
                                '</td>'
                            )
                        else:
                            primary = entry.get("subject", "")
                            secondary = entry.get("teacher", "")
                            cell_html = (
                                '<td class="slot">'
                                f'<div class="subject">{html.escape(primary)}</div>'
                                f'<div class="teacher">{html.escape(secondary)}</div>'
                                '</td>'
                            )
                    else:
                        if compact:
                            cell_html = (
                                '<td class="slot">'
                                f'<div class="slot-dropzone empty" data-day-key="{day_keys[day_idx]}" data-period="{p}" '
                                f'data-section-id="{html.escape(s.id)}">'
                                f'<div class="empty-slot"></div>'
                                f'</div>'
                                '</td>'
                            )
                        else:
                            cell_html = '<td class="slot empty">—</td>'
                    row_cells.append(cell_html)
                rows_html.append(f"<tr>{''.join(row_cells)}</tr>")
        table_html = (
            '<table class="timetable week-table">'
            f'<thead><tr><th title="{_title_attr(help_text("Monday", "Παράδειγμα ημέρας"))}">Ημέρα</th><th title="{_title_attr(help_text("1", "Παράδειγμα διδακτικής ώρας"))}">Ώρα</th>{header_cells}</tr></thead>'
            f'<tbody>{"".join(rows_html)}</tbody>'
            "</table>"
        )
        return table_html

    def _compute_filled_slots_from_schedule(
        source_data,
        schedule_source,
        shown_day_indices: list,
    ) -> int:
        assignment_slots = _schedule_entries_by_assignment(schedule_source)
        if not source_data or not assignment_slots:
            return 0

        source_assignment_by_id = {assignment.id: assignment for assignment in source_data.assignments}
        source_section_name_by_id = {
            str(section.id): str(section.name or "")
            for section in source_data.sections
        }
        shown_day_keys = {
            day_keys[idx]
            for idx in shown_day_indices
            if 0 <= idx < len(day_keys)
        }

        occupied = set()
        for assignment_id, entries in assignment_slots.items():
            assignment = source_assignment_by_id.get(assignment_id)
            if not assignment:
                continue
            mapped_section_id = map_assignment_section_for_view_service(
                source_data,
                assignment.section_id,
                {str(item) for item in visible_section_ids},
            )
            if not mapped_section_id:
                continue

            for entry in entries:
                day_key = entry.get("day")
                period = entry.get("period")
                if day_key not in shown_day_keys:
                    continue
                if not isinstance(period, int) or not (1 <= period <= periods_per_day):
                    continue
                occupied.add((str(mapped_section_id), str(day_key), int(period)))

        return len(occupied)

    if view_scope in {"Συνολικό Εβδομάδας", "Ανά Ημέρα"}:
        if not state_manager.data.assignments:
            st.info("Δεν υπάρχουν αναθέσεις για εμφάνιση.")
            return
        week_slots_map = {}
        overflow_all = []
        for sec in sections:
            week_slots_map[sec.id], overflow_items = build_section_schedule(sec.id)
            overflow_all.extend(overflow_items)

        if view_scope == "Ανά Ημέρα":
            desired_day = _qp_get_first("sched_day")
            day_index = day_labels.index(desired_day) if desired_day in day_labels else 0
            day_choice = st.selectbox("Επιλογή Ημέρας", options=day_labels, index=day_index)
            _qp_set_if_changed("sched_day", str(day_choice))
            day_idx = day_labels.index(day_choice)
            table_html = render_week_table(day_filter=day_idx, compact=(view_mode == "Συνοπτική"))
            shown_day_indices = [day_idx]
            title_scope = day_choice
        else:
            table_html = render_week_table(day_filter=None, compact=(view_mode == "Συνοπτική"))
            shown_day_indices = list(range(len(day_labels)))
            title_scope = "Συνολικό Εβδομάδας"

        filled_slots = 0
        seen_subject_ids = set()
        visible_subjects = []
        for sec in sections:
            sec_week = week_slots_map.get(sec.id, [])
            for d_idx in shown_day_indices:
                if d_idx >= len(sec_week):
                    continue
                for p_idx in range(periods_per_day):
                    entry = sec_week[d_idx][p_idx]
                    if not entry:
                        continue
                    filled_slots += 1
                    s_id = entry.get("subject_id")
                    if s_id and s_id not in seen_subject_ids:
                        seen_subject_ids.add(s_id)
                        visible_subjects.append({"id": s_id, "name": subject_map.get(s_id, s_id)})

        total_slots = len(shown_day_indices) * periods_per_day * len(sections)
        empty_slots = max(total_slots - filled_slots, 0)

        c1, c2, c3 = st.columns(3)
        with c1:
            st.metric("Σύνολο Slots", total_slots)
        with c2:
            st.metric("Καλυμμένα Slots", filled_slots)
        with c3:
            st.metric("Κενά Slots", empty_slots)

        pending_candidate_data = st.session_state.get("base_candidate_data")
        pending_candidate_result = st.session_state.get("base_candidate_result")
        if pending_candidate_data is not None and pending_candidate_result is not None:
            pending_filled_slots = _compute_filled_slots_from_schedule(
                source_data=pending_candidate_data,
                schedule_source=pending_candidate_result.schedule,
                shown_day_indices=shown_day_indices,
            )
            pending_empty_slots = max(total_slots - pending_filled_slots, 0)
            st.caption("Υπάρχει pending πρόταση solver. Τα παρακάτω metrics δείχνουν την πρόταση πριν την αποδοχή.")
            p1, p2, p3 = st.columns(3)
            with p1:
                st.metric("Πρόταση - Σύνολο Slots", total_slots)
            with p2:
                st.metric("Πρόταση - Καλυμμένα", pending_filled_slots)
            with p3:
                st.metric("Πρόταση - Κενά", pending_empty_slots)

        st.divider()

        if view_mode == "Συνοπτική":
            legend_html = []
            for subj in visible_subjects:
                color = color_for_subject(subj["id"])
                bg = rgba(color, 0.15)
                short = abbreviate_subject(subj["name"])
                legend_html.append(
                    f'<div class="legend-chip" style="--accent:{color};--accent-bg:{bg};">'
                    f'<div class="chip-icon" style="background:{color};"></div>'
                    f'<span class="chip-main">{html.escape(short)}</span>'
                    f'<span class="chip-meta">{html.escape(subj["name"])}</span>'
                    f'</div>'
                )

            overflow_html = []
            for item in overflow_all:
                color = color_for_subject(item.get("subject_id", ""))
                bg_color = rgba(color, 0.05) if theme_mode == "light" else rgba(color, 0.1)
                glow_color = rgba(color, 0.4)
                subj_short = abbreviate_subject(item.get("subject", ""))
                t_init = teacher_initials(item.get("teacher", ""))
                overflow_html.append(
                    f'<div class="slot-card draggable-card" draggable="true" '
                    f'data-assignment-id="{html.escape(item["assignment_id"])}" '
                    f'data-entry-idx="{item["entry_idx"]}" '
                    f'data-section-id="{html.escape(item.get("section",""))}" '
                    f'data-teacher-id="{html.escape(item.get("teacher_id",""))}" '
                    f'style="--accent:{color}; --card-bg:{bg_color}; --glow:{glow_color}; width:120px; height:70px;">'
                    f'<div class="slot-content">'
                    f'<span class="slot-subject">{html.escape(subj_short)}</span>'
                    f'<span class="slot-teacher">{html.escape(t_init)}</span>'
                    f'</div>'
                    f'</div>'
                )
            empty_html = "<div class='overflow-empty'>Δεν υπάρχουν μαθήματα εκτός grid</div>"
            scope_label = "Ημέρα" if view_scope == "Ανά Ημέρα" else "Εβδομάδα"
            compact_html = f"""
            <div class="schedule-theme" data-theme="{theme_mode}" data-scope="week">
            <div class="dashboard-container">
              <div class="glass-card main-section">
                <div class="card-header">
                  <div class="header-content">
                    <h2 class="card-title">Weekly Schedule</h2>
                    <p class="card-subtitle">Συνοπτική προβολή {scope_label.lower()}</p>
                  </div>
                  <div class="header-action">
                    <span class="badge-pill">{html.escape(title_scope)}</span>
                  </div>
                </div>
                <div class="card-body">
                  {table_html}
                  <div class="overflow-panel">
                    <div class="overflow-title">Εκτός grid (drag εδώ όταν είναι γεμάτο)</div>
                    <div class="overflow-bin" data-section-id="">
                      {''.join(overflow_html) if overflow_html else empty_html}
                    </div>
                  </div>
                </div>
              </div>

              <div class="glass-card side-section">
                <div class="card-header">
                  <h3 class="card-title-small">Επισκόπηση</h3>
                </div>
                <div class="stats-grid">
                   <div class="stat-item">
                     <span class="stat-label">Σύνολο</span>
                     <span class="stat-value">{total_slots}</span>
                   </div>
                   <div class="stat-item">
                     <span class="stat-label">Καλυμμένα</span>
                     <span class="stat-value text-blue">{filled_slots}</span>
                   </div>
                   <div class="stat-item">
                     <span class="stat-label">Κενά</span>
                     <span class="stat-value text-orange">{empty_slots}</span>
                   </div>
                </div>

                <div class="divider"></div>

                <div class="card-header">
                  <h3 class="card-title-small">Μαθήματα</h3>
                </div>
                <div class="legend-area">
                  {''.join(legend_html) if legend_html else '<div class="empty-msg">No assignments yet</div>'}
                </div>
              </div>
            </div>
            </div>
            """
            compact_html = "".join([line.strip() for line in compact_html.splitlines()])
            st.markdown(compact_html, unsafe_allow_html=True)
        else:
            if view_scope == "Ανά Ημέρα":
                st.subheader(f"Προεπισκόπηση Προγράμματος: {title_scope}")
            else:
                st.subheader("Προεπισκόπηση Προγράμματος: Συνολικό Εβδομάδας")
            st.markdown(
                f'<div class="schedule-theme" data-theme="{theme_mode}">{table_html}</div>',
                unsafe_allow_html=True
            )

        st.caption("Η προβολή δείχνει τα τρέχοντα schedule entries (χειροκίνητα ή από solver).")
        return

    # --- COMPACT VIEW (Section) ---
    if view_scope == "Ανά Τμήμα" and view_mode == "Συνοπτική":
        unique_subjects = []
        for a in current_assignments:
            if a.subject_id not in [u["id"] for u in unique_subjects]:
                unique_subjects.append({"id": a.subject_id, "name": subject_map.get(a.subject_id, a.subject_id)})

        legend_html = []
        for subj in unique_subjects:
            color = color_for_subject(subj["id"])
            bg = rgba(color, 0.15)
            short = abbreviate_subject(subj["name"])
            legend_html.append(
                f'<div class="legend-chip" style="--accent:{color};--accent-bg:{bg};">'
                f'<div class="chip-icon" style="background:{color};"></div>'
                f'<span class="chip-main">{html.escape(short)}</span>'
                f'<span class="chip-meta">{html.escape(subj["name"])}</span>'
                f'</div>'
            )

        header_cells = "".join(
            [
                f'<th title="{_title_attr(help_text(d, "Ημέρα του προγράμματος"))}"><div class="day-pill" title="{_title_attr(help_text(d, "Ημέρα του προγράμματος"))}">{html.escape(d)}</div></th>'
                for d in day_labels
            ]
        )

        row_html = []
        for period_idx in range(1, periods_per_day + 1):
            cells = []
            for day_idx, day_label in enumerate(day_labels, start=1):
                day_key = day_keys[day_idx - 1]
                entry = week_slots[day_idx - 1][period_idx - 1]
                if entry:
                    color = color_for_subject(entry.get("subject_id", ""))
                    bg_color = rgba(color, 0.05) if theme_mode == "light" else rgba(color, 0.1)
                    glow_color = rgba(color, 0.4)
                    subj_short = abbreviate_subject(entry["subject"])
                    t_init = teacher_initials(entry["teacher"])
                    cells.append(
                        f'<td class="slot-cell p-1">'
                        f'<div class="slot-dropzone" data-day-key="{day_key}" data-period="{period_idx}" '
                        f'data-section-id="{html.escape(selected_section.id)}">'
                        f'<div class="slot-card draggable-card" draggable="true" '
                        f'data-assignment-id="{html.escape(entry["assignment_id"])}" '
                        f'data-entry-idx="{entry["entry_idx"]}" '
                        f'data-section-id="{html.escape(selected_section.id)}" '
                        f'data-teacher-id="{html.escape(entry.get("teacher_id",""))}" '
                        f'style="--accent:{color}; --card-bg:{bg_color}; --glow:{glow_color};">'
                        f'<div class="slot-content">'
                        f'<span class="slot-subject">{html.escape(subj_short)}</span>'
                        f'<span class="slot-teacher">{html.escape(t_init)}</span>'
                        f'</div>'
                        f'</div>'
                        f'</div>'
                        f'</td>'
                    )
                else:
                    cells.append(
                        f'<td class="slot-cell empty">'
                        f'<div class="slot-dropzone empty" data-day-key="{day_key}" data-period="{period_idx}" '
                        f'data-section-id="{html.escape(selected_section.id)}">'
                        f'<div class="empty-slot"></div>'
                        f'</div>'
                        f'</td>'
                    )
            row_html.append(
                f'<tr><th class="hour-header" title="{_title_attr(_period_help_text(period_idx))}"><div class="period-pill" title="{_title_attr(_period_help_text(period_idx))}">{_period_label_html(period_idx, prefix=None)}</div></th>{"".join(cells)}</tr>'
            )

        grid_html = (
            '<div class="table-container">'
            '<table class="premium-table">'
            f'<thead><tr><th class="corner-header"></th>{header_cells}</tr></thead>'
            f'<tbody>{"".join(row_html)}</tbody>'
            '</table>'
            '</div>'
        )

        overflow_html = []
        for item in overflow_items:
            color = color_for_subject(item.get("subject_id", ""))
            bg_color = rgba(color, 0.05) if theme_mode == "light" else rgba(color, 0.1)
            glow_color = rgba(color, 0.4)
            subj_short = abbreviate_subject(item.get("subject", ""))
            t_init = teacher_initials(item.get("teacher", ""))
            overflow_html.append(
                f'<div class="slot-card draggable-card" draggable="true" '
                f'data-assignment-id="{html.escape(item["assignment_id"])}" '
                f'data-entry-idx="{item["entry_idx"]}" '
                f'data-section-id="{html.escape(selected_section.id)}" '
                f'data-teacher-id="{html.escape(item.get("teacher_id",""))}" '
                f'style="--accent:{color}; --card-bg:{bg_color}; --glow:{glow_color}; width:120px; height:70px;">'
                f'<div class="slot-content">'
                f'<span class="slot-subject">{html.escape(subj_short)}</span>'
                f'<span class="slot-teacher">{html.escape(t_init)}</span>'
                f'</div>'
                f'</div>'
            )

        compact_html = f"""
        <div class="schedule-theme" data-theme="{theme_mode}" data-scope="section">
        <div class="dashboard-container">
          <div class="glass-card main-section">
            <div class="card-header">
              <div class="header-content">
                <h2 class="card-title">Weekly Schedule</h2>
                <p class="card-subtitle">Συνοπτική προβολή εβδομάδας • {school_type.capitalize()}</p>
              </div>
              <div class="header-action">
                <span class="badge-pill">{html.escape(selected_section.name)}</span>
              </div>
            </div>
            <div class="card-body">
              {grid_html}
              <div class="overflow-panel">
                <div class="overflow-title">Εκτός grid (drag εδώ όταν είναι γεμάτο)</div>
                <div class="overflow-bin" data-section-id="{html.escape(selected_section.id)}">
                  {''.join(overflow_html) if overflow_html else '<div class="overflow-empty">Δεν υπάρχουν μαθήματα εκτός grid</div>'}
                </div>
              </div>
            </div>
          </div>

          <div class="glass-card side-section">
            <div class="card-header">
              <h3 class="card-title-small">Επισκόπηση</h3>
            </div>
            <div class="stats-grid">
               <div class="stat-item">
                 <span class="stat-label">Σύνολο</span>
                 <span class="stat-value">{total_weekly_hours}</span>
               </div>
               <div class="stat-item">
                 <span class="stat-label">Αναθέσεις</span>
                 <span class="stat-value text-blue">{assigned_hours}</span>
               </div>
               <div class="stat-item">
                 <span class="stat-label">Υπόλοιπο</span>
                 <span class="stat-value text-orange">{remaining_hours}</span>
               </div>
            </div>

            <div class="divider"></div>

            <div class="card-header">
              <h3 class="card-title-small">Μαθήματα</h3>
            </div>
            <div class="legend-area">
              {''.join(legend_html) if legend_html else '<div class="empty-msg">No assignments yet</div>'}
            </div>
          </div>
        </div>
        </div>
        """
        compact_html = "".join([line.strip() for line in compact_html.splitlines()])

        st.markdown(compact_html, unsafe_allow_html=True)
        st.caption("Η προβολή δείχνει τα τρέχοντα schedule entries (χειροκίνητα ή από solver).")
        return
