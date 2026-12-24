from __future__ import annotations

import json
import re
import unicodedata
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from pandas.api.types import is_scalar
from pydantic import ValidationError
from src.services.section_builder_request import section_builder_question

from src.data_models import (
    ActionType,
    AssistantIntent,
    AssistantSettings,
    Assignment,
    ConstraintType,
    Day,
    EmergencyPlan,
    GlobalConstraint,
    ReplanningRequest,
    Room,
    RoomConstraint,
    ScheduleEntry,
    ScheduledAssignment,
    SchoolScheduleInput,
    Section,
    SectionConstraint,
    Subject,
    SubjectConstraint,
    Teacher,
    TeacherConstraint,
    TimeSlot,
    WeeklySchedule,
)
from src.greek_curriculum import GYMNASIUM_SUBJECTS, get_default_hours, get_default_subjects, get_eligible_teachers
from src.solver_engine import SchoolScheduler, SolverDependencyError, apply_solution_to_input
from src.services.action_executor import (
    ActionExecutionResult,
    _generate_room_id,
    _parse_room_slots,
    _parse_room_type,
    _parse_room_usage_mode,
    execute_assistant_intent,
)
from src.services.assignment_import import (
    resolve_section_for_import,
    resolve_subject_for_import,
    resolve_teacher_for_import,
)
from src.services.assistant_deterministic import build_deterministic_intent
from src.services.assistant_queries import answer_data_query
from src.services.assignment_audit import build_assignment_audit
from src.domain.duties import DutyAssignment, DutyPost
from src.domain.constraints import TeacherConstraint, unsupported_constraint_guidance
from src.services.duty_scheduler import duty_summary, generate_duty_assignments
from src.services.schedule_report import build_schedule_report
from src.services.assistant_workflows import build_split_language_sections_intent
from src.services.excel_export import (
    export_assignments,
    export_constraints,
    export_duties,
    export_emergency,
    export_schedule_editable,
    export_schedule_by_day,
    export_schedule_by_section,
    export_schedule_by_teacher,
    export_schedule_full,
    export_sections,
    export_subjects,
    export_teachers,
)
from src.services.constraint_compliance import evaluate_constraint_compliance, teacher_compliance_summary
from src.services.schedule_entry_editor import apply_manual_schedule_move
from src.services.schedule_web_export import build_public_schedule_html
from src.services.section_setup_service import (
    DEFAULT_MAX_STUDENTS_PER_SECTION,
    build_custom_teaching_groups,
    build_general_sections_for_grade,
    build_language_teaching_groups,
    build_stem_teaching_groups,
    convert_legacy_language_sections,
    find_related_teaching_groups,
    upsert_section_rows,
)
from src.services.section_identity import merge_section_rows, partition_section_rows, prepare_section_rows
from src.services.teaching_group_builder import build_single_teaching_group_row
from src.services.subject_identity import prepare_subject_rows
from src.services.teacher_identity import prepare_teacher_rows
from src.services.preference_scorer import explain_preference_fit
from src.services.schedule_archive import (
    ScheduleArchiveMissingError,
    archive_base_schedule,
    archive_emergency_plan,
    delete_schedule_archive,
    list_schedule_archives,
    read_archive_payload,
    resolve_archive_path,
    restore_base_schedule_archive,
    restore_emergency_plan_archive,
)
from src.split_language_logic import (
    FRENCH_LANGUAGE_SUBJECT_ID,
    GERMAN_LANGUAGE_SUBJECT_ID,
    TWO_LANG_SUBJECT_ID,
    is_two_lang_subject,
)
from src.solvers.common import build_solve_result
from src.state_manager import APP_DATABASE_FILE, StateManager
from src.teaching_group_logic import (
    build_section_name_by_id,
    build_sections_by_id,
    effective_section_hours,
    group_subject_ids_for_section,
    is_teaching_group_section,
    occupied_section_ids_for_requirement,
    section_allows_subject,
)


LANGUAGE_TEACHING_GROUP_SUBJECT_IDS = {
    TWO_LANG_SUBJECT_ID,
    FRENCH_LANGUAGE_SUBJECT_ID,
    GERMAN_LANGUAGE_SUBJECT_ID,
}
STEM_TEACHING_GROUP_SUBJECT_IDS = {"TECH_GYM", "IT_GYM"}

AVAILABILITY_ALLOWED = "allowed"
AVAILABILITY_CONDITIONAL = "conditional"
AVAILABILITY_BLOCKED = "blocked"
AVAILABILITY_TYPE_BY_SCOPE = {
    "teacher": ConstraintType.UNAVAILABLE,
    "subject": ConstraintType.SUBJECT_UNAVAILABLE,
    "section": ConstraintType.SECTION_UNAVAILABLE,
    "room": ConstraintType.ROOM_UNAVAILABLE,
}
AVAILABILITY_CLASS_BY_SCOPE = {
    "teacher": TeacherConstraint,
    "subject": SubjectConstraint,
    "section": SectionConstraint,
    "room": RoomConstraint,
}
AVAILABILITY_TARGET_FIELD_BY_SCOPE = {
    "teacher": "teacher_id",
    "subject": "subject_id",
    "section": "section_id",
    "room": "room_id",
}
AVAILABILITY_TYPES_BY_SCOPE = {
    "teacher": {
        ConstraintType.UNAVAILABLE,
        ConstraintType.MANDATORY_OFF,
        ConstraintType.SPECIFIC_PERIOD_OFF,
    },
    "subject": {ConstraintType.SUBJECT_UNAVAILABLE},
    "section": {ConstraintType.SECTION_UNAVAILABLE},
    "room": {ConstraintType.ROOM_UNAVAILABLE},
}


def _safe_issue_counts(state_manager: StateManager, input_data: Optional[SchoolScheduleInput] = None) -> dict[str, int]:
    try:
        return state_manager.get_validation_issue_counts(input_data=input_data)
    except Exception:
        return {"error": 0, "warning": 0, "info": 0}


def _schedule_entry_count(input_data: SchoolScheduleInput) -> int:
    return sum(
        len(getattr(scheduled, "entries", []) or [])
        for scheduled in getattr(input_data.base_schedule, "scheduled_assignments", []) or []
    )


def _model_json(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return value


def _archive_base_schedule_safely(
    data: SchoolScheduleInput,
    action: str,
    action_label: str,
    *,
    schedule: Optional[WeeklySchedule] = None,
) -> None:
    try:
        archive_base_schedule(data, schedule=schedule, action=action, action_label=action_label)
    except Exception as exc:
        print(f"Error archiving base schedule Excel snapshot: {exc}")


def _archive_emergency_plan_safely(
    data: SchoolScheduleInput,
    plan: EmergencyPlan,
    action: str,
    action_label: str,
) -> None:
    try:
        archive_emergency_plan(data, plan, action=action, action_label=action_label)
    except Exception as exc:
        print(f"Error archiving emergency schedule Excel snapshot: {exc}")


def _archive_record_json(record: Any) -> dict[str, Any]:
    return {
        "path": str(record.path),
        "filename": record.filename,
        "kind": record.kind,
        "saved_at": record.saved_at,
        "display_saved_at": record.display_saved_at,
        "action": record.action,
        "action_label": record.action_label,
        "school_name": record.school_name,
        "entry_count": record.entry_count,
        "plan_id": record.plan_id,
        "day": record.day,
        "display_label": record.display_label(),
        "snapshot_id": record.snapshot_id,
    }


def _result_payload(
    *,
    status: str,
    state_manager: StateManager,
    input_data: Optional[SchoolScheduleInput] = None,
    saved: bool = False,
    applied: Optional[list[str]] = None,
    warnings: Optional[list[str]] = None,
    errors: Optional[list[str]] = None,
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    data = input_data or state_manager.data
    payload: dict[str, Any] = {
        "status": status,
        "saved": saved,
        "applied": list(applied or []),
        "warnings": list(warnings or []),
        "errors": list(errors or []),
        "validation_issue_counts": _safe_issue_counts(state_manager, input_data=data),
        "schedule_entry_count": _schedule_entry_count(data),
    }
    if extra:
        payload.update(extra)
    return payload


def control_status(state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    data = manager.data
    assistant = data.assistant_settings
    return _result_payload(
        status="ok",
        state_manager=manager,
        extra={
            "school": {
                "name": data.school_name,
                "type": getattr(data.school_type, "value", data.school_type),
                "days": [getattr(day, "value", day) for day in data.schedule_frame.days],
                "periods_per_day": data.schedule_frame.periods_per_day,
            },
            "counts": {
                "teachers": len(data.teachers),
                "subjects": len(data.subjects),
                "sections": len(data.sections),
                "rooms": len(data.rooms),
                "teaching_requirements": len(data.teaching_requirements),
                "constraints": len(data.constraints),
                "emergency_plans": len(data.emergency_plans),
            },
            "assistant": {
                "provider": assistant.provider,
                "codex_require_auth0": assistant.codex_require_auth0,
                "codex_admin_write": assistant.codex_admin_write,
                "codex_allow_network": assistant.codex_allow_network,
            },
            "database": {
                "path": APP_DATABASE_FILE,
                "exists": Path(APP_DATABASE_FILE).exists(),
            },
        },
    )


def control_schema() -> dict[str, Any]:
    return {
        "status": "ok",
        "commands": {
            "school-type": "Select school_type gymnasium or gel and populate its catalog in a blank profile.",
            "gel-plans": "Read the GEL plans with their current groups and expected_revision.",
            "gel-groups": "Set or preview a complete pupil partition. grade 1/2/3, kind orientation/language/religion, section_ids, groups [{name,track,members:{section_id:anonymous_number_ranges},shared}].",
            "inspect-school": "Read {collection,query,offset,limit}. Use teachers/subjects/sections/rooms/teaching_requirements or assignments/constraints/solver_rules/schedule_frame/base_schedule/emergency_plans/duty_posts/duty_assignments/duty_excluded_teacher_ids/assistant_settings. The settings view excludes credentials. Unknown collections return supported_collections; correct the read request instead of declaring the requested app function unsupported.",
            "preview-intent": "Read an AssistantIntent or {intent:AssistantIntent}. Resolve and validate all actions without saving. Returns applied/errors/clarification for the proposed transaction.",
            "load-agent-skill": "Read {name} for one skill in the current bundled school-agent catalog.",
            "status": "Return non-secret app state, validation counts, schedule count, and assistant mode.",
            "schedule-workflow": "Independently validate the accepted timetable and return can_create/can_improve.",
            "last-improvement-result": "Read-only matching summary of the currently active improved schedule, or null.",
            "activate-improvement-checkpoint": "Activate only a completed matching independently valid better checkpoint without solving; archives previous schedule and uses revision CAS.",
            "sync-app-database": "Create or refresh the local SQLite app database mirror from school_data.json.",
            "apply-intent": "Read an AssistantIntent JSON payload from stdin, apply it through the same action executor used by the chat UI, optionally generate the schedule, validate, and save.",
            "generate-schedule": "Create and save only when no valid accepted timetable exists; use Improve for an existing valid timetable.",
            "generate-schedule-candidate": "Create a strict preview only when no valid accepted timetable exists.",
            "optimize-schedule-candidate": "Read {prompt}; bounded validated improvement preview, preserving accepted timetable and coverage. Empty prompt starts a fresh search with a matching validated incumbent/checkpoint and the selected shared budget, never internal search resume.",
            "accept-schedule-candidate": "Read {base_schedule} and replace the accepted weekly schedule with that proposal.",
            "refine-schedule-candidate": "Read {base_schedule, candidate_data, feedback}; refine the retained pending timetable with a restricted validated plan and origin metadata, without saving.",
            "update-settings": "Read JSON from stdin and update assistant_settings without printing secret values.",
            "export-constraints-report": "Export a native-formatted display snapshot without reading or changing school data.",
            "export-excel": "Read {kind, output_path} from stdin and write the requested workbook to disk.",
            "import-excel": "Read {kind, input_path} from stdin and import rows into the local school data.",
            "bulk-save-teachers": "Read {teachers:[...]} and replace the saved teachers table, matching the Streamlit teachers data editor.",
            "bulk-save-subjects": "Read {subjects:[...]} and replace the saved subjects table, matching the Streamlit subjects data editor.",
            "bulk-save-sections": "Read {sections:[...], teaching_groups:[...]} and replace the saved section/teaching-group draft, matching the Streamlit section data editors.",
            "bulk-save-assignments": "Read {assignments:[...]} and replace the saved assignment table, matching the Streamlit curriculum editor/import model.",
            "bulk-save-rooms": "Read {rooms:[...]} and replace the saved room draft, matching the Streamlit room-card save flow.",
            "bulk-save-constraints": "Read {constraints:[...]} and replace the saved constraints draft, matching the Streamlit constraints data editor.",
            "move-schedule-entry": "Read a manual schedule move payload and persist the edited base schedule.",
            "validation-report": "Return detailed validation issues and a user-facing summary.",
            "constraint-compliance": "Return the same saved-schedule constraint compliance rows and per-teacher averages shown in the Streamlit schedule page.",
            "preference-memory": "Return scheduling philosophy review counts, learned weights, preferred metrics, and the latest reviews.",
            "assignment-audit": "Return pre-generation assignment load checks for teacher hours and section weekly hours.",
            "clear-schedule": "Clear the accepted weekly schedule, optionally also clearing saved emergency plans.",
            "list-schedule-archives": "Return saved regular and emergency schedule Excel snapshots with metadata for native restore/delete UI.",
            "export-schedule-archive": "Read {path, kind, output_path} and export only the selected archive using its saved names and schedule; do not restore or save school state.",
            "restore-schedule-archive": "Read {path, kind?} and restore a saved regular or emergency schedule snapshot.",
            "delete-schedule-archive": "Read {path} and delete a saved schedule snapshot from schedule_archives.",
            "generate-emergency-schedule": "Read an emergency payload, generate a repaired one-day schedule, and save it as an emergency plan without changing the accepted weekly schedule.",
            "prepare-emergency-request": "Read {text}, resolve one teacher, the local target date and period absences; returns payload or clarification without saving.",
            "generate-emergency-schedule-candidate": "Read an emergency payload, generate a repaired one-day schedule proposal, and return it without saving.",
            "accept-emergency-schedule-candidate": "Read {emergency_plan} and save that pending emergency plan.",
            "refine-emergency-schedule-candidate": "Read {emergency_plan, feedback}, parse feedback with OpenAI/Codex, rerun emergency replanning, and return a replacement pending plan without saving.",
            "delete-emergency-plan": "Delete a saved emergency plan by id or index.",
            "export-public-html": "Read {output_path} from stdin and write the public HTML schedule preview.",
            "seed-defaults": "Read {school_type} from stdin and add missing default curriculum subjects for that school type.",
            "record-schedule-review": "Read {schedule_kind, rating, comment, emergency_plan_id?} from stdin and persist preference feedback for the weekly or emergency schedule.",
            "schedule-preference-fit": "Read {schedule_kind, emergency_plan_id?} and return the same preference-fit explanation shown before saved schedule reviews.",
            "assistant-local": "Read {prompt, conversation?, preview_actions?} from stdin and handle deterministic/local assistant queries and actions without Codex. With preview_actions=true, actionable changes return pending_intent for explicit confirmation before saving.",
            "parse-constraints-rules": "Read {prompt}, parse natural-language constraints/rules with OpenAI/Codex, apply the resulting actions, and save.",
            "build-general-sections": "Read {grade_num,total_students,max_students_per_section,preview_only?} and create/upsert basic sections using the Streamlit section setup service.",
            "build-teaching-groups": "Read a teaching-group builder payload and create language, STEM, single, or custom split groups using the Streamlit section setup service.",
            "convert-legacy-language-sections": "Convert safe legacy _FR/_DE section rows to teaching groups and remap affected assignments.",
            "curriculum-coverage": "Read {section_id} and return the same target/assigned/remaining-hours coverage used by the Streamlit curriculum page.",
            "subject-curriculum": "Read {grade} and return default subject hours/second-language rows for the current school type, matching the Streamlit subjects page.",
            "set-availability-grid": "Read {scope,target_id,grid,clear?} and save/clear the same day-period availability grid used by the Streamlit constraints page.",
        },
        "assistant_intent_shape": {
            "assistant_text": "short user-facing summary",
            "needs_clarification": False,
            "clarification_question": None,
            "actions": [
                {
                    "action_type": "one of ActionType values",
                    "teacher": "TeacherActionPayload for teacher actions",
                    "subject": "SubjectActionPayload for subject actions",
                    "section": "SectionActionPayload for section actions",
                    "room": "RoomActionPayload for room actions",
                    "assignment": "TeachingRequirementActionPayload for assignment actions",
                    "constraint": "ConstraintActionPayload for constraint actions",
                    "school_config": "SchoolConfigActionPayload for school frame/name/type actions",
                    "solver_rules": "SolverRulesActionPayload for solver rule actions",
                }
            ],
        },
        "action_types": [item.value for item in ActionType],
        "safety": [
            "Use commands only for explicit authenticated/admin requests.",
            "Do not echo stored credentials, Auth0 secrets, API keys, or Codex login state.",
            "Prefer apply-intent/generate-schedule/update-settings over hand-editing school_data.json.",
        ],
    }


def _parse_json_payload(payload: str | dict[str, Any] | list[Any]) -> Any:
    if isinstance(payload, (dict, list)):
        return payload
    text = str(payload or "").strip()
    if not text:
        return {}
    return json.loads(text)


def _normalize_excel_key(value: object) -> str:
    text = str(value or "").replace("\u00a0", " ").strip().casefold()
    decomposed = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    text = text.replace("ς", "σ")
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"\s*/\s*", "/", text)
    text = re.sub(r"[\s\-]+", "_", text)
    text = re.sub(r"[^0-9a-zα-ω_/]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text


def _is_missing_excel_value(value: Any) -> bool:
    if value is None:
        return True
    if not is_scalar(value):
        return False
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _is_blank_excel_value(value: Any) -> bool:
    if _is_missing_excel_value(value):
        return True
    return str(value or "").strip() == ""


def _coalesce_excel_series(primary: pd.Series, fallback: pd.Series) -> pd.Series:
    result = primary.copy()
    mask = result.map(_is_blank_excel_value)
    return result.where(~mask, fallback)


def _excel_aliases() -> dict[str, str]:
    aliases = {
        "id": "id",
        "αναγνωριστικο": "id",
        "κωδικος": "id",
        "code": "id",
        "όνομα": "name",
        "ονομα": "name",
        "name": "name",
        "full_name": "name",
        "ονοματεπωνυμο": "name",
        "ειδικότητα": "specialty",
        "ειδικοτητα": "specialty",
        "specialty": "specialty",
        "κλαδος": "specialty",
        "κλάδος": "specialty",
        "max_weekly_hours": "max_weekly_hours",
        "max_hours": "max_weekly_hours",
        "μεγιστες_ωρες": "max_weekly_hours",
        "ώρες": "hours",
        "ωρες": "hours",
        "ωρεσ": "hours",
        "ώρες/εβδ": "hours",
        "ωρες/εβδ": "hours",
        "ωρεσ/εβδ": "hours",
        "ώρες/εβδ.": "hours",
        "ωρες/εβδομαδα": "hours",
        "ωρεσ/εβδομαδα": "hours",
        "ώρες_ανά_εβδομάδα": "hours",
        "ωρες_ανα_εβδομαδα": "hours",
        "ωρεσ_ανα_εβδομαδα": "hours",
        "hours": "hours",
        "hours_per_week": "hours",
        "weekly_hours": "hours",
        "periods": "periods",
        "διδακτικες_ωρες": "hours",
        "τάξη": "grade",
        "ταξη": "grade",
        "grade": "grade",
        "responsible_teacher_id": "responsible_teacher_id",
        "υπεύθυνος_καθηγητής": "responsible_teacher_id",
        "υπευθυνος_καθηγητης": "responsible_teacher_id",
        "βαθμιδα": "grade",
        "μαθητές": "count",
        "μαθητες": "count",
        "μαθητεσ": "count",
        "count": "count",
        "students": "count",
        "πληθος": "count",
        "teaching_group": "is_teaching_group",
        "is_teaching_group": "is_teaching_group",
        "ομάδα_διδασκαλίας": "is_teaching_group",
        "ομαδα_διδασκαλιας": "is_teaching_group",
        "τμήματα_βάσης": "member_section_ids",
        "τμηματα_βασης": "member_section_ids",
        "τμηματα_βασησ": "member_section_ids",
        "member_sections": "member_section_ids",
        "member_section_ids": "member_section_ids",
        "base_sections": "member_section_ids",
        "μαθητές_ανά_τμήμα": "member_student_counts",
        "μαθητες_ανα_τμημα": "member_student_counts",
        "μαθητεσ_ανα_τμημα": "member_student_counts",
        "member_student_counts": "member_student_counts",
        "member_counts": "member_student_counts",
        "member_student_numbers": "member_student_numbers",
        "parallel_group": "parallel_group_id",
        "parallel_group_id": "parallel_group_id",
        "parallel_id": "parallel_group_id",
        "μαθήματα_group": "group_subject_ids",
        "μαθηματα_group": "group_subject_ids",
        "group_subjects": "group_subject_ids",
        "group_subject_ids": "group_subject_ids",
        "τμήμα": "section",
        "τμημα": "section",
        "τμημα/ομαδα": "section",
        "section": "section",
        "section_id": "section",
        "class": "section",
        "class_id": "section",
        "τμημα_id": "section",
        "μάθημα": "subject",
        "μαθημα": "subject",
        "subject": "subject",
        "subject_id": "subject",
        "course": "subject",
        "lesson": "subject",
        "μαθημα_id": "subject",
        "καθηγητής": "teacher",
        "καθηγητης": "teacher",
        "καθηγητησ": "teacher",
        "καθηγητες": "teacher",
        "καθηγητεσ": "teacher",
        "καθηγητής/τρια": "teacher",
        "καθηγητης/τρια": "teacher",
        "εκπαιδευτικος": "teacher",
        "διδασκων": "teacher",
        "teacher": "teacher",
        "teacher_id": "teacher",
        "teacher_name": "teacher",
        "συνδιδασκαλία": "co_teacher_id",
        "συνδιδασκαλια": "co_teacher_id",
        "co_teacher": "co_teacher_id",
        "co_teacher_id": "co_teacher_id",
        "co_teacher_name": "co_teacher_id",
        "συνδιδασκων": "co_teacher_id",
        "assignment_type": "assignment_type",
        "τυπος_αναθεσης": "assignment_type",
        "τύπος_ανάθεσης": "assignment_type",
        "is_lab": "is_lab",
        "εργαστήριο": "is_lab",
        "εργαστηριο": "is_lab",
        "τύπος": "type",
        "τυπος": "type",
        "type": "type",
        "constraint_type": "constraint_type",
        "τυπος_περιορισμου": "constraint_type",
        "τύπος_περιορισμού": "constraint_type",
        "scope": "scope",
        "πεδιο": "scope",
        "στόχος": "target",
        "στοχος": "target",
        "target": "target",
        "hard": "hard",
        "is_hard": "hard",
        "ημέρα": "day",
        "ημερα": "day",
        "day": "day",
        "περίοδος": "period",
        "περιοδος": "period",
        "period": "period",
        "ώρα": "period",
        "ωρα": "period",
        "θεση": "slot_index",
        "θέση": "slot_index",
        "βάρδια": "segment",
        "βαρδια": "segment",
        "shift": "segment",
        "αίθουσα": "room",
        "αιθουσα": "room",
        "room": "room",
        "room_id": "room_id",
        "default_room": "room_id",
        "προτεινομενη_αιθουσα": "room_id",
        "plan_day": "plan_day",
        "ημέρα_σχεδίου": "plan_day",
        "ημερα_σχεδιου": "plan_day",
        "required_teachers": "required_teachers",
        "απαιτουμενοι_καθηγητες": "required_teachers",
        "split_enabled": "split_enabled",
        "split_after_period": "split_after_period",
        "βάρος": "weight",
        "βαρος": "weight",
        "weight": "weight",
        "max_period": "max_period",
        "desired_gaps": "desired_gaps",
        "max_weekly_gaps": "max_weekly_gaps",
        "μέγιστα_κενά_εβδομάδας": "max_weekly_gaps",
        "room_type": "room_type",
        "χρήση": "usage_mode",
        "χρηση": "usage_mode",
        "usage_mode": "usage_mode",
        "χωρητικότητα": "capacity",
        "χωρητικοτητα": "capacity",
        "capacity": "capacity",
        "ποστο": "name",
        "πόστο": "name",
        "post": "name",
        "duty_post": "name",
    }
    return {_normalize_excel_key(key): value for key, value in aliases.items()}


def _normalize_excel_columns(df: pd.DataFrame) -> pd.DataFrame:
    aliases = _excel_aliases()
    result: dict[str, pd.Series] = {}
    for index, column in enumerate(df.columns):
        normalized = _normalize_excel_key(column)
        canonical = aliases.get(normalized, normalized)
        series = df.iloc[:, index]
        if canonical in result:
            result[canonical] = _coalesce_excel_series(result[canonical], series)
        else:
            result[canonical] = series
    return pd.DataFrame(result)


def _apply_kind_specific_excel_columns(df: pd.DataFrame, kind: str) -> pd.DataFrame:
    kind_key = _excel_kind_key(kind)
    result = df.copy()
    id_source_by_kind = {
        "teachers": "teacher",
        "subjects": "subject",
        "sections": "section",
        "rooms": "room_id",
    }
    id_source = id_source_by_kind.get(kind_key)
    if id_source and "id" not in result.columns and id_source in result.columns:
        result["id"] = result[id_source]
    if kind_key == "rooms" and "id" not in result.columns and "room" in result.columns:
        result["id"] = result["room"]
    return result


EXCEL_KIND_EXPECTED_COLUMNS = {
    "teachers": {"name", "id", "specialty", "max_weekly_hours", "hours"},
    "subjects": {"name", "id", "is_lab"},
    "sections": {"name", "grade", "count", "id", "is_teaching_group", "member_section_ids", "member_student_counts", "member_student_numbers", "parallel_group_id", "group_subject_ids", "responsible_teacher_id"},
    "rooms": {"name", "id", "room_type", "type", "usage_mode", "capacity", "is_lab", "section", "subject", "day", "period"},
    "assignments": {"section", "subject", "teacher", "hours", "id", "assignment_type", "co_teacher_id", "room_id", "day", "period"},
    "curriculum": {"section", "subject", "teacher", "hours", "id", "assignment_type", "co_teacher_id", "room_id", "day", "period"},
    "constraints": {"constraint_type", "type", "scope", "target", "teacher", "subject", "section", "room", "room_id", "day", "period", "periods", "hard", "weight"},
    "schedule": {"id", "day", "period", "section", "subject", "teacher", "room", "room_id"},
    "duties": {"name", "required_teachers", "split_enabled", "split_after_period", "day", "teacher", "slot_index", "segment"},
    "emergency": {"id", "plan_day", "day", "period", "section", "subject", "teacher", "room", "room_id"},
}


EXCEL_KIND_REQUIRED_COLUMN_SETS = {
    "teachers": [{"name"}],
    "subjects": [{"name"}],
    "sections": [{"name", "grade"}],
    "rooms": [{"name"}],
    "assignments": [{"section", "subject", "teacher", "hours"}, {"section", "subject", "teacher", "day", "period"}],
    "curriculum": [{"section", "subject", "teacher", "hours"}, {"section", "subject", "teacher", "day", "period"}],
    "constraints": [{"constraint_type"}, {"type"}],
    "schedule": [{"id", "day", "period"}, {"section", "subject", "teacher", "day", "period"}],
    "duties": [{"name"}],
    "emergency": [{"section", "subject", "teacher", "day", "period"}, {"section", "subject", "teacher"}],
}


def _excel_kind_key(kind: str) -> str:
    normalized = str(kind or "").strip().lower().replace("-", "_")
    return "assignments" if normalized == "curriculum" else normalized


def _excel_columns_satisfy_kind(df: pd.DataFrame, kind: str) -> bool:
    required_sets = EXCEL_KIND_REQUIRED_COLUMN_SETS.get(_excel_kind_key(kind), [])
    if not required_sets:
        return True
    columns = set(df.columns)
    return any(required.issubset(columns) for required in required_sets)


def _excel_missing_columns_message(df: pd.DataFrame, kind: str, required_sets: list[set[str]] | None = None) -> str:
    required_sets = required_sets or EXCEL_KIND_REQUIRED_COLUMN_SETS.get(_excel_kind_key(kind), [])
    expected = " ή ".join(", ".join(sorted(required)) for required in required_sets) if required_sets else "(κανένα)"
    found = ", ".join(str(column) for column in df.columns) or "(καμία)"
    return f"Λείπουν οι στήλες {expected}. Βρέθηκαν: {found}."


def _require_excel_columns(df: pd.DataFrame, kind: str, required_sets: list[set[str]] | None = None) -> None:
    required_sets = required_sets or EXCEL_KIND_REQUIRED_COLUMN_SETS.get(_excel_kind_key(kind), [])
    if required_sets and not any(required.issubset(set(df.columns)) for required in required_sets):
        raise ValueError(_excel_missing_columns_message(df, kind, required_sets))


def _detect_excel_header_row(input_path: Path, kind: str) -> Optional[int]:
    expected = EXCEL_KIND_EXPECTED_COLUMNS.get(_excel_kind_key(kind), set())
    if not expected:
        return None
    try:
        probe = pd.read_excel(input_path, header=None, nrows=25)
    except Exception:
        return None

    aliases = _excel_aliases()
    best_row: Optional[int] = None
    best_score = 0
    for row_index, row in probe.iterrows():
        canonical_values = {
            aliases.get(_normalize_excel_key(value), _normalize_excel_key(value))
            for value in row.tolist()
            if not _is_blank_excel_value(value)
        }
        score = len(canonical_values & expected)
        if score > best_score:
            best_row = int(row_index)
            best_score = score
    return best_row if best_score >= 2 else None


def _read_import_excel(input_path: Path, kind: str) -> pd.DataFrame:
    df = _apply_kind_specific_excel_columns(_normalize_excel_columns(pd.read_excel(input_path)), kind)
    if _excel_columns_satisfy_kind(df, kind):
        return df

    header_row = _detect_excel_header_row(input_path, kind)
    if header_row is None or header_row == 0:
        return df
    detected_df = _apply_kind_specific_excel_columns(_normalize_excel_columns(pd.read_excel(input_path, header=header_row)), kind)
    return detected_df if _excel_columns_satisfy_kind(detected_df, kind) else df


def _school_type_key(value: Any) -> str:
    school_type = getattr(value, "value", value)
    return str(school_type or "gymnasium").strip().lower() or "gymnasium"


def _ensure_subject_catalog_for_assignment_import(data: SchoolScheduleInput) -> int:
    existing_ids = {
        str(getattr(subject, "id", "") or "").strip()
        for subject in getattr(data, "subjects", []) or []
        if str(getattr(subject, "id", "") or "").strip()
    }
    added = 0
    for subject in get_default_subjects(_school_type_key(getattr(data, "school_type", "gymnasium"))):
        subject_id = str(getattr(subject, "id", "") or "").strip()
        if not subject_id or subject_id in existing_ids:
            continue
        data.subjects.append(subject)
        existing_ids.add(subject_id)
        added += 1
    return added


def _assignment_row_error(
    row_number: int,
    *,
    teacher_value: str,
    subject_value: str,
    section_value: str,
    hours: int,
    teacher_found: bool,
    subject_found: bool,
    section_found: bool,
) -> str:
    missing: list[str] = []
    if not teacher_found:
        missing.append(f"καθηγητής='{teacher_value or '(κενό)'}'")
    if not subject_found:
        missing.append(f"μάθημα='{subject_value or '(κενό)'}'")
    if not section_found:
        missing.append(f"τμήμα='{section_value or '(κενό)'}'")
    if hours <= 0:
        missing.append(f"ώρες='{hours}'")
    return f"Row {row_number}: δεν αντιστοιχίστηκε " + ", ".join(missing) + "."


def _excel_value(row: dict[str, Any], key: str, default: Any = "") -> Any:
    value = row.get(key, default)
    if _is_missing_excel_value(value):
        return default
    return value


def _excel_bool(value: Any, default: bool = False) -> bool:
    if _is_missing_excel_value(value):
        return default
    if isinstance(value, bool):
        return value
    token = str(value or "").strip().casefold()
    if token in {"1", "true", "yes", "y", "ναι", "nai", "on"}:
        return True
    if token in {"0", "false", "no", "n", "όχι", "οχι", "oxi", "off"}:
        return False
    return default


def _excel_int(value: Any, default: int = 0) -> int:
    if _is_missing_excel_value(value):
        return default
    try:
        return int(float(value))
    except Exception:
        return default


_IMPORT_DAY_ALIASES = {
    "monday": "Monday", "δευτερα": "Monday", "δευτέρα": "Monday",
    "tuesday": "Tuesday", "τριτη": "Tuesday", "τρίτη": "Tuesday",
    "wednesday": "Wednesday", "τεταρτη": "Wednesday", "τετάρτη": "Wednesday",
    "thursday": "Thursday", "πεμπτη": "Thursday", "πέμπτη": "Thursday",
    "friday": "Friday", "παρασκευη": "Friday", "παρασκευή": "Friday",
    "saturday": "Saturday", "σαββατο": "Saturday", "σάββατο": "Saturday",
    "sunday": "Sunday", "κυριακη": "Sunday", "κυριακή": "Sunday",
}


def _parse_import_day(value: Any) -> Optional[str]:
    """Μετατρέπει ελληνικό/αγγλικό όνομα ημέρας σε canonical English value."""
    if _is_missing_excel_value(value):
        return None
    text = str(value).strip().lower()
    return _IMPORT_DAY_ALIASES.get(text)


def _clean_text(value: object) -> str:
    if _is_missing_excel_value(value):
        return ""
    return str(value).strip()


def _csv_tokens(value: Any) -> list[str]:
    if _is_missing_excel_value(value):
        return []
    if isinstance(value, str):
        return [
            token.strip()
            for chunk in value.splitlines()
            for token in chunk.replace(";", ",").split(",")
            if token.strip()
        ]
    if isinstance(value, (list, tuple, set)):
        return [_clean_text(item) for item in value if _clean_text(item)]
    return [_clean_text(value)] if _clean_text(value) else []


def _member_student_counts(value: Any) -> dict[str, int]:
    if _is_missing_excel_value(value):
        return {}
    if isinstance(value, dict):
        result: dict[str, int] = {}
        for section_id, count in value.items():
            token = _clean_text(section_id)
            if token:
                result[token] = max(_excel_int(count, 0), 0)
        return result
    text = _clean_text(value)
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except Exception:
        parsed = None
    if isinstance(parsed, dict):
        return _member_student_counts(parsed)

    result: dict[str, int] = {}
    for chunk in text.replace(";", ",").replace("|", ",").split(","):
        part = chunk.strip()
        if not part:
            continue
        if ":" in part:
            section_id, count = part.split(":", 1)
        elif "=" in part:
            section_id, count = part.split("=", 1)
        else:
            bits = part.split()
            if len(bits) < 2:
                continue
            section_id, count = bits[0], bits[-1]
        token = _clean_text(section_id)
        if token:
            result[token] = max(_excel_int(count, 0), 0)
    return result


def _section_rows(input_data: SchoolScheduleInput) -> list[dict[str, Any]]:
    return [section.model_dump(mode="json") for section in input_data.sections]


def _subject_name_by_id(input_data: SchoolScheduleInput) -> dict[str, str]:
    return {
        str(subject.id): str(subject.name)
        for subject in input_data.subjects
        if str(getattr(subject, "id", "") or "").strip()
    }


def _teaching_group_subject_conflict_tokens(subject_ids: list[str]) -> set[str]:
    normalized_subject_ids = {
        _clean_text(subject_id)
        for subject_id in list(subject_ids or [])
        if _clean_text(subject_id)
    }
    conflict_tokens = set(normalized_subject_ids)
    if normalized_subject_ids & LANGUAGE_TEACHING_GROUP_SUBJECT_IDS:
        conflict_tokens.add("__LANG__")
    if normalized_subject_ids & STEM_TEACHING_GROUP_SUBJECT_IDS:
        conflict_tokens.add("__STEM__")
    return conflict_tokens


def _conflicting_teaching_group_indices(existing_rows: list[dict[str, Any]], incoming_rows: list[dict[str, Any]]) -> set[int]:
    incoming_descriptors: list[tuple[set[str], set[str]]] = []
    for row in list(incoming_rows or []):
        member_section_ids = {
            _clean_text(section_id)
            for section_id in list(row.get("member_section_ids", []) or [])
            if _clean_text(section_id)
        }
        subject_tokens = _teaching_group_subject_conflict_tokens(list(row.get("group_subject_ids", []) or []))
        if member_section_ids and subject_tokens:
            incoming_descriptors.append((member_section_ids, subject_tokens))

    conflicting_indices: set[int] = set()
    for index, row in enumerate(list(existing_rows or [])):
        if not bool(row.get("is_teaching_group", False)):
            continue
        existing_member_ids = {
            _clean_text(section_id)
            for section_id in list(row.get("member_section_ids", []) or [])
            if _clean_text(section_id)
        }
        existing_subject_tokens = _teaching_group_subject_conflict_tokens(list(row.get("group_subject_ids", []) or []))
        if not existing_member_ids or not existing_subject_tokens:
            continue
        for incoming_member_ids, incoming_subject_tokens in incoming_descriptors:
            if existing_member_ids & incoming_member_ids and existing_subject_tokens & incoming_subject_tokens:
                conflicting_indices.add(index)
                break
    return conflicting_indices


def _member_sections_from_ids(manager: StateManager, member_section_ids: list[str]) -> tuple[list[Section], list[str]]:
    sections_by_id = {
        _clean_text(section.id): section
        for section in manager.data.sections
        if _clean_text(section.id)
    }
    member_sections: list[Section] = []
    missing_ids: list[str] = []
    for section_id in member_section_ids:
        token = _clean_text(section_id)
        if not token:
            continue
        section = sections_by_id.get(token)
        if section is None:
            missing_ids.append(token)
        else:
            member_sections.append(section)
    return member_sections, missing_ids


def build_general_sections_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("general section payload must be a JSON object")
        question = section_builder_question(parsed)
        if question:
            return _result_payload(
                status="needs_attention", state_manager=manager, saved=False,
                extra={"needs_clarification": True, "clarification_question": question, "sections": []},
            )
        grade_num = _clean_text(parsed.get("grade_num") or parsed.get("grade") or "1")
        total_students = int(parsed.get("total_students") or 0)
        max_students = int(parsed.get("max_students_per_section") or DEFAULT_MAX_STUDENTS_PER_SECTION)
        preview_only = bool(parsed.get("preview_only", False))
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο section builder payload: {exc}"])

    generated_rows = build_general_sections_for_grade(
        grade_num=grade_num,
        total_students=total_students,
        existing_section_rows=_section_rows(manager.data),
        max_students_per_section=max_students,
    )
    if not generated_rows:
        return _result_payload(
            status="needs_attention",
            state_manager=manager,
            warnings=["Δεν δημιουργήθηκαν τμήματα. Ελέγξτε το σύνολο μαθητών και το μέγιστο ανά τμήμα."],
            extra={"sections": []},
        )

    if preview_only:
        return _result_payload(
            status="ok",
            state_manager=manager,
            applied=[f"Προεπισκόπηση {len(generated_rows)} βασικών τμημάτων."],
            extra={"sections": generated_rows},
        )

    merged_rows = upsert_section_rows(_section_rows(manager.data), generated_rows)
    manager.update_sections_from_dicts(merged_rows)
    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=[f"Προστέθηκαν/ενημερώθηκαν {len(generated_rows)} βασικά τμήματα."],
        extra={"sections": generated_rows},
    )


def build_teaching_groups_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("teaching group payload must be a JSON object")
        preset = _clean_text(parsed.get("preset") or "language").lower()
        member_section_ids = [
            _clean_text(item)
            for item in list(parsed.get("member_section_ids") or [])
            if _clean_text(item)
        ]
        parallel_group_id = _clean_text(parsed.get("parallel_group_id")) or None
        preview_only = bool(parsed.get("preview_only", False))
        replace_conflicts = bool(parsed.get("replace_conflicts", True))
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο teaching-group payload: {exc}"])

    member_sections, missing_member_ids = _member_sections_from_ids(manager, member_section_ids)
    if missing_member_ids:
        return _result_payload(
            status="error",
            state_manager=manager,
            errors=["Άγνωστα βασικά τμήματα: " + ", ".join(missing_member_ids)],
        )
    if not member_sections:
        return _result_payload(status="error", state_manager=manager, errors=["Χρειάζεται τουλάχιστον ένα member section."])

    existing_rows = _section_rows(manager.data)
    subject_names = _subject_name_by_id(manager.data)
    try:
        if preset == "language":
            incoming_rows = build_language_teaching_groups(
                member_sections,
                french_count=int(parsed.get("french_count") or 0),
                german_count=int(parsed.get("german_count") or 0),
                french_member_counts=parsed.get("french_member_counts"),
                german_member_counts=parsed.get("german_member_counts"),
                parallel_group_id=parallel_group_id,
                existing_section_rows=existing_rows,
            )
        elif preset == "stem":
            incoming_rows = build_stem_teaching_groups(
                member_sections,
                technology_count=int(parsed.get("group_a_count", parsed.get("technology_count")) or 0),
                it_count=int(parsed.get("group_b_count", parsed.get("it_count")) or 0),
                technology_member_counts=parsed.get("group_a_member_counts", parsed.get("technology_member_counts")),
                it_member_counts=parsed.get("group_b_member_counts", parsed.get("it_member_counts")),
                separate_primary_hours=parsed.get("separate_primary_hours", True),
                parallel_group_id=parallel_group_id,
                existing_section_rows=existing_rows,
            )
        elif preset == "single":
            subject_id = _clean_text(parsed.get("subject_id"))
            if not subject_id:
                raise ValueError("Το single group χρειάζεται subject_id.")
            incoming_rows = [
                build_single_teaching_group_row(
                    member_sections,
                    subject_id=subject_id,
                    subject_label=subject_names.get(subject_id, subject_id),
                    student_count=int(parsed.get("student_count") or 0),
                    name=_clean_text(parsed.get("name")) or None,
                )
            ]
        elif preset == "custom":
            custom_specs = []
            for raw_spec in list(parsed.get("custom_group_specs") or []):
                if not isinstance(raw_spec, dict):
                    continue
                subject_id = _clean_text(raw_spec.get("subject_id"))
                if not subject_id:
                    continue
                custom_specs.append(
                    {
                        "subject_id": subject_id,
                        "label": _clean_text(raw_spec.get("label")) or subject_names.get(subject_id, subject_id),
                    }
                )
            if not custom_specs:
                raise ValueError("Το custom split χρειάζεται τουλάχιστον ένα subject_id.")
            incoming_rows = build_custom_teaching_groups(
                member_sections,
                custom_group_specs=custom_specs,
                custom_counts=[int(value or 0) for value in list(parsed.get("custom_counts") or [])],
                custom_member_counts=parsed.get("custom_member_counts"),
                parallel_group_id=parallel_group_id,
                existing_section_rows=existing_rows,
            )
        else:
            raise ValueError(f"Άγνωστο teaching-group preset: {preset}")
    except (TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία δημιουργίας teaching groups: {exc}"])

    if preview_only:
        return _result_payload(
            status="ok",
            state_manager=manager,
            applied=[f"Προεπισκόπηση {len(incoming_rows)} teaching groups."],
            extra={"sections": incoming_rows},
        )

    rows_to_keep = list(existing_rows)
    removed_conflicts = 0
    if replace_conflicts:
        conflicts = _conflicting_teaching_group_indices(existing_rows, incoming_rows)
        removed_conflicts = len(conflicts)
        rows_to_keep = [row for index, row in enumerate(existing_rows) if index not in conflicts]

    merged_rows = upsert_section_rows(rows_to_keep, incoming_rows)
    try:
        manager.update_sections_from_dicts(merged_rows)
    except ValueError as exc:
        return _result_payload(status="error", state_manager=manager, errors=[str(exc)])
    applied = [f"Δημιουργήθηκαν/ενημερώθηκαν {len(incoming_rows)} teaching groups."]
    if removed_conflicts:
        applied.append(f"Αντικαταστάθηκαν {removed_conflicts} conflicting groups.")
    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=applied,
        extra={"sections": incoming_rows, "removed_conflicts": removed_conflicts},
    )


def convert_legacy_language_sections_payload(
    payload: str | dict[str, Any] = "",
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload) if payload else {}
        if parsed and not isinstance(parsed, dict):
            raise ValueError("legacy conversion payload must be a JSON object")
        preview_only = bool((parsed or {}).get("preview_only", False))
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο legacy conversion payload: {exc}"])

    migrated_rows, remapped_section_ids, detections = convert_legacy_language_sections(
        manager.data.sections,
        assignments=manager.data.assignments,
    )
    blocked = [item.base_section_id for item in detections if not item.safe_to_migrate]
    if preview_only:
        return _result_payload(
            status="ok",
            state_manager=manager,
            warnings=(["Blocked legacy splits: " + ", ".join(blocked)] if blocked else []),
            extra={
                "sections": migrated_rows,
                "remapped_section_ids": remapped_section_ids,
                "blocked_legacy_splits": blocked,
            },
        )

    if not remapped_section_ids:
        warnings = ["Δεν βρέθηκαν ασφαλή legacy _FR/_DE sections για μετατροπή."]
        if blocked:
            warnings.append("Θέλουν χειροκίνητο έλεγχο: " + ", ".join(blocked))
        return _result_payload(status="needs_attention", state_manager=manager, warnings=warnings)

    manager.data.sections = [Section(**row) for row in migrated_rows]
    for assignment in manager.data.assignments:
        current_section_id = _clean_text(getattr(assignment, "section_id", ""))
        if current_section_id in remapped_section_ids:
            assignment.section_id = remapped_section_ids[current_section_id]
    manager.data.assignments = [
        Assignment(**assignment.model_dump(mode="json"))
        if hasattr(assignment, "model_dump")
        else Assignment(**assignment)
        for assignment in manager.data.assignments
    ]
    manager.save_data(manager.data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=[f"Μετατράπηκαν {len(remapped_section_ids)} legacy language sections σε teaching groups."],
        warnings=(["Blocked legacy splits: " + ", ".join(blocked)] if blocked else []),
        extra={"remapped_section_ids": remapped_section_ids, "blocked_legacy_splits": blocked},
    )


def _grade_key_for_section(section: Section) -> str:
    grade = _clean_text(getattr(section, "grade", "")).upper()
    name = _clean_text(getattr(section, "name", "")).upper()
    token = grade or name
    if token.startswith(("2", "B", "Β")):
        return "B"
    if token.startswith(("3", "C", "G", "Γ")):
        return "C"
    return "A"


def curriculum_coverage_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("curriculum coverage payload must be a JSON object")
        section_id = _clean_text(parsed.get("section_id"))
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο coverage payload: {exc}"])

    sections = list(manager.data.sections or [])
    selected_section = next((section for section in sections if section.id == section_id), None)
    if selected_section is None:
        return _result_payload(status="error", state_manager=manager, errors=[f"Άγνωστο τμήμα: {section_id}"])

    school_type_obj = manager.data.school_type or "gymnasium"
    school_type = getattr(school_type_obj, "value", school_type_obj)
    grade_key = _grade_key_for_section(selected_section)
    default_hours = get_default_hours(str(school_type), grade_key)
    subject_names = _subject_name_by_id(manager.data)
    if school_type == "gel":
        from src.services.gel_validation import section_targets, target_total
        from src.gel_curriculum import GEL_SUBJECT_NAMES
        default_hours = section_targets(manager.data, selected_section)
        subject_names = {**GEL_SUBJECT_NAMES, **subject_names}

    def expand_display_subject_ids(subject_ids: list[str]) -> list[str]:
        expanded_ids = []
        for raw_subject_id in list(subject_ids or []):
            subject_id = str(raw_subject_id)
            if subject_id == TWO_LANG_SUBJECT_ID:
                expanded_ids.extend([FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID])
            else:
                expanded_ids.append(subject_id)
        deduped_ids = []
        for subject_id in expanded_ids:
            if subject_id not in deduped_ids:
                deduped_ids.append(subject_id)
        return deduped_ids

    def target_hours_for_subject(subject_id: str) -> int:
        if selected_section.rotation is not None:
            return selected_section.rotation.subject_hours.get(subject_id, 0)
        if subject_id in default_hours:
            base_hours = int(default_hours.get(subject_id, 0) or 0)
        elif is_two_lang_subject(subject_id):
            base_hours = int(default_hours.get(TWO_LANG_SUBJECT_ID, 0) or 0)
        else:
            base_hours = 0
        return base_hours

    valid_subject_ids = [
        subject["id"]
        for subject in GYMNASIUM_SUBJECTS
        if int(default_hours.get(subject["id"], 0) or 0) > 0
    ]
    extra_subject_ids = [
        subject_id
        for subject_id, hours in default_hours.items()
        if int(hours or 0) > 0 and subject_id not in valid_subject_ids
    ]
    valid_subject_ids.extend(extra_subject_ids)
    valid_subject_ids = expand_display_subject_ids(valid_subject_ids)
    if is_teaching_group_section(selected_section):
        allowed_subject_ids = group_subject_ids_for_section(selected_section)
        if allowed_subject_ids:
            valid_subject_ids = [
                subject_id
                for subject_id in valid_subject_ids
                if section_allows_subject(selected_section, subject_id)
            ]
            for subject_id in expand_display_subject_ids(allowed_subject_ids):
                if subject_id not in valid_subject_ids:
                    valid_subject_ids.append(subject_id)

    sections_by_id = build_sections_by_id(manager.data.sections)
    section_name_by_id = build_section_name_by_id(manager.data.sections)

    def assignment_applies_to_selected_section(assignment: Any) -> bool:
        assignment_section_id = _clean_text(getattr(assignment, "section_id", ""))
        if assignment_section_id == selected_section.id:
            return True
        if is_teaching_group_section(selected_section):
            return False
        return selected_section.id in occupied_section_ids_for_requirement(
            assignment,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )

    section_assignments = [
        assignment
        for assignment in manager.data.assignments
        if assignment_applies_to_selected_section(assignment)
    ]
    assigned_by_subject: dict[str, int] = {}
    for assignment in section_assignments:
        subject_id = _clean_text(getattr(assignment, "subject_id", ""))
        assigned_by_subject[subject_id] = assigned_by_subject.get(subject_id, 0) + int(getattr(assignment, "hours_per_week", 0) or 0)

    if not is_teaching_group_section(selected_section):
        for subject_id in assigned_by_subject:
            assigned_by_subject[subject_id] = effective_section_hours(
                selected_section.id,
                [row for row in section_assignments if row.subject_id == subject_id],
                sections_by_id=sections_by_id,
                section_name_by_id=section_name_by_id,
            )

    def eligible_teacher_ids(subject_id: str, assignment_type: str) -> list[str]:
        return [
            teacher.id
            for teacher in manager.data.teachers
            if get_eligible_teachers(subject_id, getattr(teacher, "specialty", "") or "", assignment_type, grade=grade_key)
        ]

    rows = []
    for subject_id in valid_subject_ids:
        target_hours = target_hours_for_subject(subject_id)
        assigned_hours = int(assigned_by_subject.get(subject_id, 0))
        if target_hours > 0 and assigned_hours >= target_hours:
            status = "Πλήρης"
        elif assigned_hours > 0:
            status = "Μερική"
        else:
            status = "Χωρίς κάλυψη"
        blocking_groups = (
            []
            if is_teaching_group_section(selected_section)
            else find_related_teaching_groups(selected_section.id, subject_id, sections)
        )
        rows.append(
            {
                "subject_id": subject_id,
                "subject_name": subject_names.get(subject_id, subject_id),
                "target_hours": target_hours,
                "assigned_hours": assigned_hours,
                "remaining_hours": target_hours - assigned_hours,
                "status": status,
                "eligible_teacher_ids": eligible_teacher_ids(subject_id, "ANY"),
                "eligible_teacher_ids_by_type": {
                    "A": eligible_teacher_ids(subject_id, "A"),
                    "B": eligible_teacher_ids(subject_id, "B"),
                    "C": eligible_teacher_ids(subject_id, "C"),
                    "ANY": eligible_teacher_ids(subject_id, "ANY"),
                },
                "blocking_group_ids": [group.id for group in blocking_groups],
                "blocking_group_names": [group.name for group in blocking_groups],
            }
        )

    total_target_hours = 0
    language_targets: list[int] = []
    for subject_id in valid_subject_ids:
        hours = target_hours_for_subject(subject_id)
        if is_two_lang_subject(subject_id):
            language_targets.append(hours)
        else:
            total_target_hours += hours
    if language_targets:
        total_target_hours += max(language_targets)
    if school_type == "gel":
        total_target_hours = target_total(manager.data, selected_section)

    load_range = {}
    if school_type == "gel":
        from src.services.gel_validation import pupil_hour_range
        low, high = pupil_hour_range(manager.data, selected_section)
        load_range = {"min_pupil_hours": low, "max_pupil_hours": high}
        assigned_hours_total = high if high > total_target_hours else low
    elif is_teaching_group_section(selected_section):
        assigned_hours_total = sum(int(getattr(assignment, "hours_per_week", 0) or 0) for assignment in section_assignments)
    else:
        assigned_hours_total = effective_section_hours(
            selected_section.id,
            manager.data.assignments,
            sections_by_id=sections_by_id,
            section_name_by_id=section_name_by_id,
        )

    return _result_payload(
        status="ok",
        state_manager=manager,
        extra={
            "section_id": selected_section.id,
            "section_name": selected_section.name,
            "grade": grade_key,
            "rows": rows,
            "summary": {
                "section_id": selected_section.id,
                "section_name": selected_section.name,
                "grade": grade_key,
                "total_target_hours": total_target_hours,
                "assigned_hours": assigned_hours_total,
                **load_range,
                "remaining_hours": total_target_hours - assigned_hours_total,
            },
        },
    )


def subject_curriculum_payload(payload: str | dict[str, Any] = "", *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload) if payload else {}
        if parsed and not isinstance(parsed, dict):
            raise ValueError("subject curriculum payload must be a JSON object")
        grade = str((parsed or {}).get("grade") or "A").strip() or "A"
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο subject curriculum payload: {exc}"])

    school_type_obj = manager.data.school_type or "gymnasium"
    school_type = getattr(school_type_obj, "value", school_type_obj)
    default_hours = get_default_hours(str(school_type), grade)
    saved_subject_names = _subject_name_by_id(manager.data)
    default_subjects = get_default_subjects(str(school_type))
    default_subject_names = {subject.id: subject.name for subject in default_subjects}
    gel_extra = {}
    if school_type == "gel":
        from src.gel_curriculum import GEL_SUBJECT_NAMES, GEL_TRACKS, gel_grade_key, gel_subject_hours
        from src.services.gel_groups import LABELS
        default_subject_names.update(GEL_SUBJECT_NAMES)
        def gel_rows(hours):
            return [dict(subject_id=sid, subject_name=saved_subject_names.get(sid, GEL_SUBJECT_NAMES[sid]),
                         hours=h, is_saved=sid in saved_subject_names,
                         is_second_language=sid in ("FR_GEL", "DE_GEL")) for sid,h in hours.items()]
        gel_extra = dict(gel_subject_rows=gel_rows(gel_subject_hours(grade)),
                         gel_tracks=[dict(track=t, name=LABELS[t], rows=gel_rows(v))
                                     for t,v in GEL_TRACKS.get(gel_grade_key(grade), {}).items()])
    rows = []
    for subject_id, hours in default_hours.items():
        rows.append(
            {
                "subject_id": subject_id,
                "subject_name": saved_subject_names.get(subject_id, default_subject_names.get(subject_id, subject_id)),
                "hours": int(hours or 0),
                "is_second_language": subject_id in (TWO_LANG_SUBJECT_ID, "2LANG_GEL") or is_two_lang_subject(subject_id),
                "is_saved": subject_id in saved_subject_names,
            }
        )
    second_language_hours = int(default_hours.get("2LANG_GEL" if school_type == "gel" else TWO_LANG_SUBJECT_ID, 0) or 0)
    second_language_rows = [
        {
            "subject_id": subject_id,
            "subject_name": saved_subject_names.get(subject_id, default_subject_names.get(subject_id, subject_id)),
            "hours": second_language_hours,
            "is_second_language": True,
            "is_saved": subject_id in saved_subject_names,
        }
        for subject_id in (("FR_GEL", "DE_GEL") if school_type == "gel" else (FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID))
        if second_language_hours > 0
    ]
    return _result_payload(
        status="ok",
        state_manager=manager,
        extra={
            "school_type": str(school_type),
            "grade": grade,
            "total_hours": sum(int(value or 0) for value in default_hours.values()),
            "second_language_hours": second_language_hours,
            "rows": rows,
            "second_language_rows": second_language_rows,
            **gel_extra,
        },
    )


def _constraint_scope_value(constraint: Any) -> str:
    scope = getattr(constraint, "scope", "")
    return scope.value if hasattr(scope, "value") else str(scope or "")


def _constraint_type_value(constraint: Any) -> Optional[ConstraintType]:
    raw_type = getattr(constraint, "constraint_type", None)
    if isinstance(raw_type, ConstraintType):
        return raw_type
    try:
        return ConstraintType(str(raw_type))
    except Exception:
        return None


def _constraint_target_id(constraint: Any, scope: str) -> str:
    return str(getattr(constraint, AVAILABILITY_TARGET_FIELD_BY_SCOPE.get(scope, ""), "") or "").strip()


def _is_availability_constraint_for_target(constraint: Any, scope: str, target_id: str) -> bool:
    if _constraint_scope_value(constraint) != scope:
        return False
    if _constraint_target_id(constraint, scope) != str(target_id):
        return False
    return _constraint_type_value(constraint) in AVAILABILITY_TYPES_BY_SCOPE.get(scope, set())


def set_availability_grid_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("availability grid payload must be a JSON object")
        scope = str(parsed.get("scope") or "").strip().lower()
        target_id = str(parsed.get("target_id") or "").strip()
        grid = parsed.get("grid") or {}
        clear = bool(parsed.get("clear", False))
        # Προαιρετικά: βάρος (1-100) και αυστηρότητα για τους περιορισμούς
        # «Απαγορεύεται». Αν δεν δοθούν, διατηρείται η προεπιλογή (hard/100).
        blocked_is_hard = bool(parsed.get("is_hard", True))
        raw_blocked_weight = parsed.get("weight")
        try:
            blocked_weight = max(1, min(100, int(raw_blocked_weight))) if raw_blocked_weight is not None else 100
        except (TypeError, ValueError):
            blocked_weight = 100
        if scope not in AVAILABILITY_TYPE_BY_SCOPE:
            raise ValueError("scope must be teacher, subject, section, or room")
        if not target_id:
            raise ValueError("target_id is required")
        if not isinstance(grid, dict):
            raise ValueError("grid must be an object keyed by day and period")
        for row in grid.values():
            if not isinstance(row, dict):
                raise ValueError("Κάθε ημέρα πρέπει να περιέχει τις ώρες της.")
            statuses = {"allowed", "blocked", "conditional", "external", "travel"} if scope == "teacher" else {"allowed", "blocked", "conditional"}
            if any(str(value or "allowed").strip().lower() not in statuses for value in row.values()):
                raise ValueError("Άγνωστη επιλογή διαθεσιμότητας. Άλλο σχολείο και μετακίνηση επιτρέπονται μόνο για εκπαιδευτικούς.")
        if "required_room_id" in parsed and scope != "subject":
            raise ValueError("Η υποχρεωτική αίθουσα αφορά μόνο μάθημα.")
        if "external_changes" in parsed and scope != "teacher":
            raise ValueError("Οι αλλαγές άλλου σχολείου και μετακίνησης αφορούν μόνο εκπαιδευτικούς.")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο availability grid payload: {exc}"])

    data = manager.data.model_copy(deep=True)
    day_values = [day.value if hasattr(day, "value") else str(day) for day in data.schedule_frame.days]
    period_values = list(range(1, int(data.schedule_frame.periods_per_day or 0) + 1))
    preserved_constraints = [
        constraint
        for constraint in list(data.constraints or [])
        if not _is_availability_constraint_for_target(constraint, scope, target_id)
    ]

    new_constraints = []
    if not clear:
        constraint_class = AVAILABILITY_CLASS_BY_SCOPE[scope]
        constraint_type = AVAILABILITY_TYPE_BY_SCOPE[scope]
        target_field = AVAILABILITY_TARGET_FIELD_BY_SCOPE[scope]
        for day_value in day_values:
            raw_day_grid = grid.get(day_value) or {}
            if not isinstance(raw_day_grid, dict):
                continue
            for status, is_hard, weight in (
                (AVAILABILITY_BLOCKED, blocked_is_hard, blocked_weight),
                (AVAILABILITY_CONDITIONAL, False, blocked_weight),
            ):
                periods = [
                    period
                    for period in period_values
                    if str(raw_day_grid.get(str(period), raw_day_grid.get(period, AVAILABILITY_ALLOWED)) or AVAILABILITY_ALLOWED)
                    .strip()
                    .lower()
                    == status
                ]
                if periods:
                    new_constraints.append(
                        constraint_class(
                            id=f"CTR_GRID_{uuid.uuid4().hex[:10].upper()}",
                            **{target_field: target_id},
                            constraint_type=constraint_type,
                            day=Day(day_value),
                            periods=periods,
                            is_hard=is_hard,
                            weight=weight,
                        )
                    )

    data.constraints = preserved_constraints + ([] if scope == "room" else new_constraints)
    if scope == "room":
        room = next((item for item in data.rooms if str(item.id) == target_id), None)
        if room is not None:
            blocked_slots = []
            if not clear:
                for day_value in day_values:
                    raw_day_grid = grid.get(day_value) or {}
                    if not isinstance(raw_day_grid, dict):
                        continue
                    for period in period_values:
                        status = (
                            str(raw_day_grid.get(str(period), raw_day_grid.get(period, AVAILABILITY_ALLOWED)) or AVAILABILITY_ALLOWED)
                            .strip()
                            .lower()
                        )
                        if status == AVAILABILITY_BLOCKED:
                            blocked_slots.append(TimeSlot(day=Day(day_value), period=period))
            room.unavailable_slots = blocked_slots
            room.availability_enabled = bool(parsed.get("is_enabled", True))

    from src.services.external_grid_edits import apply_external_grid_edits, validate_projected_grid
    from src.services.external_school_calendar import external_configuration_warnings
    from src.services.school_data_store import SchoolDataError
    try:
        if scope == "teacher":
            if "external_changes" in parsed:
                apply_external_grid_edits(data,target_id,parsed["external_changes"],grid)
            else:
                validate_projected_grid(data,target_id,grid)
        if "required_room_id" in parsed:
            subject = next((item for item in data.subjects if str(item.id) == target_id), None)
            if subject is None:
                raise ValueError("Επίλεξε υπαρκτό μάθημα.")
            room_id = str(parsed.get("required_room_id") or "").strip() or None
            if room_id is not None and room_id not in {str(room.id) for room in data.rooms}:
                raise ValueError("Η επιλεγμένη αίθουσα δεν υπάρχει. Φόρτωσε ξανά το πλέγμα.")
            subject.required_room_id = room_id
        manager.save_data(data)
    except (ValueError,TypeError,SchoolDataError) as exc:
        return _result_payload(status="error",state_manager=manager,errors=[str(exc)])
    action = "Καθαρίστηκε" if clear else "Αποθηκεύτηκε"
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        warnings=external_configuration_warnings(data),
        applied=[f"{action} το πλέγμα διαθεσιμότητας για {scope}:{target_id}."],
        extra={
            "scope": scope,
            "target_id": target_id,
            "created_constraints": len(new_constraints),
        },
    )


def _export_rooms(data: SchoolScheduleInput) -> bytes:
    from io import BytesIO

    rows = []
    for room in data.rooms:
        room_type = getattr(getattr(room, "room_type", None), "value", getattr(room, "room_type", ""))
        usage_mode = getattr(getattr(room, "usage_mode", None), "value", getattr(room, "usage_mode", ""))
        rows.append(
            {
                "ID": room.id,
                "Όνομα": room.name,
                "Τύπος": room_type,
                "Χρήση": usage_mode,
                "Χωρητικότητα": getattr(room, "capacity", "") or "",
                "Εργαστήριο": bool(getattr(room, "is_lab", False)),
            }
        )
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(writer, sheet_name="Αίθουσες", index=False)
    return buffer.getvalue()


def _export_selected_emergency(data, parsed):
    from src.services.emergency_excel import export_emergency_plan
    raw = parsed.get("emergency_plan")
    if raw:
        plan = EmergencyPlan.model_validate(raw)
    else:
        plan_id = parsed.get("emergency_plan_id")
        matches = [p for p in data.emergency_plans if p.id == plan_id] if plan_id else data.emergency_plans
        if len(matches) != 1:
            raise ValueError("Επίλεξε ένα έκτακτο πρόγραμμα για ημερήσια εξαγωγή.")
        plan = matches[0]
    return export_emergency_plan(data, plan)


def export_excel_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("export payload must be a JSON object")
        kind = str(parsed.get("kind") or "").strip().lower().replace("-", "_")
        output_path = Path(str(parsed.get("output_path") or "").strip()).expanduser()
        if not kind or not output_path:
            raise ValueError("kind and output_path are required")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο export payload: {exc}"])

    schedule = manager.data.base_schedule
    exporters = {
        "teachers": lambda: export_teachers(manager.data),
        "subjects": lambda: export_subjects(manager.data),
        "sections": lambda: export_sections(manager.data),
        "rooms": lambda: _export_rooms(manager.data),
        "assignments": lambda: export_assignments(manager.data),
        "curriculum": lambda: export_assignments(manager.data),
        "constraints": lambda: export_constraints(manager.data),
        "schedule_full": lambda: export_schedule_full(manager.data, schedule),
        "schedule_by_section": lambda: export_schedule_by_section(manager.data, schedule),
        "schedule_by_teacher": lambda: export_schedule_by_teacher(manager.data, schedule),
        "schedule_by_day": lambda: export_schedule_by_day(manager.data, schedule),
        "schedule": lambda: export_schedule_editable(manager.data, schedule),
        "emergency": lambda: _export_selected_emergency(manager.data, parsed),
        "duties": lambda: export_duties(manager.data),
    }
    exporter = exporters.get(kind)
    if exporter is None:
        return _result_payload(status="error", state_manager=manager, errors=[f"Άγνωστο Excel export kind: {kind}"])

    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(exporter())
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία Excel export: {exc}"])

    return _result_payload(
        status="ok",
        state_manager=manager,
        applied=[f"Δημιουργήθηκε Excel αρχείο: {output_path}"],
        extra={"output_path": str(output_path)},
    )


def _room_slot_tokens(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [token.strip() for token in value.split(",") if token.strip()]
    if isinstance(value, list):
        tokens = []
        for item in value:
            if isinstance(item, dict):
                day = item.get("day") or (item.get("slot") or {}).get("day")
                period = item.get("period") or (item.get("slot") or {}).get("period")
                if day and period:
                    tokens.append(f"{day}:{period}")
            else:
                text = str(item or "").strip()
                if text:
                    tokens.append(text)
        return tokens
    return [str(value).strip()] if str(value).strip() else []


def _rows_payload(
    payload: str | dict[str, Any],
    key: str,
    label: str,
) -> tuple[list[dict[str, Any]] | None, str | None]:
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError(f"{label} payload must be a JSON object")
        raw_rows = parsed.get(key) or parsed.get("rows") or []
        if not isinstance(raw_rows, list):
            raise ValueError(f"{key} must be a list")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return None, str(exc)

    rows = [dict(row) for row in raw_rows if isinstance(row, dict)]
    return rows, None


def bulk_save_teachers_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    raw_rows, error = _rows_payload(payload, "teachers", "teachers")
    if error is not None or raw_rows is None:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο teachers payload: {error}"])

    prepared_rows = prepare_teacher_rows(raw_rows)
    valid_rows = [
        row
        for row in prepared_rows
        if any(str(row.get(field, "")).strip() for field in ("id", "name", "specialty"))
    ]
    if any(not str(row.get("name", "")).strip() for row in valid_rows):
        return _result_payload(status="error", state_manager=manager, errors=["Κάθε εκπαιδευτικός πρέπει να έχει ονοματεπώνυμο."])

    try:
        manager.update_teachers_from_dicts(valid_rows)
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία αποθήκευσης εκπαιδευτικών: {exc}"])

    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=[f"Αποθηκεύτηκαν {len(valid_rows)} εκπαιδευτικοί."],
    )


def bulk_save_subjects_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    raw_rows, error = _rows_payload(payload, "subjects", "subjects")
    if error is not None or raw_rows is None:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο subjects payload: {error}"])

    prepared_rows = prepare_subject_rows(raw_rows, school_type=manager.data.school_type)
    valid_rows = [
        row
        for row in prepared_rows
        if any(str(row.get(field, "")).strip() for field in ("id", "name"))
    ]
    if any(not str(row.get("name", "")).strip() for row in valid_rows):
        return _result_payload(status="error", state_manager=manager, errors=["Κάθε μάθημα πρέπει να έχει τίτλο."])

    try:
        manager.update_subjects_from_dicts(valid_rows)
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία αποθήκευσης μαθημάτων: {exc}"])

    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=[f"Αποθηκεύτηκαν {len(valid_rows)} μαθήματα."],
    )


def _section_row_has_content(raw_row: dict[str, Any]) -> bool:
    return bool(
        str(raw_row.get("id", "") or "").strip()
        or str(raw_row.get("name", "") or "").strip()
        or str(raw_row.get("grade", "") or "").strip()
        or str(raw_row.get("count", "") or "").strip()
        or _csv_tokens(raw_row.get("member_section_ids", []))
        or _member_student_counts(raw_row.get("member_student_counts", {}))
        or str(raw_row.get("parallel_group_id", "") or "").strip()
        or _csv_tokens(raw_row.get("group_subject_ids", []))
        or bool(raw_row.get("is_teaching_group", False))
    )


def bulk_save_sections_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("sections payload must be a JSON object")
        raw_general_rows = parsed.get("sections") or parsed.get("rows") or []
        has_teaching_groups = "teaching_groups" in parsed
        raw_group_rows = parsed.get("teaching_groups") or []
        if not isinstance(raw_general_rows, list):
            raise ValueError("sections must be a list")
        if not isinstance(raw_group_rows, list):
            raise ValueError("teaching_groups must be a list")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο sections payload: {exc}"])

    general_input_rows = []
    for row in raw_general_rows:
        if not isinstance(row, dict) or not _section_row_has_content(row):
            continue
        row_copy = dict(row)
        row_copy["is_teaching_group"] = False
        row_copy["member_section_ids"] = []
        row_copy["member_student_counts"] = {}
        row_copy["parallel_group_id"] = ""
        row_copy["group_subject_ids"] = []
        row_copy["rotation"] = None
        general_input_rows.append(row_copy)

    group_input_rows = []
    for row in raw_group_rows:
        if not isinstance(row, dict) or not _section_row_has_content(row):
            continue
        row_copy = dict(row)
        row_copy["is_teaching_group"] = True
        row_copy["member_section_ids"] = _csv_tokens(row_copy.get("member_section_ids", []))
        row_copy["member_student_counts"] = _member_student_counts(row_copy.get("member_student_counts", {}))
        row_copy["group_subject_ids"] = _csv_tokens(row_copy.get("group_subject_ids", []))
        group_input_rows.append(row_copy)

    general_rows = prepare_section_rows(general_input_rows)
    group_rows = prepare_section_rows(group_input_rows)

    if any(not str(row.get("name", "")).strip() for row in general_rows + group_rows):
        return _result_payload(status="error", state_manager=manager, errors=["Όλα τα τμήματα και groups πρέπει να έχουν όνομα."])
    if any(not str(row.get("grade", "")).strip() for row in general_rows + group_rows):
        return _result_payload(status="error", state_manager=manager, errors=["Όλα τα τμήματα και groups πρέπει να έχουν τάξη."])
    incomplete_groups = [
        row.get("name") or row.get("id") or f"γραμμή {index}"
        for index, row in enumerate(group_rows, start=1)
        if not row.get("member_section_ids")
    ]
    if incomplete_groups:
        return _result_payload(
            status="error",
            state_manager=manager,
            errors=["Τα teaching groups χρειάζονται member_section_ids: " + ", ".join(map(str, incomplete_groups[:5]))],
        )

    saved_rows = prepare_section_rows(manager.get_sections_df())
    _, saved_group_rows = partition_section_rows(saved_rows)
    final_group_rows = group_rows if has_teaching_groups else saved_group_rows
    merged_rows = merge_section_rows(general_rows, final_group_rows)
    try:
        manager.update_sections_from_dicts(merged_rows)
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία αποθήκευσης τμημάτων/groups: {exc}"])

    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=[f"Αποθηκεύτηκαν {len(general_rows)} βασικά τμήματα και {len(final_group_rows)} teaching groups."],
    )


def _assignment_row_has_content(raw_row: dict[str, Any]) -> bool:
    return any(
        str(raw_row.get(field) or "").strip()
        for field in (
            "id",
            "teacher_id",
            "subject_id",
            "section_id",
            "hours_per_week",
            "assignment_type",
            "co_teacher_id",
            "room_id",
        )
    )


def _assignment_from_row(raw_row: dict[str, Any], index: int, data: SchoolScheduleInput) -> Assignment:
    teacher_id = str(raw_row.get("teacher_id") or "").strip()
    subject_id = str(raw_row.get("subject_id") or "").strip()
    section_id = str(raw_row.get("section_id") or "").strip()
    if not teacher_id or not subject_id or not section_id:
        raise ValueError(f"Γραμμή {index}: απαιτούνται teacher_id, subject_id και section_id.")

    teacher_ids = {str(teacher.id) for teacher in data.teachers}
    subject_ids = {str(subject.id) for subject in data.subjects}
    section_ids = {str(section.id) for section in data.sections}
    room_ids = {str(room.id) for room in data.rooms}
    if teacher_id not in teacher_ids:
        raise ValueError(f"Γραμμή {index}: άγνωστος εκπαιδευτικός '{teacher_id}'.")
    if subject_id not in subject_ids:
        raise ValueError(f"Γραμμή {index}: άγνωστο μάθημα '{subject_id}'.")
    if section_id not in section_ids:
        raise ValueError(f"Γραμμή {index}: άγνωστο τμήμα '{section_id}'.")

    hours = _excel_int(raw_row.get("hours_per_week", raw_row.get("hours")), 0)
    if hours <= 0:
        raise ValueError(f"Γραμμή {index}: οι ώρες πρέπει να είναι θετικός ακέραιος.")

    is_co_teaching = _excel_bool(raw_row.get("is_co_teaching", False), False)
    co_teacher_id = str(raw_row.get("co_teacher_id") or "").strip()
    if is_co_teaching:
        if not co_teacher_id:
            raise ValueError(f"Γραμμή {index}: λείπει co_teacher_id για συνδιδασκαλία.")
        if co_teacher_id not in teacher_ids:
            raise ValueError(f"Γραμμή {index}: άγνωστος συνδιδάσκων '{co_teacher_id}'.")
        if co_teacher_id == teacher_id:
            raise ValueError(f"Γραμμή {index}: ο συνδιδάσκων πρέπει να είναι διαφορετικός από τον βασικό εκπαιδευτικό.")
    else:
        co_teacher_id = ""

    room_id = str(raw_row.get("room_id") or "").strip()
    if room_id and room_id not in room_ids:
        raise ValueError(f"Γραμμή {index}: άγνωστη αίθουσα '{room_id}'.")

    assignment_id = str(raw_row.get("id") or "").strip() or f"ASN_{uuid.uuid4().hex[:10].upper()}"
    return Assignment(
        id=assignment_id,
        teacher_id=teacher_id,
        subject_id=subject_id,
        section_id=section_id,
        hours_per_week=hours,
        assignment_type=str(raw_row.get("assignment_type") or "A/B").strip() or "A/B",
        is_co_teaching=is_co_teaching,
        co_teacher_id=co_teacher_id or None,
        room_id=room_id or None,
    )


def bulk_save_assignments_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    raw_rows, error = _rows_payload(payload, "assignments", "assignments")
    if error is not None or raw_rows is None:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο assignments payload: {error}"])

    data = manager.data.model_copy(deep=True)
    assignments: list[Assignment] = []
    errors: list[str] = []
    seen_ids: set[str] = set()
    for index, raw_row in enumerate(raw_rows, start=1):
        if not _assignment_row_has_content(raw_row):
            continue
        try:
            assignment = _assignment_from_row(raw_row, index, data)
            if assignment.id in seen_ids:
                raise ValueError(f"Γραμμή {index}: διπλό assignment id '{assignment.id}'.")
            seen_ids.add(assignment.id)
            assignments.append(assignment)
        except Exception as exc:
            errors.append(str(exc))

    if errors:
        return _result_payload(status="error", state_manager=manager, errors=errors)

    data.assignments = assignments
    data.sync_core_from_legacy()
    if data.school_type == "gel":
        from src.services.gel_validation import assignment_errors
        errors = assignment_errors(data)
        if errors:
            return _result_payload(status="error", state_manager=manager, errors=errors)
    manager.save_data(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        applied=[f"Αποθηκεύτηκαν {len(assignments)} αναθέσεις."],
    )


def bulk_save_rooms_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("rooms payload must be a JSON object")
        raw_rows = parsed.get("rooms") or parsed.get("rows") or []
        if not isinstance(raw_rows, list):
            raise ValueError("rooms must be a list")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο rooms payload: {exc}"])

    data = manager.data.model_copy(deep=True)
    result = ActionExecutionResult()
    rooms: list[Room] = []
    used_ids: set[str] = set()
    try:
        for index, raw_row in enumerate(raw_rows):
            if not isinstance(raw_row, dict):
                continue
            name = str(raw_row.get("name") or "").strip()
            section_id = str(raw_row.get("assigned_section_id") or raw_row.get("section_id") or "").strip()
            subject_ids = [
                str(item or "").strip()
                for item in list(raw_row.get("supported_subject_ids") or raw_row.get("subject_ids") or [])
                if str(item or "").strip() and str(item or "").strip() != "__ALL_SUBJECTS__"
            ]
            unavailable_tokens = _room_slot_tokens(raw_row.get("unavailable_slots"))
            has_content = any([name, section_id, subject_ids, unavailable_tokens])
            if not has_content:
                continue
            if not name:
                raise ValueError(f"Γραμμή {index + 1}: κάθε αίθουσα πρέπει να έχει όνομα ή αριθμό.")

            room_type = _parse_room_type(raw_row.get("room_type"))
            is_lab = bool(raw_row.get("is_lab", False)) or room_type.value == "lab"
            usage_mode = _parse_room_usage_mode(
                raw_row.get("usage_mode"),
                has_section=bool(section_id),
                has_subjects=bool(subject_ids),
            )
            if usage_mode.value == "mixed" and not subject_ids:
                usage_mode = _parse_room_usage_mode("section_home", has_section=bool(section_id), has_subjects=False)
            elif usage_mode.value == "subject_specific" and not subject_ids:
                usage_mode = _parse_room_usage_mode("general", has_section=False, has_subjects=False)

            if usage_mode.value == "general":
                section_id = ""
                subject_ids = []
            elif usage_mode.value == "section_home":
                subject_ids = []
            elif usage_mode.value == "subject_specific":
                section_id = ""

            row_id = str(raw_row.get("id") or "").strip()
            room_id = row_id or _generate_room_id(
                data,
                name=name,
                room_type=room_type,
                is_lab=is_lab,
                assigned_section_id=section_id or None,
                supported_subject_ids=subject_ids,
            )
            if room_id in used_ids:
                suffix = 2
                base = room_id
                while f"{base}_{suffix}" in used_ids:
                    suffix += 1
                room_id = f"{base}_{suffix}"
            used_ids.add(room_id)
            slots = _parse_room_slots(unavailable_tokens, result)
            if result.errors:
                break

            rooms.append(
                Room(
                    id=room_id,
                    name=name,
                    room_type=room_type,
                    usage_mode=usage_mode,
                    assigned_section_id=section_id or None,
                    supported_subject_ids=subject_ids,
                    capacity=_excel_int(raw_row.get("capacity"), 0) if raw_row.get("capacity") not in (None, "") else None,
                    is_lab=is_lab,
                    unavailable_slots=slots,
                )
            )
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία αποθήκευσης αιθουσών: {exc}"])

    if result.errors:
        return _result_payload(status="error", state_manager=manager, errors=result.errors)

    data.rooms = rooms
    manager.save_data(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        applied=[f"Αποθηκεύτηκαν {len(rooms)} αίθουσες."],
    )


def _constraint_period_tokens(value: Any) -> list[int]:
    if value in (None, ""):
        return []
    if isinstance(value, list):
        tokens = value
    else:
        tokens = str(value).replace(";", ",").split(",")
    periods: list[int] = []
    for token in tokens:
        period = _excel_int(token, 0)
        if period > 0:
            periods.append(period)
    return periods


def _constraint_day(value: Any) -> Day | None:
    text = str(value or "").strip()
    if not text:
        return None
    return Day(text)


def _constraint_from_row(raw_row: dict[str, Any], index: int):
    scope = str(raw_row.get("scope") or "teacher").strip().lower()
    constraint_type = ConstraintType(str(raw_row.get("constraint_type") or "").strip())
    day = _constraint_day(raw_row.get("day"))
    period_value = raw_row.get("period")
    period = _excel_int(period_value, 0) if period_value not in (None, "") else None
    periods = _constraint_period_tokens(raw_row.get("periods"))
    is_hard = _excel_bool(raw_row.get("is_hard", True), True)
    weight = _excel_int(raw_row.get("weight"), 10) or 10
    row_id = str(raw_row.get("id") or "").strip() or f"CTR_NATIVE_{index}_{uuid.uuid4().hex[:8].upper()}"
    common = {
        "id": row_id,
        "constraint_type": constraint_type,
        "day": day,
        "period": period,
        "periods": periods or None,
        "is_hard": is_hard,
        "weight": weight,
    }
    if scope == "teacher":
        teacher_id = str(raw_row.get("teacher_id") or "").strip()
        if not teacher_id:
            raise ValueError(f"Γραμμή {index}: λείπει teacher_id.")
        teacher_payload: dict[str, Any] = {"teacher_id": teacher_id}
        subject_id = str(raw_row.get("subject_id") or "").strip()
        section_id = str(raw_row.get("section_id") or "").strip()
        if subject_id:
            teacher_payload["subject_id"] = subject_id
        if section_id:
            teacher_payload["section_id"] = section_id
        max_period = _excel_int(raw_row.get("max_period"), 0)
        desired_gaps = _excel_int(raw_row.get("desired_gaps"), -1)
        if max_period > 0:
            teacher_payload["max_period"] = max_period
        if desired_gaps >= 0:
            teacher_payload["desired_gaps"] = desired_gaps
        max_weekly_gaps = _excel_int(raw_row.get("max_weekly_gaps"), -1)
        if max_weekly_gaps >= 0:
            teacher_payload["max_weekly_gaps"] = max_weekly_gaps
        max_hours = _excel_int(raw_row.get("max_hours"), 0)
        min_hours = _excel_int(raw_row.get("min_hours"), 0)
        min_days_apart = _excel_int(raw_row.get("min_days_apart"), 0)
        if max_hours > 0:
            teacher_payload["max_hours"] = max_hours
        if min_hours > 0:
            teacher_payload["min_hours"] = min_hours
        if min_days_apart > 0:
            teacher_payload["min_days_apart"] = min_days_apart
        return TeacherConstraint(**teacher_payload, **common)
    if scope == "subject":
        subject_id = str(raw_row.get("subject_id") or "").strip()
        if not subject_id:
            raise ValueError(f"Γραμμή {index}: λείπει subject_id.")
        subject_payload: dict[str, Any] = {"subject_id": subject_id}
        min_days_apart = _excel_int(raw_row.get("min_days_apart"), 0)
        if min_days_apart > 0:
            subject_payload["min_days_apart"] = min_days_apart
        return SubjectConstraint(**subject_payload, **common)
    if scope == "section":
        section_id = str(raw_row.get("section_id") or "").strip()
        if not section_id:
            raise ValueError(f"Γραμμή {index}: λείπει section_id.")
        if constraint_type == ConstraintType.SECTION_SUBJECT_SEQUENCE:
            sequence = raw_row.get("sequence_requirement_ids", [])
            if isinstance(sequence, str):
                try:
                    sequence = json.loads(sequence)
                except (ValueError, TypeError):
                    raise ValueError(f"Γραμμή {index}: η σειρά μαθημάτων χρειάζεται λίστα αναθέσεων.")
            if not isinstance(sequence, list):
                raise ValueError(f"Γραμμή {index}: η σειρά μαθημάτων χρειάζεται λίστα αναθέσεων.")
            common["sequence_requirement_ids"] = sequence
            common["is_enabled"] = _excel_bool(raw_row.get("is_enabled", True), True)
        return SectionConstraint(section_id=section_id, **common)
    if scope == "room":
        room_id = str(raw_row.get("room_id") or "").strip()
        if not room_id:
            raise ValueError(f"Γραμμή {index}: λείπει room_id.")
        return RoomConstraint(room_id=room_id, **common)
    if scope == "global":
        return GlobalConstraint(**common)
    raise ValueError(f"Γραμμή {index}: άγνωστο scope '{scope}'.")


def bulk_save_constraints_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("constraints payload must be a JSON object")
        raw_rows = parsed.get("constraints") or parsed.get("rows") or []
        if not isinstance(raw_rows, list):
            raise ValueError("constraints must be a list")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο constraints payload: {exc}"])

    data = manager.data.model_copy(deep=True)
    constraints = []
    errors = []
    for index, raw_row in enumerate(raw_rows, start=1):
        if not isinstance(raw_row, dict):
            continue
        if not str(raw_row.get("constraint_type") or "").strip():
            continue
        try:
            constraints.append(_constraint_from_row(raw_row, index))
        except Exception as exc:
            errors.append(str(exc))

    if errors:
        return _result_payload(status="error", state_manager=manager, errors=errors)

    data.constraints = constraints
    manager.save_data(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        applied=[f"Αποθηκεύτηκαν {len(constraints)} περιορισμοί."],
    )


def bulk_save_duty_posts_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("duty posts payload must be a JSON object")
        raw_rows = parsed.get("duty_posts") or parsed.get("rows") or []
        if not isinstance(raw_rows, list):
            raise ValueError("duty_posts must be a list")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο payload πόστων: {exc}"])

    posts: list[DutyPost] = []
    errors: list[str] = []
    for index, raw_row in enumerate(raw_rows, start=1):
        if not isinstance(raw_row, dict):
            continue
        if not str(raw_row.get("name") or "").strip() and not str(raw_row.get("id") or "").strip():
            continue
        try:
            posts.append(DutyPost.model_validate(raw_row))
        except (ValidationError, TypeError, ValueError) as exc:
            errors.append(f"Πόστο #{index}: {exc}")
    if errors:
        return _result_payload(status="error", state_manager=manager, errors=errors)

    data = manager.data.model_copy(deep=True)
    data.duty_posts = posts
    # Καθάρισε αναθέσεις που δείχνουν σε πόστα που δεν υπάρχουν πια.
    valid_ids = {post.id for post in posts}
    data.duty_assignments = [a for a in data.duty_assignments if a.post_id in valid_ids]
    manager.save_data(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        applied=[f"Αποθηκεύτηκαν {len(posts)} πόστα εφημερίας."],
    )


def generate_duties_payload(payload: str | dict[str, Any] = "", *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    data = manager.data.model_copy(deep=True)
    if not data.duty_posts:
        return _result_payload(
            status="needs_attention",
            state_manager=manager,
            extra={"handled": True, "message": "Δεν έχουν οριστεί πόστα εφημερίας. Πρόσθεσε πρώτα τουλάχιστον ένα πόστο."},
        )

    assignments, warnings = generate_duty_assignments(data)
    data.duty_assignments = assignments
    manager.save_data(data)
    filled = sum(1 for a in assignments if a.teacher_id)
    summary = duty_summary(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        applied=[
            f"Δημιουργήθηκαν εφημερίες ({filled}/{len(assignments)} θέσεις καλύφθηκαν).",
            f"Απαιτούμενες εφημερίες ανά καθηγητή/εβδομάδα: ~{summary['weekly_target_per_teacher']} (διαθέσιμοι: {summary['eligible_teacher_count']}).",
        ],
        warnings=warnings,
        extra={"duty_summary": summary},
    )


def set_duty_assignment_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("duty assignment payload must be a JSON object")
        post_id = str(parsed.get("post_id") or "").strip()
        day_value = str(parsed.get("day") or "").strip()
        segment = str(parsed.get("segment") or "full").strip() or "full"
        slot_index = int(parsed.get("slot_index") or 0)
        teacher_id = str(parsed.get("teacher_id") or "").strip()
        if not post_id or not day_value:
            raise ValueError("post_id και day είναι υποχρεωτικά")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο payload ανάθεσης: {exc}"])

    data = manager.data.model_copy(deep=True)
    try:
        new_entry = DutyAssignment.model_validate(
            {
                "post_id": post_id,
                "day": day_value,
                "slot_index": slot_index,
                "segment": segment,
                "teacher_id": teacher_id,
            }
        )
    except (ValidationError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρη ανάθεση εφημερίας: {exc}"])

    def _matches(entry: DutyAssignment) -> bool:
        return (
            entry.post_id == new_entry.post_id
            and _day_value_str(entry.day) == _day_value_str(new_entry.day)
            and entry.slot_index == new_entry.slot_index
            and entry.segment == new_entry.segment
        )

    remaining = [entry for entry in data.duty_assignments if not _matches(entry)]
    if teacher_id:
        remaining.append(new_entry)
    data.duty_assignments = remaining
    manager.save_data(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        applied=["Ενημερώθηκε η ανάθεση εφημερίας." if teacher_id else "Καθαρίστηκε η ανάθεση εφημερίας."],
    )


def clear_duties_payload(payload: str | dict[str, Any] = "", *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    data = manager.data.model_copy(deep=True)
    data.duty_assignments = []
    manager.save_data(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        applied=["Διαγράφηκαν οι αναθέσεις εφημεριών."],
    )


def set_duty_exclusions_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("exclusions payload must be a JSON object")
        raw_ids = parsed.get("excluded_teacher_ids") or []
        if not isinstance(raw_ids, list):
            raise ValueError("excluded_teacher_ids must be a list")
        excluded = [str(value).strip() for value in raw_ids if str(value).strip()]
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο payload εξαιρέσεων: {exc}"])

    data = manager.data.model_copy(deep=True)
    data.duty_excluded_teacher_ids = excluded
    # Αφαίρεσε τυχόν υπάρχουσες αναθέσεις των εξαιρεμένων (μένουν ακάλυπτες).
    excluded_set = set(excluded)
    for assignment in data.duty_assignments:
        if assignment.teacher_id in excluded_set:
            assignment.teacher_id = ""
    manager.save_data(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        applied=[f"Ενημερώθηκαν οι εξαιρέσεις εφημεριών ({len(excluded)} καθηγητές)."],
        extra={"duty_summary": duty_summary(data)},
    )


def duty_summary_payload(payload: str | dict[str, Any] = "", *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    return _result_payload(
        status="ok",
        state_manager=manager,
        extra={"duty_summary": duty_summary(manager.data)},
    )


def set_teacher_gap_rule_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    """Independent, validated daily and weekly teacher gap preferences."""
    from src.services.teacher_gap_preferences import set_teacher_gap_preference
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("gap rule payload must be a JSON object")
        data, message = set_teacher_gap_preference(manager.data, parsed)
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[str(exc)])
    manager.save_data(data)
    return _result_payload(status="ok", state_manager=manager, input_data=data, saved=True, applied=[message])


def schedule_report_payload(payload: str | dict[str, Any] = "", *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    if state_manager is not None:
        manager = state_manager
    else:
        from src.services.schedule_report import report_input_manager
        from src.services.school_data_store import SchoolDataError
        try:
            manager = report_input_manager()
        except (OSError, ValueError, SchoolDataError):
            return dict(status="error", saved=False,
                        errors=["Δεν ήταν δυνατή η ασφαλής ανάγνωση των δεδομένων για την αναφορά."])
    try:
        parsed = _parse_json_payload(payload) if payload else {}
        if not isinstance(parsed, dict) or set(parsed) - {"schedule"}:
            raise ValueError("Μη έγκυρη επιλογή προγράμματος για την αναφορά.")
        selected = None
        if "schedule" in parsed:
            from src.services.schedule_quality import normalize_schedule_payload
            selected = normalize_schedule_payload(manager.data, parsed["schedule"])
        report = build_schedule_report(manager.data, selected)
    except (ValueError, TypeError, KeyError, AttributeError):
        return _result_payload(status="error", state_manager=manager,
                               errors=["Δεν ήταν δυνατός ο έλεγχος του επιλεγμένου προγράμματος για την αναφορά."])
    return _result_payload(
        status="ok",
        state_manager=manager,
        extra={"report": report, "schedule_entry_count": report["general"]["schedule_entry_count"]},
    )


def set_constraint_weight_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    """Εφαρμόζει αλλαγή βάρους ή μετατροπή σε soft ενός περιορισμού (ροή
    συνεχούς βελτίωσης — μείωση βάρους ώστε να βρεθεί καλύτερη λύση)."""
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("constraint weight payload must be a JSON object")
        constraint_id = str(parsed.get("constraint_id") or "").strip()
        if not constraint_id:
            raise ValueError("constraint_id is required")
        raw_weight = parsed.get("weight")
        raw_is_hard = parsed.get("is_hard")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο payload βάρους περιορισμού: {exc}"])

    data = manager.data.model_copy(deep=True)
    updated = False
    applied: list[str] = []
    for constraint in data.constraints:
        if str(getattr(constraint, "id", "") or "") != constraint_id:
            continue
        if raw_is_hard is not None:
            try:
                constraint.is_hard = bool(raw_is_hard)
                applied.append("Ο περιορισμός έγινε " + ("hard." if constraint.is_hard else "soft (χαλαρός)."))
            except Exception:
                pass
        if raw_weight is not None:
            try:
                new_weight = max(1, min(100, int(raw_weight)))
                constraint.weight = new_weight
                applied.append(f"Το βάρος ορίστηκε σε {new_weight}.")
            except (TypeError, ValueError):
                pass
        updated = True
        break

    if not updated:
        return _result_payload(status="error", state_manager=manager, errors=[f"Δεν βρέθηκε περιορισμός με id: {constraint_id}"])

    manager.save_data(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data,
        saved=True,
        applied=applied or ["Ενημερώθηκε ο περιορισμός."],
    )


def assignment_audit_payload(*, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    audit = build_assignment_audit(manager.data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        warnings=[
            str(issue.get("message") or "")
            for issue in audit.get("issues", [])
            if issue.get("severity") in {"error", "warning"}
        ],
        extra={"assignment_audit": audit},
    )


def _day_value_str(day: Any) -> str:
    return day.value if hasattr(day, "value") else str(day)


def import_excel_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("import payload must be a JSON object")
        kind = str(parsed.get("kind") or "").strip().lower().replace("-", "_")
        input_path = Path(str(parsed.get("input_path") or "").strip()).expanduser()
        if not kind or not input_path:
            raise ValueError("kind and input_path are required")
        df = _read_import_excel(input_path, kind)
    except (json.JSONDecodeError, TypeError, ValueError, FileNotFoundError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο import payload: {exc}"])
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία ανάγνωσης Excel: {exc}"])

    errors: list[str] = []
    warnings: list[str] = []
    added = 0
    try:
        if kind == "teachers":
            _require_excel_columns(df, kind)
            current_ids = {teacher.id for teacher in manager.data.teachers}
            rows = [teacher.model_dump(mode="json") for teacher in manager.data.teachers]
            for row in df.to_dict(orient="records"):
                row_id = str(_excel_value(row, "id", "") or "").strip()
                if row_id and row_id in current_ids:
                    continue
                name = str(_excel_value(row, "name", "") or "").strip()
                if not name:
                    continue
                rows.append(
                    {
                        "id": row_id,
                        "name": name,
                        "specialty": str(_excel_value(row, "specialty", "") or "").strip(),
                        "max_weekly_hours": _excel_int(_excel_value(row, "max_weekly_hours", _excel_value(row, "hours", 23)), 23),
                    }
                )
                if row_id:
                    current_ids.add(row_id)
                added += 1
            manager.update_teachers_from_dicts(rows)

        elif kind == "subjects":
            _require_excel_columns(df, kind)
            current_ids = {subject.id for subject in manager.data.subjects}
            rows = [subject.model_dump(mode="json") for subject in manager.data.subjects]
            for row in df.to_dict(orient="records"):
                row_id = str(_excel_value(row, "id", "") or "").strip()
                if row_id and row_id in current_ids:
                    continue
                name = str(_excel_value(row, "name", "") or "").strip()
                if not name:
                    continue
                rows.append({"id": row_id, "name": name, "is_lab": _excel_bool(_excel_value(row, "is_lab", False), False)})
                if row_id:
                    current_ids.add(row_id)
                added += 1
            manager.update_subjects_from_dicts(rows)

        elif kind == "sections":
            _require_excel_columns(df, kind)
            current_ids = {section.id for section in manager.data.sections}
            rows = [section.model_dump(mode="json") for section in manager.data.sections]
            for row in df.to_dict(orient="records"):
                row_id = str(_excel_value(row, "id", "") or "").strip()
                if row_id and row_id in current_ids:
                    continue
                name = str(_excel_value(row, "name", "") or "").strip()
                grade = str(_excel_value(row, "grade", "") or "").strip()
                if not name or not grade:
                    continue
                rows.append(
                    {
                        "id": row_id,
                        "name": name,
                        "grade": grade,
                        "count": _excel_int(_excel_value(row, "count", 0), 0),
                        "is_teaching_group": _excel_bool(_excel_value(row, "is_teaching_group", False), False),
                        "member_section_ids": _csv_tokens(_excel_value(row, "member_section_ids", [])),
                        "member_student_counts": _member_student_counts(_excel_value(row, "member_student_counts", {})),
                        "member_student_numbers": json.loads(str(_excel_value(row, "member_student_numbers", "{}") or "{}")),
                        "parallel_group_id": str(_excel_value(row, "parallel_group_id", "") or "").strip(),
                        "group_subject_ids": _csv_tokens(_excel_value(row, "group_subject_ids", [])),
                    }
                )
                if row_id:
                    current_ids.add(row_id)
                added += 1
            rows, remapped_section_ids, legacy_detections = convert_legacy_language_sections(
                prepare_section_rows(rows),
                assignments=manager.data.assignments,
            )
            if remapped_section_ids:
                warnings.append(
                    "Μετατράπηκαν αυτόματα legacy _FR/_DE sections σε teaching groups: "
                    + ", ".join(sorted(remapped_section_ids))
                )
                for assignment in manager.data.assignments:
                    current_section_id = str(getattr(assignment, "section_id", "") or "").strip()
                    if current_section_id in remapped_section_ids:
                        assignment.section_id = remapped_section_ids[current_section_id]
            blocked_legacy = [item.base_section_id for item in legacy_detections if not item.safe_to_migrate]
            if blocked_legacy:
                warnings.append("Legacy _FR/_DE sections θέλουν χειροκίνητο έλεγχο: " + ", ".join(blocked_legacy))
            manager.update_sections_from_dicts(rows)

        elif kind == "rooms":
            _require_excel_columns(df, kind)
            current_ids = {room.id for room in manager.data.rooms}
            rows = [room.model_dump(mode="json") for room in manager.data.rooms]
            for row in df.to_dict(orient="records"):
                row_id = str(_excel_value(row, "id", "") or "").strip()
                if row_id and row_id in current_ids:
                    continue
                name = str(_excel_value(row, "name", "") or "").strip()
                if not name:
                    continue
                next_id = row_id or f"ROOM_{uuid.uuid4().hex[:8].upper()}"
                rows.append(
                    {
                        "id": next_id,
                        "name": name,
                        "room_type": str(_excel_value(row, "room_type", _excel_value(row, "type", "classroom")) or "classroom").strip(),
                        "usage_mode": str(_excel_value(row, "usage_mode", "general") or "general").strip(),
                        "capacity": _excel_int(_excel_value(row, "capacity", 0), 0),
                        "is_lab": _excel_bool(_excel_value(row, "is_lab", False), False),
                    }
                )
                current_ids.add(next_id)
                added += 1
            manager.update_rooms_from_dicts(rows)

        elif kind in {"assignments", "curriculum"}:
            _require_excel_columns(df, kind)
            added_subject_catalog_count = _ensure_subject_catalog_for_assignment_import(manager.data)
            if added_subject_catalog_count:
                warnings.append(f"Προστέθηκαν αυτόματα {added_subject_catalog_count} προεπιλεγμένα μαθήματα για αντιστοίχιση αναθέσεων.")
            existing_ids = {requirement.id for requirement in manager.data.teaching_requirements}
            existing_signatures = {
                (
                    requirement.teacher_id,
                    requirement.subject_id,
                    requirement.section_id,
                    int(requirement.hours_per_week),
                    getattr(getattr(requirement, "assignment_type", ""), "value", getattr(requirement, "assignment_type", "")),
                    str(requirement.co_teacher_id or ""),
                )
                for requirement in manager.data.teaching_requirements
            }
            actions = []
            assignment_rows = df.to_dict(orient="records")
            if "hours" not in df.columns and {"section", "subject", "teacher", "day", "period"}.issubset(set(df.columns)):
                grouped_rows: dict[tuple[str, str, str, str, str, str], dict[str, Any]] = {}
                for idx, row in enumerate(assignment_rows):
                    if _is_blank_excel_value(_excel_value(row, "section", "")) or _is_blank_excel_value(_excel_value(row, "subject", "")) or _is_blank_excel_value(_excel_value(row, "teacher", "")):
                        continue
                    if _is_blank_excel_value(_excel_value(row, "day", "")) or _excel_int(_excel_value(row, "period", 0), 0) <= 0:
                        continue
                    key = (
                        str(_excel_value(row, "section", "") or "").strip(),
                        str(_excel_value(row, "subject", "") or "").strip(),
                        str(_excel_value(row, "teacher", "") or "").strip(),
                        str(_excel_value(row, "co_teacher_id", "") or "").strip(),
                        str(_excel_value(row, "assignment_type", "A/B") or "A/B").strip(),
                        str(_excel_value(row, "room_id", _excel_value(row, "room", "")) or "").strip(),
                    )
                    grouped = grouped_rows.setdefault(
                        key,
                        {
                            "id": str(_excel_value(row, "id", "") or "").strip(),
                            "section": key[0],
                            "subject": key[1],
                            "teacher": key[2],
                            "co_teacher_id": key[3],
                            "assignment_type": key[4],
                            "room_id": key[5],
                            "hours": 0,
                            "_row_number": idx + 2,
                        },
                    )
                    grouped["hours"] = int(grouped.get("hours") or 0) + 1
                assignment_rows = list(grouped_rows.values())

            for idx, row in enumerate(assignment_rows):
                row_number = int(row.get("_row_number") or idx + 2)
                teacher_value = str(_excel_value(row, "teacher", "") or "").strip()
                subject_value = str(_excel_value(row, "subject", "") or "").strip()
                section_value = str(_excel_value(row, "section", "") or "").strip()
                teacher_obj = resolve_teacher_for_import(teacher_value, manager.data.teachers)
                subject_obj = resolve_subject_for_import(
                    subject_value,
                    manager.data.subjects,
                    teacher=teacher_obj,
                )
                section_obj = resolve_section_for_import(
                    section_value,
                    manager.data.sections,
                    subject_id=getattr(subject_obj, "id", None),
                    teacher=teacher_obj,
                )
                hours = _excel_int(_excel_value(row, "hours", 0), 0)
                co_teacher_value = str(_excel_value(row, "co_teacher_id", "") or "").strip()
                co_teacher_obj = resolve_teacher_for_import(co_teacher_value, manager.data.teachers) if co_teacher_value else None
                assignment_type = str(_excel_value(row, "assignment_type", "A/B") or "A/B").strip() or "A/B"
                room_value = str(_excel_value(row, "room_id", _excel_value(row, "room", "")) or "").strip()
                if not teacher_obj or not subject_obj or not section_obj or hours <= 0:
                    errors.append(
                        _assignment_row_error(
                            row_number,
                            teacher_value=teacher_value,
                            subject_value=subject_value,
                            section_value=section_value,
                            hours=hours,
                            teacher_found=teacher_obj is not None,
                            subject_found=subject_obj is not None,
                            section_found=section_obj is not None,
                        )
                    )
                    continue
                if co_teacher_value and not co_teacher_obj:
                    errors.append(f"Row {row_number}: άγνωστος συνδιδάσκων '{co_teacher_value}'.")
                    continue
                signature = (teacher_obj.id, subject_obj.id, section_obj.id, hours, assignment_type, co_teacher_obj.id if co_teacher_obj else "")
                if signature in existing_signatures:
                    warnings.append(f"Row {row_number}: η ανάθεση υπάρχει ήδη και παραλείφθηκε.")
                    continue
                assignment_id = str(_excel_value(row, "id", "") or "").strip() or f"IMP_{section_obj.id}_{subject_obj.id}_{teacher_obj.id}_{idx}"
                if assignment_id in existing_ids:
                    assignment_id = f"{assignment_id}_{uuid.uuid4().hex[:4]}"
                existing_ids.add(assignment_id)
                existing_signatures.add(signature)
                actions.append(
                    {
                        "action_type": "create_assignment",
                        "assignment": {
                            "id": assignment_id,
                            "teacher_id": teacher_obj.id,
                            "subject_id": subject_obj.id,
                            "section_id": section_obj.id,
                            "hours_per_week": hours,
                            "assignment_type": assignment_type,
                            "is_co_teaching": bool(co_teacher_obj),
                            "co_teacher_id": co_teacher_obj.id if co_teacher_obj else "",
                            "room_id": room_value,
                        },
                    }
                )
                added += 1
            if actions:
                result = apply_intent_payload(
                    {
                        "assistant_text": f"Excel import {kind}",
                        "needs_clarification": False,
                        "actions": actions,
                    },
                    state_manager=manager,
                    save=True,
                )
                errors.extend(result.get("errors") or [])
                warnings.extend(result.get("warnings") or [])

        elif kind == "constraints":
            _require_excel_columns(df, kind)
            type_column = "constraint_type" if "constraint_type" in df.columns else "type"
            actions = []
            for idx, row in enumerate(df.to_dict(orient="records")):
                constraint_type = str(_excel_value(row, type_column, "") or "").strip()
                if not constraint_type:
                    continue
                scope = str(_excel_value(row, "scope", "") or "").strip().lower()
                target = str(_excel_value(row, "target", "") or "").strip()
                teacher_target = str(_excel_value(row, "teacher", "") or "").strip()
                subject_target = str(_excel_value(row, "subject", "") or "").strip()
                section_target = str(_excel_value(row, "section", "") or "").strip()
                room_target = str(_excel_value(row, "room_id", _excel_value(row, "room", "")) or "").strip()
                if not scope:
                    if teacher_target:
                        scope, target = "teacher", teacher_target
                    elif subject_target:
                        scope, target = "subject", subject_target
                    elif section_target:
                        scope, target = "section", section_target
                    elif room_target:
                        scope, target = "room", room_target
                payload: dict[str, Any] = {
                    "constraint_type": constraint_type,
                    "weight": _excel_int(_excel_value(row, "weight", 10), 10),
                    "is_hard": _excel_bool(_excel_value(row, "hard", True), True),
                }
                if constraint_type == "section_subject_sequence":
                    sequence = _excel_value(row, "sequence_requirement_ids", "[]")
                    if isinstance(sequence, str):
                        sequence = json.loads(sequence)
                    if not isinstance(sequence, list):
                        raise ValueError("Η σειρά μαθημάτων χρειάζεται λίστα αναθέσεων.")
                    payload["sequence_requirement_ids"] = sequence
                    payload["is_enabled"] = _excel_bool(_excel_value(row, "is_enabled", True), True)
                day = _parse_import_day(_excel_value(row, "day", "")) or str(_excel_value(row, "day", "") or "").strip()
                if day:
                    payload["day"] = day
                period = _excel_int(_excel_value(row, "period", 0), 0)
                if period > 0:
                    payload["period"] = period
                max_period = _excel_int(_excel_value(row, "max_period", 0), 0)
                if max_period > 0:
                    payload["max_period"] = max_period
                desired_gaps = _excel_int(_excel_value(row, "desired_gaps", -1), -1)
                if desired_gaps >= 0:
                    payload["desired_gaps"] = desired_gaps
                max_weekly_gaps = _excel_int(_excel_value(row, "max_weekly_gaps", -1), -1)
                if max_weekly_gaps >= 0:
                    payload["max_weekly_gaps"] = max_weekly_gaps
                if scope == "teacher" and target:
                    payload["teacher_id"] = target
                elif scope == "subject" and target:
                    payload["subject_id"] = target
                elif scope == "section" and target:
                    payload["section_id"] = target
                elif scope == "room" and target:
                    payload["room_id"] = target
                elif teacher_target:
                    payload["teacher_id"] = teacher_target
                elif subject_target:
                    payload["subject_id"] = subject_target
                elif section_target:
                    payload["section_id"] = section_target
                elif room_target:
                    payload["room_id"] = room_target
                actions.append({"action_type": "create_constraint", "constraint": payload})
                added += 1
            if actions:
                result = apply_intent_payload(
                    {
                        "assistant_text": "Excel import constraints",
                        "needs_clarification": False,
                        "actions": actions,
                    },
                    state_manager=manager,
                    save=True,
                )
                errors.extend(result.get("errors") or [])
                warnings.extend(result.get("warnings") or [])

        elif kind == "schedule":
            _require_excel_columns(df, kind)
            data = manager.data.model_copy(deep=True)
            req_by_id = {req.id: req for req in data.teaching_requirements}
            req_by_names = {
                (req.teacher_id, req.subject_id, str(req.section_id)): req
                for req in data.teaching_requirements
            }
            entries_by_req: dict[str, list[ScheduleEntry]] = defaultdict(list)
            for row in df.to_dict(orient="records"):
                day = _parse_import_day(_excel_value(row, "day", ""))
                period = _excel_int(_excel_value(row, "period", _excel_value(row, "hours", 0)), 0)
                if not day or period <= 0:
                    warnings.append(f"Παράλειψη γραμμής προγράμματος (ελλιπής ημέρα/ώρα): {row}")
                    continue
                # Προτίμηση match με ID (lossless), αλλιώς με ονόματα.
                req = req_by_id.get(str(_excel_value(row, "id", "") or "").strip())
                if req is None:
                    section = resolve_section_for_import(_excel_value(row, "section", ""), data.sections)
                    subject = resolve_subject_for_import(_excel_value(row, "subject", ""), data.subjects)
                    teacher = resolve_teacher_for_import(_excel_value(row, "teacher", ""), data.teachers)
                    if section and subject and teacher:
                        req = req_by_names.get((teacher.id, subject.id, str(section.id)))
                if req is None:
                    warnings.append(f"Δεν βρέθηκε ανάθεση για γραμμή: {row}")
                    continue
                room_id = str(_excel_value(row, "room", _excel_value(row, "room_id", "")) or "").strip() or req.room_id
                entries_by_req[req.id].append(
                    ScheduleEntry(
                        assignment_id=req.id,
                        teacher_id=req.teacher_id,
                        subject_id=req.subject_id,
                        section_id=req.section_id,
                        slot=TimeSlot(day=day, period=period),
                        room_id=room_id,
                        co_teacher_id=req.co_teacher_id,
                    )
                )
                added += 1
            if added == 0:
                raise ValueError("Δεν αναγνωρίστηκε καμία έγκυρη γραμμή προγράμματος. Έλεγξε τις στήλες (ID ή section/subject/teacher + day + period).")
            data.base_schedule = WeeklySchedule(
                scheduled_assignments=[
                    ScheduledAssignment(requirement_id=req_id, entries=entries)
                    for req_id, entries in entries_by_req.items()
                ]
            )
            data.sync_legacy_from_core()
            manager.save_data(data)

        elif kind == "duties":
            _require_excel_columns(df, kind)
            data = manager.data.model_copy(deep=True)
            posts: list[DutyPost] = []
            for row in df.to_dict(orient="records"):
                name = str(_excel_value(row, "name", "") or "").strip()
                if not name:
                    continue
                posts.append(
                    DutyPost(
                        name=name,
                        required_teachers=max(1, _excel_int(_excel_value(row, "required_teachers", _excel_value(row, "teachers", 1)), 1)),
                        split_enabled=_excel_bool(_excel_value(row, "split_enabled", _excel_value(row, "split", False)), False),
                        split_after_period=max(1, _excel_int(_excel_value(row, "split_after_period", 3), 3)),
                    )
                )
                added += 1
            data.duty_posts = posts
            valid_ids = {post.id for post in posts}
            data.duty_assignments = [a for a in data.duty_assignments if a.post_id in valid_ids]
            manager.save_data(data)

        elif kind == "emergency":
            _require_excel_columns(df, kind)
            data = manager.data.model_copy(deep=True)
            # Match by (section, subject) ώστε να επιτρέπεται αναπληρωτής διαφορετικός καθηγητής.
            req_by_section_subject: dict[tuple[str, str], Any] = {}
            for req in data.teaching_requirements:
                req_by_section_subject.setdefault((str(req.section_id), req.subject_id), req)
            plans_entries: dict[str, list[ScheduleEntry]] = defaultdict(list)
            for row in df.to_dict(orient="records"):
                section = resolve_section_for_import(_excel_value(row, "section", ""), data.sections)
                subject = resolve_subject_for_import(_excel_value(row, "subject", ""), data.subjects)
                teacher = resolve_teacher_for_import(_excel_value(row, "teacher", ""), data.teachers)
                day = _parse_import_day(_excel_value(row, "day", ""))
                plan_day = _parse_import_day(_excel_value(row, "plan_day", _excel_value(row, "day", ""))) or day
                period = _excel_int(_excel_value(row, "period", 0), 0)
                if not (section and subject and teacher and day and plan_day and period > 0):
                    warnings.append(f"Παράλειψη γραμμής έκτακτου (ελλιπή στοιχεία): {row}")
                    continue
                row_id = str(_excel_value(row, "id", "") or "").strip()
                req = req_by_section_subject.get((str(section.id), subject.id))
                requirement_id = row_id or (req.id if req else f"EMG_{section.id}_{subject.id}")
                room_id = str(_excel_value(row, "room", _excel_value(row, "room_id", "")) or "").strip() or (req.room_id if req else None)
                plans_entries[plan_day].append(
                    ScheduleEntry(
                        assignment_id=requirement_id,
                        teacher_id=teacher.id,
                        subject_id=subject.id,
                        section_id=str(section.id),
                        slot=TimeSlot(day=day, period=period),
                        room_id=room_id,
                    )
                )
                added += 1
            new_plans = []
            for plan_day, entries in plans_entries.items():
                grouped: dict[str, list[ScheduleEntry]] = defaultdict(list)
                for entry in entries:
                    grouped[entry.assignment_id].append(entry)
                new_plans.append(
                    EmergencyPlan(
                        id=f"EMG_{plan_day}_{uuid.uuid4().hex[:6]}",
                        day=plan_day,
                        repaired_schedule=WeeklySchedule(
                            scheduled_assignments=[
                                ScheduledAssignment(requirement_id=rid, entries=ents)
                                for rid, ents in grouped.items()
                            ]
                        ),
                    )
                )
            data.emergency_plans = new_plans
            manager.save_data(data)

        else:
            raise ValueError(f"Άγνωστο Excel import kind: {kind}")
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία Excel import: {exc}"])

    return _result_payload(
        status="ok" if not errors else "needs_attention",
        state_manager=manager,
        saved=not errors,
        applied=[f"Εισήχθησαν {added} γραμμές από Excel ({kind})."] if added else [],
        warnings=warnings,
        errors=errors,
    )


def move_schedule_entry_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("move payload must be a JSON object")
        assignment_id = str(parsed.get("assignment_id") or "").strip()
        entry_idx = int(parsed.get("entry_index") or 0)
        day = str(parsed.get("day") or "").strip() or None
        raw_period = parsed.get("period")
        period = None if raw_period in (None, "") else int(raw_period)
        scope = str(parsed.get("scope") or "section").strip().lower()
        if not assignment_id:
            raise ValueError("assignment_id is required")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο move payload: {exc}"])

    candidate_data = manager.data.model_copy(deep=True)
    visible_section_ids = {str(getattr(section, "id", "") or "").strip() for section in manager.data.sections}
    changed = apply_manual_schedule_move(
        candidate_data,
        assignment_id=assignment_id,
        entry_idx=entry_idx,
        day_key=day,
        period=period,
        scope=scope,
        visible_section_ids=visible_section_ids,
    )
    if not changed:
        return _result_payload(status="error", state_manager=manager, errors=["Δεν έγινε αλλαγή στο πρόγραμμα."])

    from src.services.schedule_quality import hard_schedule_errors
    validation_errors = hard_schedule_errors(candidate_data, candidate_data.base_schedule)
    if validation_errors:
        return _result_payload(status="error", state_manager=manager,
            errors=["Η αλλαγή απορρίφθηκε· το προηγούμενο πρόγραμμα διατηρείται."]+validation_errors[:12])
    manager.save_data(candidate_data)
    _archive_base_schedule_safely(
        manager.data,
        "manual_base_schedule_change",
        "Χειροκίνητη αλλαγή κανονικού",
        schedule=manager.data.base_schedule,
    )
    action = "διαγράφηκε" if not day or period is None else f"μετακινήθηκε σε {day} / ώρα {period}"
    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=[f"Η εγγραφή {assignment_id} #{entry_idx + 1} {action}."],
    )


def reoptimize_around_moves_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    """Apply one or more manual drag&drop moves, pin them, and re-run the full
    weekly solver so the rest of the timetable is re-optimised around the locked
    changes. Returns a preview (save=false) or persists it (save=true)."""
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("reoptimize payload must be a JSON object")
        raw_moves = parsed.get("moves") or []
        if not isinstance(raw_moves, list):
            raise ValueError("moves must be a list")
        lock_mode = str(parsed.get("lock_mode") or "all").strip().lower()
        if lock_mode not in {"all", "last"}:
            lock_mode = "all"
        save = bool(parsed.get("save", False))
        moves: list[dict[str, Any]] = []
        for raw in raw_moves:
            if not isinstance(raw, dict):
                continue
            assignment_id = str(raw.get("assignment_id") or "").strip()
            if not assignment_id:
                continue
            raw_period = raw.get("period")
            moves.append(
                {
                    "assignment_id": assignment_id,
                    "entry_index": int(raw.get("entry_index") or 0),
                    "day": (str(raw.get("day") or "").strip() or None),
                    "period": (None if raw_period in (None, "") else int(raw_period)),
                    "scope": (str(raw.get("scope") or "section").strip().lower()),
                }
            )
        if not moves:
            raise ValueError("at least one move is required")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο reoptimize payload: {exc}"])

    candidate_data = manager.data.model_copy(deep=True)
    candidate_data.sync_core_from_legacy()
    if not candidate_data.base_schedule.entries():
        return _result_payload(
            status="error",
            state_manager=manager,
            errors=["Δεν υπάρχει αποθηκευμένο πρόγραμμα για επεξεργασία."],
        )
    # Soft coverage (same proven pattern as the emergency replanner): with hard
    # locked slots + all other hard constraints, demanding every lesson be placed
    # can make the model INFEASIBLE. Soft coverage lets CP-SAT keep a feasible
    # solution and still rewards placing as many lessons as possible.
    candidate_data.solver_rules.enforce_assignment_coverage = False

    visible_section_ids = {str(getattr(section, "id", "") or "").strip() for section in candidate_data.sections}

    applied_moves: list[dict[str, Any]] = []
    for move in moves:
        changed = apply_manual_schedule_move(
            candidate_data,
            assignment_id=move["assignment_id"],
            entry_idx=move["entry_index"],
            day_key=move["day"],
            period=move["period"],
            scope=move["scope"],
            visible_section_ids=visible_section_ids,
        )
        if changed and move["day"] and move["period"] is not None:
            applied_moves.append(move)

    if not applied_moves:
        return _result_payload(
            status="error",
            state_manager=manager,
            errors=["Καμία έγκυρη μετακίνηση δεν εφαρμόστηκε."],
        )

    moves_to_lock = applied_moves if lock_mode == "all" else applied_moves[-1:]
    lock_keys = {(move["assignment_id"], move["day"], int(move["period"])) for move in moves_to_lock}
    locked_entries: list[ScheduleEntry] = []
    for entry in candidate_data.base_schedule.entries():
        day_val = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
        if (entry.assignment_id, day_val, int(entry.slot.period)) in lock_keys:
            locked_entries.append(entry)

    last_day = applied_moves[-1]["day"]
    try:
        affected_day = Day(str(last_day))
    except ValueError:
        affected_day = candidate_data.schedule_frame.days[0]

    replanning_request = ReplanningRequest(
        base_schedule=candidate_data.base_schedule,
        affected_day=affected_day,
        absent_teacher_ids=[],
        unavailable_room_ids=[],
        locked_entries=locked_entries,
    )

    solver_data = candidate_data.model_copy(deep=True)
    updated_data, execution_result, schedule_generated = _run_solver(
        manager,
        solver_data,
        ActionExecutionResult(
            applied=[f"Re-optimize γύρω από {len(locked_entries)} κλειδωμένες αλλαγές ({lock_mode})."]
        ),
        replanning_request=replanning_request,
        preference_kind="weekly",
    )
    if not schedule_generated or execution_result.errors:
        return _result_payload(
            status="needs_attention",
            state_manager=manager,
            input_data=manager.data,
            applied=execution_result.applied,
            warnings=execution_result.warnings,
            errors=execution_result.errors or ["Δεν βρέθηκε εφικτό re-optimized πρόγραμμα."],
        )

    preference_fit = _preference_fit_for_schedule(
        manager,
        updated_data,
        updated_data.base_schedule,
        preference_kind="weekly",
        candidate_id="pending_reoptimized_schedule",
    )

    if save:
        data = updated_data.model_copy(deep=True)
        data.sync_legacy_from_core()
        manager.save_data(data)
        _archive_base_schedule_safely(
            manager.data,
            "manual_base_schedule_change",
            "Re-optimized αλλαγή κανονικού",
            schedule=manager.data.base_schedule,
        )
        return _result_payload(
            status="ok",
            state_manager=manager,
            saved=True,
            applied=execution_result.applied
            + [f"Αποθηκεύτηκε re-optimized πρόγραμμα ({_schedule_entry_count(updated_data)} τοποθετήσεις)."],
            warnings=execution_result.warnings,
            extra={"preference_fit": preference_fit, "locked_count": len(locked_entries)},
        )

    _archive_base_schedule_safely(
        updated_data,
        "generated_base_candidate",
        "Δημιουργία re-optimized πρότασης κανονικού",
        schedule=updated_data.base_schedule,
    )
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=updated_data,
        saved=False,
        applied=execution_result.applied,
        warnings=execution_result.warnings,
        extra={
            "schedule_generated": True,
            "base_schedule": _model_json(updated_data.base_schedule),
            "candidate_data": _model_json(updated_data),
            "preference_fit": preference_fit,
            "locked_count": len(locked_entries),
        },
    )


def validation_report(*, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    issues = manager.get_validation_issues()
    return _result_payload(
        status="ok",
        state_manager=manager,
        extra={
            "summary": manager.get_validation_summary(
                title="### Έλεγχος δεδομένων",
                max_items_per_severity=25,
                include_success_message=True,
            ),
            "issues": [
                {
                    "code": getattr(issue, "code", ""),
                    "message": getattr(issue, "message", ""),
                    "severity": getattr(getattr(issue, "severity", None), "value", getattr(issue, "severity", "")),
                    "related_ids": list(getattr(issue, "related_ids", []) or []),
                }
                for issue in issues
            ],
        },
    )


def constraint_compliance_report(*, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    data = manager.data
    data.sync_core_from_legacy()
    if not data.base_schedule.entries():
        return _result_payload(
            status="needs_attention",
            state_manager=manager,
            errors=["Δεν υπάρχει αποθηκευμένο κανονικό πρόγραμμα για έλεγχο τήρησης περιορισμών."],
            extra={"rows": [], "teacher_summary": {}},
        )

    results = evaluate_constraint_compliance(data, data.base_schedule)
    rows = [
        {
            "id": item.constraint_id,
            "label": item.label,
            "description": item.description,
            "teacher_id": item.teacher_id,
            "satisfied": item.satisfied,
            "total": item.total,
            "percentage": item.percentage,
            "is_hard": item.is_hard,
        }
        for item in results
    ]
    summary = teacher_compliance_summary(results)
    return _result_payload(
        status="ok",
        state_manager=manager,
        extra={
            "rows": rows,
            "teacher_summary": summary,
        },
    )


def preference_memory_status(*, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    memory = manager.preference_memory

    def profile_payload(profile) -> dict[str, Any]:
        return {
            "review_count": int(getattr(profile, "review_count", 0) or 0),
            "objective_weights": dict(getattr(profile, "objective_weights", {}) or {}),
            "preferred_metrics": dict(getattr(profile, "preferred_metrics", {}) or {}),
        }

    latest_reviews = []
    for review in list(getattr(memory, "reviews", []) or [])[-5:][::-1]:
        latest_reviews.append(
            {
                "id": str(getattr(review, "id", "") or ""),
                "schedule_kind": str(getattr(review, "schedule_kind", "") or ""),
                "schedule_id": str(getattr(review, "schedule_id", "") or ""),
                "rating": int(getattr(review, "rating", 0) or 0),
                "comment": str(getattr(review, "comment", "") or ""),
                "extracted_preferences": list(getattr(review, "extracted_preferences", []) or []),
                "preference_explanation": str(getattr(review, "preference_explanation", "") or ""),
            }
        )

    return _result_payload(
        status="ok",
        state_manager=manager,
        extra={
            "school_name": str(getattr(memory, "school_name", "") or ""),
            "weekly_profile": profile_payload(memory.weekly_schedule_profile),
            "replanning_profile": profile_payload(memory.replanning_profile),
            "latest_reviews": latest_reviews,
        },
    )


def clear_schedule_payload(payload: str | dict[str, Any] = "", *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if parsed and not isinstance(parsed, dict):
            raise ValueError("clear schedule payload must be a JSON object")
        include_emergency = bool((parsed or {}).get("include_emergency_plans", False))
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο clear payload: {exc}"])

    data = manager.data.model_copy(deep=True)
    _archive_base_schedule_safely(
        manager.data,
        "before_delete_base_schedule",
        "Αρχειοθέτηση πριν τη διαγραφή κανονικού",
        schedule=manager.data.base_schedule,
    )
    if include_emergency:
        for plan in manager.data.emergency_plans:
            _archive_emergency_plan_safely(
                manager.data,
                plan,
                "before_delete_emergency_schedule",
                "Αρχειοθέτηση πριν τη διαγραφή έκτακτου",
            )
    data.base_schedule = WeeklySchedule()
    if include_emergency:
        data.emergency_plans = []
    data.sync_legacy_from_core()
    manager.save_data(data)
    applied = ["Διαγράφηκε το αποδεκτό κανονικό πρόγραμμα."]
    if include_emergency:
        applied.append("Διαγράφηκαν και τα αποθηκευμένα έκτακτα προγράμματα.")
    return _result_payload(status="ok", state_manager=manager, saved=True, applied=applied)


def list_schedule_archives_payload(
    payload: str | dict[str, Any] = "",
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    # Opening the picker must never run StateManager's cleanup/synchronization writes.
    from src.state_manager import DATA_FILE
    from src.services.school_data_store import revision
    try:
        parsed = _parse_json_payload(payload)
        if parsed and not isinstance(parsed, dict):
            raise ValueError("list archives payload must be a JSON object")
        kind = str((parsed or {}).get("kind") or "").strip().lower()
        if kind in {"", "all", "*"}:
            kind = ""
        elif kind not in {"base", "emergency"}:
            raise ValueError("kind must be base, emergency, or all")
        invalid_archives: list[str] = []
        archives = list_schedule_archives(kind=kind or None, invalid_archives=invalid_archives)
        if state_manager is not None:
            source_revision = getattr(state_manager, "_data_revision", "")
        else:
            path = Path(DATA_FILE)
            source_revision = revision(path.read_bytes() if path.exists() else None)
        return {"status": "ok", "saved": False, "applied": [], "errors": [],
                "warnings": [f"Δεν διαβάστηκε το αποθηκευμένο πρόγραμμα: {name}" for name in sorted(invalid_archives)],
                "archives": [_archive_record_json(record) for record in archives],
                "source_data_revision": source_revision}
    except Exception as exc:
        return {"status": "error", "saved": False, "applied": [], "warnings": [], "archives": [],
                "errors": [f"Δεν ενημερώθηκε η λίστα αποθηκευμένων προγραμμάτων: {exc}"]}


def restore_schedule_archive_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    from src.services.schedule_archive_restore import ArchiveRestoreStore, restore_selected_archive
    manager = state_manager or ArchiveRestoreStore()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("restore archive payload must be a JSON object")
        result = restore_selected_archive(manager, parsed)
        extra = {"restored_kind": result.kind, "restored_path": str(result.path),
                 "restored_snapshot_id": result.snapshot_id, "archive_already_active": not result.changed}
        if result.plan is not None:
            extra["emergency_plan"] = _model_json(result.plan)
        return _result_payload(
            status="ok", state_manager=manager, saved=result.changed,
            applied=["Επαναφέρθηκε το επιλεγμένο αποθηκευμένο πρόγραμμα." if result.changed
                     else "Το επιλεγμένο πρόγραμμα είναι ήδη ενεργό."], extra=extra,
        )
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager,
                               errors=[f"Δεν επαναφέρθηκε το αποθηκευμένο πρόγραμμα: {exc}"])


def delete_schedule_archive_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("delete archive payload must be a JSON object")
        archive_path = str(parsed.get("path") or "").strip()
        if not archive_path:
            raise ValueError("path is required")
        record = delete_schedule_archive(archive_path)
    except ScheduleArchiveMissingError:
        # Deleting a stale list item is complete once that exact in-root file is absent.
        # Other path, suffix, permission and workbook errors still fail below.
        return _result_payload(
            status="ok", state_manager=manager, saved=False,
            applied=["Το αποθηκευμένο πρόγραμμα έχει ήδη διαγραφεί. Η λίστα ενημερώθηκε."],
            extra={"archive_already_absent": True},
        )
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία διαγραφής αποθηκευμένου προγράμματος: {exc}"])

    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=False,
        applied=[f"Διαγράφηκε το αποθηκευμένο snapshot {record.filename}."],
        extra={"deleted_archive": _archive_record_json(record)},
    )


def generate_emergency_schedule_payload(payload, *, state_manager=None, save=True):
    from src.services.emergency_workflow import generate_emergency
    return generate_emergency(payload, state_manager or StateManager(), save=save)


def refine_emergency_schedule_candidate_payload(payload, *, state_manager=None):
    from src.services.emergency_workflow import refine_emergency
    return refine_emergency(payload, state_manager or StateManager())


def accept_emergency_schedule_candidate_payload(payload, *, state_manager=None):
    from src.services.emergency_workflow import accept_emergency
    return accept_emergency(payload, state_manager or StateManager())


def delete_emergency_plan_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("delete emergency payload must be a JSON object")
        plan_id = str(parsed.get("id") or "").strip()
        raw_index = parsed.get("index")
        index = None if raw_index in (None, "") else int(raw_index)
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο delete payload: {exc}"])

    data = manager.data.model_copy(deep=True)
    selected_index: Optional[int] = None
    if plan_id:
        for idx, plan in enumerate(data.emergency_plans):
            if plan.id == plan_id:
                selected_index = idx
                break
    elif index is not None and 0 <= index < len(data.emergency_plans):
        selected_index = index
    if selected_index is None:
        return _result_payload(status="error", state_manager=manager, errors=["Δεν βρέθηκε έκτακτο πρόγραμμα για διαγραφή."])

    removed = data.emergency_plans.pop(selected_index)
    _archive_emergency_plan_safely(
        manager.data,
        removed,
        "before_delete_emergency_schedule",
        "Αρχειοθέτηση πριν τη διαγραφή έκτακτου",
    )
    manager.save_data(data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=[f"Διαγράφηκε το έκτακτο πρόγραμμα {removed.id}."],
    )


def export_ics_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    """Read-only ICS export, with optional dated teacher duties."""
    if state_manager is not None:
        manager = state_manager
    else:
        from src.state_manager import DATA_FILE
        from src.services.schedule_report import report_input_manager
        from src.services.school_data_store import SchoolDataError
        try:
            manager = report_input_manager(DATA_FILE)
        except (OSError, ValueError, SchoolDataError):
            return dict(status="error", saved=False,
                        errors=["Δεν ήταν δυνατή η ασφαλής ανάγνωση των δεδομένων για το ημερολόγιο."])
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("ics export payload must be a JSON object")
        output_path = str(parsed.get("path") or "").strip()
        if not output_path:
            raise ValueError("path is required")
        scope = str(parsed.get("scope") or "all").strip().lower()
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο ICS payload: {exc}"])

    try:
        from src.services.calendar_ics_request import prepare_calendar_export
        from copy import deepcopy

        # The legacy wrapper's model_copy synchronizes (and mutates) its source.
        # Export must read the selected core timetable without that side effect.
        data = deepcopy(manager.data)
        result = prepare_calendar_export(data, parsed)
        if not data.base_schedule.entries() and not result.duty_count:
            return _result_payload(
                status="needs_attention", state_manager=manager,
                errors=["Δεν υπάρχει αποθηκευμένο πρόγραμμα για εξαγωγή σε ημερολόγιο."],
            )
        resolved = Path(output_path).expanduser()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_bytes(result.text.encode("utf-8"))
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία εξαγωγής ICS: {exc}"])

    period_label = "εγγραφές ημερομηνιών" if parsed.get("date_to") else "εβδομαδιαίες εγγραφές"
    return _result_payload(
        status="ok", state_manager=manager, input_data=data,
        applied=[f"Εξαγωγή ημερολογίου ({result.lesson_count} μαθήματα, {result.duty_count} εφημερίες · {period_label}) στο {resolved}."],
        warnings=list(result.warnings),
        extra={"output_path": str(resolved), "event_count": result.event_count, "scope": scope,
               "lesson_event_count": result.lesson_count, "duty_event_count": result.duty_count,
               "include_duties": parsed.get("include_duties", False), "schedule_kind": "base",
               "date_from": parsed.get("date_from"), "date_to": parsed.get("date_to"),
               "timezone": "Europe/Athens"},
    )


def export_fet_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    """Εξαγωγή δεδομένων σε .fet XML συμβατό με το δωρεάν FET timetabling."""
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("fet export payload must be a JSON object")
        output_path = str(parsed.get("path") or "").strip()
        if not output_path:
            raise ValueError("path is required")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο FET payload: {exc}"])

    try:
        from src.services.fet_exchange import export_school as export_fet

        resolved = Path(output_path).expanduser()
        mapping = export_fet(manager.data, resolved)
        activity_count = len(mapping)
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία εξαγωγής FET: {exc}"])

    return _result_payload(
        status="ok",
        state_manager=manager,
        applied=[f"Εξαγωγή FET ({activity_count} activities) στο {resolved}."],
        extra={"output_path": str(resolved), "activity_count": activity_count},
    )


def import_fet_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None, preview=False) -> dict[str, Any]:
    """Import through the same preview and revision guard for every native caller."""
    from src.services.fet_exchange import import_school
    try:
        return import_school(_parse_json_payload(payload), preview=preview, manager=state_manager)
    except Exception as exc:
        return dict(status="error", saved=False, errors=[f"Εισαγωγή FET: {exc}"])


def export_public_html_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("HTML export payload must be a JSON object")
        output_path = Path(str(parsed.get("output_path") or "").strip()).expanduser()
        if not output_path:
            raise ValueError("output_path is required")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο HTML export payload: {exc}"])

    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(build_public_schedule_html(manager.data), encoding="utf-8")
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία HTML export: {exc}"])

    return _result_payload(
        status="ok",
        state_manager=manager,
        applied=[f"Δημιουργήθηκε public HTML πρόγραμμα: {output_path}"],
        extra={"output_path": str(output_path)},
    )


def _day_value(day: Any) -> str:
    return day.value if hasattr(day, "value") else str(day)


def record_schedule_review_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("review payload must be a JSON object")
        schedule_kind = str(parsed.get("schedule_kind") or "base").strip().lower()
        rating = int(parsed.get("rating") or 0)
        if rating < 1 or rating > 5:
            raise ValueError("rating must be between 1 and 5")
        comment = str(parsed.get("comment") or "")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο review payload: {exc}"])

    data = manager.data.model_copy(deep=True)
    data.sync_core_from_legacy()
    result_input_data = data
    try:
        raw_candidate_data = parsed.get("candidate_data") or parsed.get("input_data")
        candidate_data = SchoolScheduleInput.model_validate(raw_candidate_data) if raw_candidate_data else None
        if candidate_data is not None:
            candidate_data.sync_core_from_legacy()

        if schedule_kind == "emergency":
            raw_plan = parsed.get("emergency_plan")
            if raw_plan:
                selected_plan = EmergencyPlan.model_validate(raw_plan)
                review_data = candidate_data or data
                review_data.sync_core_from_legacy()
                selected_day = Day(_day_value(selected_plan.day))
                selected_day_value = selected_day.value
                replanning_request = ReplanningRequest(
                    base_schedule=review_data.base_schedule,
                    affected_day=selected_day,
                    absent_teacher_ids=list(selected_plan.absent_teacher_ids),
                    unavailable_room_ids=list(selected_plan.unavailable_room_ids),
                    locked_entries=[
                        entry
                        for entry in review_data.base_schedule.entries()
                        if _day_value(entry.slot.day) != selected_day_value
                    ],
                )
                solve_result = build_solve_result(
                    input_data=review_data,
                    schedule=selected_plan.repaired_schedule,
                    diagnostics=list(selected_plan.diagnostics) + ["Computed from a pending emergency candidate."],
                    status="PENDING_EMERGENCY",
                    feasible=True,
                    candidate_id=selected_plan.id,
                    preference_profile=manager.preference_memory.replanning_profile,
                    replanning_request=replanning_request,
                )
                review = manager.record_schedule_review(
                    solve_result,
                    rating=rating,
                    comment=comment,
                    schedule_kind="emergency",
                    input_data=review_data,
                )
                preference_fit = explain_preference_fit(
                    solve_result.metrics,
                    solve_result.score_breakdown,
                    manager.preference_memory.replanning_profile,
                )
                return _result_payload(
                    status="ok",
                    state_manager=manager,
                    input_data=review_data,
                    saved=True,
                    applied=[f"Αποθηκεύτηκε αξιολόγηση πρότασης έκτακτου ({review.id})."],
                    extra={
                        "review": _model_json(review),
                        "preference_fit": preference_fit,
                    },
                )

            emergency_plan_id = str(parsed.get("emergency_plan_id") or "").strip()
            emergency_index_raw = parsed.get("emergency_plan_index")
            emergency_index = int(emergency_index_raw) if emergency_index_raw not in (None, "") else None
            selected_plan = None
            if emergency_plan_id:
                selected_plan = next((plan for plan in data.emergency_plans if str(plan.id) == emergency_plan_id), None)
            elif emergency_index is not None and 0 <= emergency_index < len(data.emergency_plans):
                selected_plan = data.emergency_plans[emergency_index]
            if selected_plan is None:
                return _result_payload(
                    status="error",
                    state_manager=manager,
                    errors=["Δεν βρέθηκε το έκτακτο πρόγραμμα για αξιολόγηση."],
                )
            selected_day = Day(_day_value(selected_plan.day))
            selected_day_value = selected_day.value
            replanning_request = ReplanningRequest(
                base_schedule=data.base_schedule,
                affected_day=selected_day,
                absent_teacher_ids=list(selected_plan.absent_teacher_ids),
                unavailable_room_ids=list(selected_plan.unavailable_room_ids),
                locked_entries=[
                    entry
                    for entry in data.base_schedule.entries()
                    if _day_value(entry.slot.day) != selected_day_value
                ],
            )
            solve_result = build_solve_result(
                input_data=data,
                schedule=selected_plan.repaired_schedule,
                diagnostics=list(selected_plan.diagnostics) + ["Computed from a saved emergency plan."],
                status="SAVED_EMERGENCY",
                feasible=True,
                candidate_id=selected_plan.id,
                preference_profile=manager.preference_memory.replanning_profile,
                replanning_request=replanning_request,
            )
            review = manager.record_schedule_review(
                solve_result,
                rating=rating,
                comment=comment,
                schedule_kind="emergency",
                input_data=data,
            )
            preference_fit = explain_preference_fit(
                solve_result.metrics,
                solve_result.score_breakdown,
                manager.preference_memory.replanning_profile,
            )
        else:
            raw_schedule = parsed.get("base_schedule")
            candidate_schedule = WeeklySchedule.model_validate(raw_schedule) if raw_schedule else None
            review_data = candidate_data or data
            result_input_data = review_data
            if candidate_schedule is None and candidate_data is not None:
                candidate_schedule = candidate_data.base_schedule
            if candidate_schedule is None and not review_data.base_schedule.entries():
                return _result_payload(
                    status="error",
                    state_manager=manager,
                    errors=["Δεν υπάρχει αποθηκευμένο κανονικό πρόγραμμα για αξιολόγηση."],
                )
            schedule = candidate_schedule or review_data.base_schedule
            solve_result = build_solve_result(
                input_data=review_data,
                schedule=schedule,
                diagnostics=[
                    "Computed from a pending weekly candidate."
                    if candidate_schedule is not None
                    else "Computed from the currently saved weekly schedule."
                ],
                status="PENDING_BASE" if candidate_schedule is not None else "CURRENT",
                feasible=True,
                candidate_id="pending_weekly_schedule" if candidate_schedule is not None else "current_weekly_schedule",
                preference_profile=manager.preference_memory.weekly_schedule_profile,
            )
            review = manager.record_schedule_review(
                solve_result,
                rating=rating,
                comment=comment,
                schedule_kind="base",
                input_data=review_data,
            )
            preference_fit = explain_preference_fit(
                solve_result.metrics,
                solve_result.score_breakdown,
                manager.preference_memory.weekly_schedule_profile,
            )
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία αποθήκευσης αξιολόγησης: {exc}"])

    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=result_input_data,
        saved=True,
        applied=[f"Αποθηκεύτηκε αξιολόγηση προγράμματος ({review.id})."],
        extra={
            "review": _model_json(review),
            "preference_fit": preference_fit,
        },
    )


def schedule_preference_fit_payload(
    payload: str | dict[str, Any] = "",
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if parsed and not isinstance(parsed, dict):
            raise ValueError("preference fit payload must be a JSON object")
        schedule_kind = str((parsed or {}).get("schedule_kind") or "base").strip().lower()
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο preference-fit payload: {exc}"])

    data = manager.data.model_copy(deep=True)
    data.sync_core_from_legacy()
    try:
        if schedule_kind == "emergency":
            emergency_plan_id = str((parsed or {}).get("emergency_plan_id") or "").strip()
            emergency_index_raw = (parsed or {}).get("emergency_plan_index")
            emergency_index = int(emergency_index_raw) if emergency_index_raw not in (None, "") else None
            selected_plan = None
            if emergency_plan_id:
                selected_plan = next((plan for plan in data.emergency_plans if str(plan.id) == emergency_plan_id), None)
            elif emergency_index is not None and 0 <= emergency_index < len(data.emergency_plans):
                selected_plan = data.emergency_plans[emergency_index]
            elif data.emergency_plans:
                selected_plan = data.emergency_plans[0]
            if selected_plan is None:
                return _result_payload(
                    status="needs_attention",
                    state_manager=manager,
                    errors=["Δεν βρέθηκε αποθηκευμένο έκτακτο πρόγραμμα για preference fit."],
                    extra={"preference_fit": []},
                )

            selected_day = Day(_day_value(selected_plan.day))
            selected_day_value = selected_day.value
            replanning_request = ReplanningRequest(
                base_schedule=data.base_schedule,
                affected_day=selected_day,
                absent_teacher_ids=list(selected_plan.absent_teacher_ids),
                unavailable_room_ids=list(selected_plan.unavailable_room_ids),
                locked_entries=[
                    entry
                    for entry in data.base_schedule.entries()
                    if _day_value(entry.slot.day) != selected_day_value
                ],
            )
            solve_result = build_solve_result(
                input_data=data,
                schedule=selected_plan.repaired_schedule,
                diagnostics=list(selected_plan.diagnostics) + ["Computed from a saved emergency plan."],
                status="SAVED_EMERGENCY",
                feasible=True,
                candidate_id=selected_plan.id,
                preference_profile=manager.preference_memory.replanning_profile,
                replanning_request=replanning_request,
            )
            preference_fit = explain_preference_fit(
                solve_result.metrics,
                solve_result.score_breakdown,
                manager.preference_memory.replanning_profile,
            )
            return _result_payload(
                status="ok",
                state_manager=manager,
                extra={
                    "schedule_kind": "emergency",
                    "emergency_plan_id": selected_plan.id,
                    "preference_fit": preference_fit,
                },
            )

        if not data.base_schedule.entries():
            return _result_payload(
                status="needs_attention",
                state_manager=manager,
                errors=["Δεν υπάρχει αποθηκευμένο κανονικό πρόγραμμα για preference fit."],
                extra={"preference_fit": []},
            )
        solve_result = build_solve_result(
            input_data=data,
            schedule=data.base_schedule,
            diagnostics=["Computed from the currently saved weekly schedule."],
            status="CURRENT",
            feasible=True,
            candidate_id="current_weekly_schedule",
            preference_profile=manager.preference_memory.weekly_schedule_profile,
        )
        preference_fit = explain_preference_fit(
            solve_result.metrics,
            solve_result.score_breakdown,
            manager.preference_memory.weekly_schedule_profile,
        )
        return _result_payload(
            status="ok",
            state_manager=manager,
            extra={
                "schedule_kind": "base",
                "preference_fit": preference_fit,
            },
        )
    except Exception as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Αποτυχία preference fit: {exc}"])


def seed_defaults_payload(payload: str | dict[str, Any] = "", *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if parsed and not isinstance(parsed, dict):
            raise ValueError("seed payload must be a JSON object")
        school_type = str((parsed or {}).get("school_type") or manager.data.school_type).strip()
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο seed payload: {exc}"])

    before = len(manager.data.subjects)
    if school_type.lower() in ("gel", "schooltype.gel") or manager.data.school_type == "gel":
        from src.services.gel_groups import control
        return control("school-type", {"school_type":school_type.lower().removeprefix("schooltype.")}, manager)
    manager.seed_defaults(school_type)
    added = max(len(manager.data.subjects) - before, 0)
    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=[f"Προστέθηκαν {added} missing default μαθήματα για {school_type}."],
    )


def _run_solver(
    state_manager: StateManager,
    input_data: SchoolScheduleInput,
    result: Optional[ActionExecutionResult] = None,
    *,
    replanning_request: Optional[ReplanningRequest] = None,
    preference_kind: str = "weekly",
    allow_best_effort_fallback: bool = False,
    continuation_job=None,
    locked_teacher_ids=None,
) -> tuple[SchoolScheduleInput, ActionExecutionResult, bool]:
    execution_result = result or ActionExecutionResult()
    from src.solvers.fet_source import require_native_engine
    try:
        require_native_engine(input_data)
    except ValueError as exc:
        execution_result.errors.append(str(exc))
        return input_data, execution_result, False
    if input_data.solver_rules.solver_engine == "fet":
        from src.solvers.fet_capabilities import fet_capabilities
        capability = fet_capabilities(input_data, replanning_request=replanning_request)
        if not capability['supported']:
            execution_result.errors.extend([capability['binary']['message'], *capability['unsupported']])
            return input_data, execution_result, False
    for constraint in input_data.constraints:
        if not constraint.is_enabled:
            continue
        guidance = unsupported_constraint_guidance(constraint)
        if guidance is not None:
            if constraint.is_hard:
                execution_result.errors.append(f"Ο υποχρεωτικός περιορισμός '{constraint.id}' δεν υποστηρίζεται: {guidance}")
                return input_data, execution_result, False
            type_value = getattr(getattr(constraint, "constraint_type", None), "value", getattr(constraint, "constraint_type", ""))
            execution_result.warnings.append(
                f"Ο περιορισμός '{constraint.id}' ({type_value}) δεν μοντελοποιείται από τον solver και αγνοήθηκε. {guidance}"
            )
    validation_issues = state_manager.get_validation_issues(input_data=input_data)
    fatal_issues = [
        issue
        for issue in validation_issues
        if str(getattr(getattr(issue, "severity", None), "value", getattr(issue, "severity", ""))) == "error"
    ]
    relaxable_best_effort_codes = {"section_weekly_slot_overload"}
    blocking_fatal_issues = [
        issue
        for issue in fatal_issues
        if str(getattr(issue, "code", "")) not in relaxable_best_effort_codes
    ]
    if blocking_fatal_issues or (fatal_issues and not allow_best_effort_fallback):
        execution_result.errors.append("Αποτυχία pre-solve validation.")
        execution_result.errors.extend([issue.message for issue in fatal_issues])
        return input_data, execution_result, False
    if fatal_issues:
        execution_result.warnings.append(
            "Ο προέλεγχος βρήκε υπερβάσεις ωρών που δεν χωρούν πλήρως στο πλέγμα. Συνεχίζω με best-effort δημιουργία."
        )
        execution_result.warnings.extend([issue.message for issue in fatal_issues])

    preference_profile = (
        state_manager.preference_memory.replanning_profile
        if preference_kind == "emergency"
        else state_manager.preference_memory.weekly_schedule_profile
    )

    import time
    from src.services.schedule_quality import hard_schedule_errors, schedule_quality, improves_incumbent
    if continuation_job is not None:
        from src.services.solver_continuation import improvement_quality as schedule_quality, improves_quality as improves_incumbent
    search_deadline = time.monotonic() + SchoolScheduler._configured_max_time_seconds(input_data)
    incumbent_valid = bool(input_data.base_schedule.entries()) and not hard_schedule_errors(input_data, input_data.base_schedule)
    incumbent_quality = schedule_quality(input_data, input_data.base_schedule) if incumbent_valid else None

    def solve_data(solver_data: SchoolScheduleInput, budget_fraction=None):
        remaining = search_deadline - time.monotonic()
        if remaining <= 0:
            from src.data_models import SolveResult
            return SolveResult(status="UNKNOWN", feasible=False, candidate_id="ortools",
                               diagnostics=["Το κοινό χρονικό όριο αναζήτησης εξαντλήθηκε."])
        scheduler = SchoolScheduler(
            solver_data,
            max_time_seconds=remaining * (budget_fraction if budget_fraction is not None else ((0.4 if int(input_data.solver_rules.solver_workers) == 1 else 0.85) if incumbent_valid and preference_kind == "weekly" else 1.0)),
            preference_profile=preference_profile,
            replanning_request=replanning_request,
            **({"checkpoint_path": str(continuation_job.path), "random_seed_base": continuation_job.seed}
               if continuation_job is not None else {}),
        )
        return scheduler.solve()

    try:
        solve_result = solve_data(input_data)
    except SolverDependencyError as exc:
        execution_result.errors.append(str(exc))
        return input_data, execution_result, False
    except Exception as exc:
        execution_result.errors.append(f"Αποτυχία solver: {exc}")
        return input_data, execution_result, False

    if continuation_job is not None:
        from src.services.solver_continuation import validated_checkpoint
        checkpoint = validated_checkpoint(continuation_job.path, input_data,
                                          accepted_schedule=state_manager.data.base_schedule)
        if checkpoint is not None and (not solve_result.feasible or
                hard_schedule_errors(input_data, solve_result.schedule) or improves_incumbent(
                    schedule_quality(input_data, solve_result.schedule), schedule_quality(input_data, checkpoint))):
            solve_result = build_solve_result(input_data, checkpoint,
                                             solve_result.diagnostics + ["Διατηρήθηκε η καλύτερη ελεγμένη λύση του checkpoint."],
                                             "FEASIBLE", True, "ortools", preference_profile)

    if incumbent_valid and preference_kind == "weekly":
        from src.services.schedule_local_improvement import improve_schedule_locally
        selected = input_data.base_schedule
        if solve_result.feasible and not hard_schedule_errors(input_data,solve_result.schedule):
            if improves_incumbent(incumbent_quality,schedule_quality(input_data,solve_result.schedule)):
                selected = solve_result.schedule
        local_deadline = time.monotonic() + max(0.0,search_deadline-time.monotonic())*0.7
        selected,local_info = improve_schedule_locally(input_data,selected,local_deadline,incumbent_quality,
            **({'locked_entries':replanning_request.locked_entries} if replanning_request else {}))
        solve_result.diagnostics.append("Validated local moves/swaps: " + str(local_info))
        # Spend remaining search time with the improved schedule as a complete hint.
        if local_info["accepted"] and search_deadline-time.monotonic()>2:
            warmed=input_data.model_copy(deep=True);warmed.base_schedule=selected;warmed.sync_legacy_from_core()
            refinement=solve_data(warmed,budget_fraction=1.0)
            solve_result.diagnostics.extend(refinement.diagnostics)
            if refinement.feasible and not hard_schedule_errors(input_data,refinement.schedule):
                if improves_incumbent(schedule_quality(input_data,selected),schedule_quality(input_data,refinement.schedule)):
                    selected=refinement.schedule
        solve_result.schedule=selected;solve_result.feasible=True;solve_result.status="FEASIBLE"
        from src.solvers.common import compute_schedule_metrics
        solve_result.metrics,solve_result.score_breakdown=compute_schedule_metrics(input_data,selected,[])
        solve_result.sync_legacy_from_core()

    execution_result.warnings.extend(solve_result.diagnostics)
    if not solve_result.feasible:
        best_effort_result = None
        if allow_best_effort_fallback and not incumbent_valid and time.monotonic()<search_deadline and bool(input_data.solver_rules.enforce_assignment_coverage):
            try:
                best_effort_data = input_data.model_copy(deep=True)
                best_effort_data.solver_rules.enforce_assignment_coverage = False
                best_effort_data.base_schedule = WeeklySchedule()
                best_effort_data.sync_legacy_from_core()
                best_effort_data.sync_core_from_legacy()
                best_effort_result = solve_data(best_effort_data)
            except Exception as exc:
                execution_result.warnings.append(f"Αποτυχία best-effort επανυπολογισμού: {exc}")
                best_effort_result = None
        if best_effort_result is not None and best_effort_result.feasible and best_effort_result.schedule.entries():
            execution_result.warnings.append(
                "Η strict δημιουργία δεν έβγαλε πλήρη λύση. Δημιουργήθηκε best-effort πρόγραμμα με soft κάλυψη ωρών, κρατώντας τους υπόλοιπους ενεργούς περιορισμούς."
            )
            execution_result.warnings.extend(best_effort_result.diagnostics)
            for violation in list(best_effort_result.violations or [])[:12]:
                execution_result.warnings.append(str(getattr(violation, "message", "") or ""))
            total_slots = apply_solution_to_input(input_data, best_effort_result, overwrite=True)
            execution_result.applied.append(f"Ολοκληρώθηκε Δημιουργία Προγράμματος best-effort ({total_slots} τοποθετήσεις).")
            return input_data, execution_result, True
        if incumbent_valid:
            execution_result.applied.append("Δεν βρέθηκε καλύτερη λύση εγκαίρως· διατηρήθηκε το προηγούμενο έγκυρο πρόγραμμα.")
            return input_data, execution_result, True
        execution_result.errors.append("Δεν βρέθηκε εφικτή λύση από τον solver.")
        if str(solve_result.status or "").upper() == "INFEASIBLE":
            try:
                from src.services.infeasibility_explainer import explain_infeasibility

                for line in explain_infeasibility(input_data, replanning_request=replanning_request, locked_teacher_ids=locked_teacher_ids):
                    execution_result.errors.append(line)
            except Exception as exc:
                execution_result.warnings.append(f"Η ανάλυση αδυναμίας λύσης δεν ολοκληρώθηκε: {exc}")
        return input_data, execution_result, False

    if preference_kind == "weekly":
        validation_errors = hard_schedule_errors(input_data, solve_result.schedule)
        if replanning_request:
            from collections import Counter
            actual=Counter(e.model_dump_json() for e in solve_result.schedule.entries())
            required=Counter(e.model_dump_json() for e in replanning_request.locked_entries)
            if required-actual:validation_errors.append('Η λύση μετακίνησε κλειδωμένες τοποθετήσεις. Η προηγούμενη κατάσταση διατηρείται.')
        if validation_errors:
            execution_result.errors.extend(validation_errors[:12])
            return input_data, execution_result, False
        if incumbent_valid and not improves_incumbent(incumbent_quality, schedule_quality(input_data, solve_result.schedule)):
            execution_result.applied.append("Διατηρήθηκε το προηγούμενο έγκυρο πρόγραμμα: η νέα λύση δεν βελτιώνει κενά και ημερήσια φορτία χωρίς υποβάθμιση.")
            return input_data, execution_result, True
    total_slots = apply_solution_to_input(input_data, solve_result, overwrite=True)
    execution_result.applied.append(f"Ολοκληρώθηκε Δημιουργία Προγράμματος ({total_slots} τοποθετήσεις).")
    return input_data, execution_result, True


def _preference_fit_for_schedule(
    manager: StateManager,
    input_data: SchoolScheduleInput,
    schedule: WeeklySchedule,
    *,
    preference_kind: str = "weekly",
    candidate_id: str = "pending_weekly_schedule",
    replanning_request: Optional[ReplanningRequest] = None,
) -> list[str]:
    try:
        preference_profile = (
            manager.preference_memory.replanning_profile
            if preference_kind == "emergency"
            else manager.preference_memory.weekly_schedule_profile
        )
        solve_result = build_solve_result(
            input_data=input_data,
            schedule=schedule,
            diagnostics=[],
            status="PENDING",
            feasible=True,
            candidate_id=candidate_id,
            preference_profile=preference_profile,
            replanning_request=replanning_request,
        )
        return explain_preference_fit(
            solve_result.metrics,
            solve_result.score_breakdown,
            preference_profile,
        )
    except Exception as exc:
        return [f"Preference fit unavailable: {exc}"]


def apply_intent_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
    save: bool = True,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        raw_intent = parsed.get("intent", parsed) if isinstance(parsed, dict) else parsed
        intent = AssistantIntent.model_validate(raw_intent)
    except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο AssistantIntent JSON: {exc}"])

    updated_data, execution_result = execute_assistant_intent(manager.data, intent)
    schedule_generated = False
    assignment_audit = None
    if execution_result.trigger_generate_schedule and not execution_result.errors:
        from src.services.solver_continuation import workflow_state
        if workflow_state(updated_data)["has_valid_schedule"]:
            return _result_payload(status="needs_attention", state_manager=manager,
                                   extra={"schedule_generated": False,
                                          "message": "Υπάρχει έγκυρο πρόγραμμα. Χρησιμοποίησε τη Βελτίωση."})
        assignment_audit = build_assignment_audit(updated_data)
        execution_result.warnings.extend(list(assignment_audit.get("messages", []) or []))
        updated_data, execution_result, schedule_generated = _run_solver(
            manager,
            updated_data,
            execution_result,
            allow_best_effort_fallback=False,
        )

    data_changed = bool(intent.actions) and not execution_result.errors
    saved = False
    if save and (data_changed or schedule_generated) and not execution_result.errors:
        manager.save_data(updated_data)
        if schedule_generated:
            _archive_base_schedule_safely(
                manager.data,
                "accepted_base_schedule",
                "Αποδοχή κανονικού",
                schedule=manager.data.base_schedule,
            )
        saved = True

    status = "ok" if not execution_result.errors and not execution_result.needs_clarification else "needs_attention"
    return _result_payload(
        status=status,
        state_manager=manager,
        input_data=updated_data if saved or not execution_result.errors else manager.data,
        saved=saved,
        applied=execution_result.applied,
        warnings=execution_result.warnings,
        errors=execution_result.errors,
        extra={
            "needs_clarification": execution_result.needs_clarification,
            "clarification_question": execution_result.clarification_question,
            "schedule_generated": schedule_generated,
            "assignment_audit": assignment_audit,
        },
    )


def _assistant_message_from_result(intent: AssistantIntent, result_payload: dict[str, Any]) -> str:
    lines: list[str] = []
    assistant_text = str(intent.assistant_text or "").strip()
    if assistant_text:
        lines.append(assistant_text)
    if result_payload.get("needs_clarification"):
        question = str(result_payload.get("clarification_question") or "").strip()
        lines.append(question or "Χρειάζομαι διευκρίνιση για να συνεχίσω.")
    for label, key in (("Έγινε", "applied"), ("Προειδοποίηση", "warnings"), ("Σφάλμα", "errors")):
        for item in list(result_payload.get(key) or []):
            lines.append(f"{label}: {item}")
    if result_payload.get("saved"):
        lines.append("Οι αλλαγές αποθηκεύτηκαν.")
    return "\n".join(line for line in lines if line).strip() or "Ολοκληρώθηκε η επεξεργασία του αιτήματος."


def _assistant_action_type_label(action_type: ActionType | str) -> str:
    labels = {
        ActionType.CREATE_TEACHER: "Δημιουργία καθηγητή",
        ActionType.UPDATE_TEACHER: "Ενημέρωση καθηγητή",
        ActionType.DELETE_TEACHER: "Διαγραφή καθηγητή",
        ActionType.CREATE_SUBJECT: "Δημιουργία μαθήματος",
        ActionType.UPDATE_SUBJECT: "Ενημέρωση μαθήματος",
        ActionType.DELETE_SUBJECT: "Διαγραφή μαθήματος",
        ActionType.CREATE_SECTION: "Δημιουργία τμήματος",
        ActionType.UPDATE_SECTION: "Ενημέρωση τμήματος",
        ActionType.DELETE_SECTION: "Διαγραφή τμήματος",
        ActionType.CREATE_ASSIGNMENT: "Δημιουργία ανάθεσης",
        ActionType.UPDATE_ASSIGNMENT: "Ενημέρωση ανάθεσης",
        ActionType.DELETE_ASSIGNMENT: "Διαγραφή ανάθεσης",
        ActionType.CREATE_CONSTRAINT: "Δημιουργία περιορισμού",
        ActionType.DELETE_CONSTRAINT: "Διαγραφή περιορισμού",
        ActionType.CREATE_ROOM: "Δημιουργία αίθουσας",
        ActionType.UPDATE_ROOM: "Ενημέρωση αίθουσας",
        ActionType.DELETE_ROOM: "Διαγραφή αίθουσας",
        ActionType.UPDATE_SCHOOL_CONFIG: "Ενημέρωση στοιχείων σχολείου",
        ActionType.UPDATE_SOLVER_RULES: "Ενημέρωση κανόνων solver",
        ActionType.GENERATE_SCHEDULE: "Δημιουργία προγράμματος",
    }
    return labels.get(action_type, str(action_type))


def _assistant_summarize_proposed_actions(intent: AssistantIntent, preview_applied: list[str]) -> list[str]:
    if preview_applied:
        return list(preview_applied)
    return [_assistant_action_type_label(action.action_type) for action in intent.actions]


def _assistant_confirmation_message(
    intent: AssistantIntent,
    proposed_actions: list[str],
    validation_counts: dict[str, int],
) -> str:
    parts: list[str] = ["### Πρόταση πριν την εκτέλεση"]
    parts.append((intent.assistant_text or "").strip() or "Κατάλαβα το αίτημα αλλαγών και ετοίμασα τα βήματα.")
    parts.append("Δεν έχει εφαρμοστεί ακόμη καμία αλλαγή. Θα γίνει μόνο αν απαντήσεις `Ναι`.")
    if proposed_actions:
        action_lines = "\n".join(f"- {action}" for action in proposed_actions)
        parts.append(f"### Τι θα κάνω αν πεις Ναι\n{action_lines}")
    else:
        parts.append("### Τι θα κάνω αν πεις Ναι\n- Δεν βρέθηκαν αλλαγές.")

    errors = int(validation_counts.get("error", 0) or 0)
    warnings = int(validation_counts.get("warning", 0) or 0)
    if errors or warnings:
        parts.append(f"### Έλεγχος δεδομένων μετά την προτεινόμενη αλλαγή\n- Κρίσιμα: {errors}\n- Προειδοποιήσεις: {warnings}")
    parts.append("Να προχωρήσω; Απάντησε με Ναι ή Όχι.")
    return "\n\n".join(part for part in parts if part)


def _parse_assistant_intent(
    manager: StateManager,
    *,
    prompt: str,
    state_data: SchoolScheduleInput,
    history: Optional[list[dict[str, str]]] = None,
) -> tuple[Optional[AssistantIntent], Optional[dict[str, Any]]]:
    from src.nlp_engine import CodexAssistantNLP

    try:
        return CodexAssistantNLP().parse_intent(
            user_text=prompt, history=history or [], state_data=state_data,
        ), None
    except Exception as exc:
        return None, _result_payload(
            status="needs_attention", state_manager=manager,
            extra={"handled": True, "provider": "codex_sdk_auth0", "message": str(exc)},
        )


def assistant_local_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("assistant payload must be a JSON object")
        prompt = str(parsed.get("prompt") or "").strip()
        raw_confirm_intent = parsed.get("confirm_intent")
        if not prompt and raw_confirm_intent is None:
            raise ValueError("missing prompt")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο assistant payload: {exc}"], extra={"handled": True})

    if raw_confirm_intent is not None:
        try:
            intent = AssistantIntent.model_validate(raw_confirm_intent)
        except (ValidationError, TypeError, ValueError) as exc:
            return _result_payload(
                status="error",
                state_manager=manager,
                errors=[f"Μη έγκυρο pending AssistantIntent JSON: {exc}"],
                extra={"handled": True},
            )
        result = apply_intent_payload(intent.model_dump(mode="json"), state_manager=manager)
        result["handled"] = True
        result["message"] = _assistant_message_from_result(intent, result)
        return result

    info_response = answer_data_query(prompt, manager)
    if info_response is not None:
        return _result_payload(
            status="ok",
            state_manager=manager,
            extra={"handled": True, "message": info_response},
        )

    try:
        from src.services.assistant_command_router import route_assistant_command

        routed = route_assistant_command(prompt, manager, run_control_command)
    except Exception:
        # Σφάλμα router δεν πρέπει να ρίχνει το chat· συνεχίζουμε στο intent parsing.
        routed = None
    if routed is not None:
        manager.data = manager.load_data()
        return _result_payload(
            status=routed.status,
            state_manager=manager,
            saved=routed.saved,
            extra={
                "handled": True,
                "message": routed.message,
                "needs_clarification": routed.needs_clarification,
            },
        )

    intent = build_split_language_sections_intent(prompt, manager.data)
    if intent is None:
        intent = build_deterministic_intent(prompt, manager.data)

    if intent is None:
        return _result_payload(
            status="needs_attention", state_manager=manager,
            extra={"handled": False, "message": "Χρησιμοποίησε τον βοηθό OpenAI/Codex για αυτό το αίτημα."},
        )

    if not intent.actions:
        message = intent.clarification_question or intent.assistant_text or "Χρειάζομαι διευκρίνιση για να συνεχίσω."
        return _result_payload(
            status="needs_attention" if intent.needs_clarification else "ok",
            state_manager=manager,
            extra={
                "handled": True,
                "message": message,
                "needs_clarification": intent.needs_clarification,
                "clarification_question": intent.clarification_question,
            },
        )

    preview_actions = bool(parsed.get("preview_actions") or parsed.get("require_confirmation"))
    if preview_actions:
        preview_data, preview_result = execute_assistant_intent(manager.data, intent)
        if preview_result.needs_clarification:
            message = preview_result.clarification_question or intent.clarification_question or "Χρειάζομαι διευκρίνιση για να συνεχίσω."
            return _result_payload(
                status="needs_attention",
                state_manager=manager,
                input_data=preview_data,
                warnings=preview_result.warnings,
                errors=preview_result.errors,
                extra={
                    "handled": True,
                    "message": message,
                    "needs_clarification": True,
                    "clarification_question": message,
                },
            )

        if preview_result.errors:
            message_parts = ["Δεν μπόρεσα να ετοιμάσω ασφαλή πρόταση αλλαγών."]
            message_parts.extend(f"Σφάλμα: {error}" for error in preview_result.errors)
            return _result_payload(
                status="needs_attention",
                state_manager=manager,
                input_data=preview_data,
                warnings=preview_result.warnings,
                errors=preview_result.errors,
                extra={"handled": True, "message": "\n".join(message_parts)},
            )

        proposed_actions = _assistant_summarize_proposed_actions(intent, preview_result.applied)
        validation_counts = _safe_issue_counts(manager, input_data=preview_data)
        return _result_payload(
            status="needs_confirmation",
            state_manager=manager,
            input_data=preview_data,
            applied=preview_result.applied,
            warnings=preview_result.warnings,
            extra={
                "handled": True,
                "needs_confirmation": True,
                "message": _assistant_confirmation_message(intent, proposed_actions, validation_counts),
                "pending_intent": intent.model_dump(mode="json"),
                "proposed_actions": proposed_actions,
            },
        )

    result = apply_intent_payload(intent.model_dump(mode="json"), state_manager=manager)
    message = _assistant_message_from_result(intent, result)
    result["handled"] = True
    result["message"] = message
    return result


def parse_constraints_rules_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("constraints/rules payload must be a JSON object")
        prompt = str(parsed.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("missing prompt")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο constraints/rules payload: {exc}"])

    intent, local_error = _parse_assistant_intent(
        manager,
        prompt=prompt,
        state_data=manager.data,
    )
    if local_error is not None:
        return local_error
    if intent is None or not intent.actions:
        return _result_payload(
            status="needs_attention",
            state_manager=manager,
            extra={
                "handled": True,
                "message": "Ο βοηθός δεν επέστρεψε εφαρμόσιμες αλλαγές περιορισμών/κανόνων.",
            },
        )

    updated_data, execution_result = execute_assistant_intent(manager.data, intent)
    if execution_result.needs_clarification or execution_result.errors:
        return _result_payload(
            status="needs_attention",
            state_manager=manager,
            input_data=updated_data,
            applied=execution_result.applied,
            warnings=execution_result.warnings,
            errors=execution_result.errors,
            extra={
                "handled": True,
                "needs_clarification": execution_result.needs_clarification,
                "clarification_question": execution_result.clarification_question,
                "message": execution_result.clarification_question or "Δεν μπόρεσα να εφαρμόσω καθαρά τις αλλαγές από τον βοηθό.",
            },
        )

    manager.save_data(updated_data)
    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=updated_data,
        saved=True,
        applied=execution_result.applied,
        warnings=execution_result.warnings,
        extra={
            "handled": True,
            "message": _assistant_message_from_result(intent, {"applied": execution_result.applied, "warnings": execution_result.warnings, "saved": True}),
        },
    )


def generate_schedule(*, state_manager: Optional[StateManager] = None, save: bool = True) -> dict[str, Any]:
    manager = state_manager or StateManager()
    from src.services.solver_continuation import WeeklySearchJob, workflow_state
    availability = workflow_state(manager.data)
    if availability["has_valid_schedule"]:
        return _result_payload(status="needs_attention", state_manager=manager,
                               extra={"schedule_generated": False, "schedule_workflow": availability,
                                      "message": "Υπάρχει έγκυρο πρόγραμμα. Χρησιμοποίησε τη Βελτίωση για να συνεχίσεις."})
    candidate_data = manager.data.model_copy(deep=True)
    candidate_data.sync_legacy_from_core()
    candidate_data.sync_core_from_legacy()
    assignment_audit = build_assignment_audit(candidate_data)
    job = WeeklySearchJob(manager, candidate_data)
    updated_data, execution_result, schedule_generated = _run_solver(
        manager,
        candidate_data,
        ActionExecutionResult(
            applied=["Ζητήθηκε δημιουργία προγράμματος."],
            warnings=list(assignment_audit.get("messages", []) or []),
        ),
        allow_best_effort_fallback=False,
        continuation_job=job,
    )
    continuation = job.finish(updated_data, "completed" if schedule_generated and not execution_result.errors else "failed")
    saved = False
    if save and schedule_generated and not execution_result.errors:
        from src.services.schedule_persistence import replace_active_schedule
        from src.services.school_data_store import SchoolDataError
        try:
            replace_active_schedule(manager, updated_data)
        except (OSError, ValueError, SchoolDataError) as exc:
            return _result_payload(status="error", state_manager=manager, saved=False,
                                   errors=[str(exc)], extra={"schedule_generated": True,
                                   "baseline_preserved": True})
        _archive_base_schedule_safely(
            manager.data,
            "accepted_base_schedule",
            "Αποδοχή κανονικού",
            schedule=manager.data.base_schedule,
        )
        saved = True
    return _result_payload(
        status="ok" if schedule_generated and not execution_result.errors else "needs_attention",
        state_manager=manager,
        input_data=updated_data if saved or schedule_generated else manager.data,
        saved=saved,
        applied=execution_result.applied,
        warnings=execution_result.warnings,
        errors=execution_result.errors,
        extra={
            "schedule_generated": schedule_generated,
            "assignment_audit": assignment_audit,
            "generation_mode": "strict_incumbent_preserved",
            "continuation": continuation,
            "schedule_workflow": workflow_state(manager.data),
        },
    )


def generate_schedule_candidate(*, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    from src.services.solver_continuation import WeeklySearchJob, workflow_state
    availability = workflow_state(manager.data)
    if availability["has_valid_schedule"]:
        return _result_payload(status="needs_attention", state_manager=manager,
                               extra={"schedule_generated": False, "schedule_workflow": availability,
                                      "message": "Υπάρχει έγκυρο πρόγραμμα. Χρησιμοποίησε τη Βελτίωση για νέα πρόταση."})
    candidate_data = manager.data.model_copy(deep=True)
    candidate_data.sync_legacy_from_core()
    candidate_data.sync_core_from_legacy()
    assignment_audit = build_assignment_audit(candidate_data)
    job = WeeklySearchJob(manager, candidate_data)
    updated_data, execution_result, schedule_generated = _run_solver(
        manager,
        candidate_data,
        ActionExecutionResult(
            applied=["Δημιουργήθηκε πρόταση κανονικού προγράμματος."],
            warnings=list(assignment_audit.get("messages", []) or []),
        ),
        allow_best_effort_fallback=False,
        continuation_job=job,
    )
    continuation = job.finish(updated_data, "completed" if schedule_generated and not execution_result.errors else "failed")
    preference_fit = (
        _preference_fit_for_schedule(
            manager,
            updated_data,
            updated_data.base_schedule,
            preference_kind="weekly",
            candidate_id="pending_weekly_schedule",
        )
        if schedule_generated
        else []
    )
    if schedule_generated and not execution_result.errors:
        _archive_base_schedule_safely(
            updated_data,
            "generated_base_candidate",
            "Δημιουργία πρότασης κανονικού",
            schedule=updated_data.base_schedule,
        )
    return _result_payload(
        status="ok" if schedule_generated and not execution_result.errors else "needs_attention",
        state_manager=manager,
        input_data=updated_data if schedule_generated else manager.data,
        saved=False,
        applied=execution_result.applied,
        warnings=execution_result.warnings,
        errors=execution_result.errors,
        extra={
            "schedule_generated": schedule_generated,
            "base_schedule": _model_json(updated_data.base_schedule) if schedule_generated else None,
            "candidate_data": _model_json(updated_data) if schedule_generated else None,
            "preference_fit": preference_fit,
            "assignment_audit": assignment_audit,
            "generation_mode": "strict_incumbent_preserved",
            "continuation": continuation,
            "schedule_workflow": workflow_state(manager.data),
        },
    )


def accept_schedule_candidate_payload(payload: str | dict[str, Any], *, state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    from src.services.schedule_quality import normalize_schedule_payload, hard_schedule_errors
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("candidate payload must be a JSON object")
        if not parsed.get('base_schedule') and isinstance(parsed.get('candidate'),dict):parsed=parsed['candidate']
        if parsed.get('locked_teacher_ids'):
            from src.services.constraint_weight_recommendations import origin_digest
            if parsed.get('origin_digest')!=origin_digest(manager.data):raise ValueError('Τα δεδομένα άλλαξαν μετά το κλείδωμα. Δημιούργησε νέα πρόταση.')
        raw_candidate_data = parsed.get("candidate_data") or parsed.get("input_data")
        candidate_data = SchoolScheduleInput.model_validate(raw_candidate_data) if raw_candidate_data else None
        raw_schedule = parsed.get("base_schedule")
        if not raw_schedule and candidate_data is None:
            raise ValueError("base_schedule is required")
        candidate_schedule = normalize_schedule_payload(candidate_data or manager.data, raw_schedule) if raw_schedule else candidate_data.base_schedule
    except (json.JSONDecodeError, TypeError, ValueError, ValidationError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο candidate schedule: {exc}"])

    data = manager.data.model_copy(deep=True)
    if candidate_data is not None:
        from src.services.timetable_improvement import validate_proposal_origin
        try:
            improvement = validate_proposal_origin(raw_candidate_data, candidate_data, manager.data,
                                                  proposed_schedule=candidate_schedule)
        except ValueError as exc:
            return _result_payload(status="error", state_manager=manager, errors=[str(exc)])
        # Preserve edits made after preview. Never overwrite current records/settings
        # with an old candidate snapshot. Explicit new constraints remain reviewable.
        for key in ("school_name","school_type","schedule_frame","teachers","subjects","sections","rooms","teaching_requirements","solver_rules"):
            if key == "solver_rules" and improvement:
                continue
            if getattr(candidate_data,key)!=getattr(manager.data,key):
                return _result_payload(status="error",state_manager=manager,
                    errors=["Τα στοιχεία άλλαξαν μετά την πρόταση. Δημιούργησε νέα προεπισκόπηση· δεν αποθηκεύτηκε αλλαγή."])
        proposed={c.id:c for c in candidate_data.constraints}
        if any(proposed.get(c.id)!=c for c in manager.data.constraints):
            return _result_payload(status="error",state_manager=manager,
                errors=["Οι περιορισμοί άλλαξαν μετά την πρόταση. Το τρέχον πρόγραμμα διατηρείται."])
        data.constraints = list(candidate_data.constraints)
        if improvement:
            data.solver_rules = candidate_data.solver_rules.model_copy(deep=True)
            data.teacher_workload_targets = [
                target.model_copy(deep=True) for target in candidate_data.teacher_workload_targets
            ]
    data.base_schedule = candidate_schedule
    data.sync_legacy_from_core()
    validation_errors=hard_schedule_errors(data,data.base_schedule)
    if parsed.get('locked_teacher_ids'):
        from src.services.teacher_schedule_locks import locked_teacher_entries,lock_errors
        reference=WeeklySchedule.model_validate(parsed.get('lock_reference_schedule') or manager.data.base_schedule.model_dump(mode='json'))
        try:
            locked_teacher_entries(data,reference,parsed['locked_teacher_ids'])
            validation_errors+=lock_errors(reference,data.base_schedule,parsed['locked_teacher_ids'])
        except ValueError as exc:validation_errors.append(str(exc))
    if validation_errors:
        return _result_payload(status="error",state_manager=manager,
            errors=["Μη έγκυρη αλλαγή· διατηρήθηκε το προηγούμενο πρόγραμμα."]+validation_errors[:12])
    from src.services.schedule_persistence import replace_active_schedule
    from src.services.school_data_store import SchoolDataError
    try:
        previous_archive = replace_active_schedule(manager, data)
    except (OSError, ValueError, SchoolDataError) as exc:
        return _result_payload(status="error", state_manager=manager, saved=False,
                               errors=[str(exc)], extra={"baseline_preserved": True})
    _archive_base_schedule_safely(
        manager.data,
        "accepted_base_schedule",
        "Αποδοχή κανονικού",
        schedule=manager.data.base_schedule,
    )
    return _result_payload(
        status="ok",
        state_manager=manager,
        saved=True,
        applied=[f"Η πρόταση κανονικού προγράμματος αποθηκεύτηκε ({_schedule_entry_count(data)} τοποθετήσεις)."],
        extra={"schedule_activated": True,
               "previous_schedule_archive": str(previous_archive.path) if previous_archive else None,
               "message": "Το νέο πρόγραμμα είναι ενεργό. Το προηγούμενο διατηρήθηκε στο ιστορικό."
               if previous_archive else "Το πρόγραμμα αποθηκεύτηκε και είναι ενεργό."},
    )


def refine_schedule_candidate_payload(payload, *, state_manager=None):
    from src.services.timetable_improvement import refine_improvement_candidate
    return refine_improvement_candidate(payload, state_manager or StateManager())


def optimize_schedule_candidate_payload(payload, *, state_manager=None):
    from src.services.timetable_improvement import improve_schedule_candidate
    return improve_schedule_candidate(payload, state_manager or StateManager())


def update_settings_payload(
    payload: str | dict[str, Any],
    *,
    state_manager: Optional[StateManager] = None,
    save: bool = True,
) -> dict[str, Any]:
    manager = state_manager or StateManager()
    try:
        parsed = _parse_json_payload(payload)
        if not isinstance(parsed, dict):
            raise ValueError("settings payload must be a JSON object")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        return _result_payload(status="error", state_manager=manager, errors=[f"Μη έγκυρο settings JSON: {exc}"])

    data = manager.data.model_copy(deep=True)
    applied: list[str] = []
    errors: list[str] = []

    if "assistant_settings" in parsed:
        try:
            data.assistant_settings = AssistantSettings.model_validate(parsed["assistant_settings"])
            applied.append("Ενημερώθηκαν οι ρυθμίσεις AI Assistant.")
        except ValidationError as exc:
            errors.append(f"Μη έγκυρες ρυθμίσεις AI Assistant: {exc}")

    if "wordpress_publish" in parsed:
        errors.append("Αυτή η σύνδεση έχει αφαιρεθεί από την εφαρμογή.")

    if errors:
        return _result_payload(status="error", state_manager=manager, errors=errors)

    saved = False
    if save and applied:
        manager.save_data(data)
        saved = True

    return _result_payload(
        status="ok",
        state_manager=manager,
        input_data=data if applied else manager.data,
        saved=saved,
        applied=applied,
    )


def sync_app_database_payload(state_manager: Optional[StateManager] = None) -> dict[str, Any]:
    manager = state_manager or StateManager()
    result = manager.sync_app_database()
    if not result:
        return _result_payload(
            status="error",
            state_manager=manager,
            errors=["Δεν μπόρεσα να συγχρονίσω την τοπική app database."],
        )
    return _result_payload(
        status="ok",
        state_manager=manager,
        applied=["Συγχρονίστηκε η τοπική app database."],
        extra={"database": result},
    )


def run_control_command(command: str, payload: str = "") -> dict[str, Any]:
    normalized = str(command or "").strip().lower()
    if normalized in ("school-type", "gel-groups", "gel-plans"):
        from src.services.gel_groups import control
        return control(normalized, payload, StateManager())
    if normalized == "preview-fet":
        return import_fet_payload(payload, preview=True)
    if normalized in ("detect-fet", "compare-fet", "accept-fet-comparison"):
        from src.services.fet_comparison import control_fet
        return control_fet(normalized, json.loads(payload or "{}"))
    bulk_savers = {
        "bulk-save-teachers": bulk_save_teachers_payload,
        "bulk-save-subjects": bulk_save_subjects_payload,
        "bulk-save-sections": bulk_save_sections_payload,
        "bulk-save-assignments": bulk_save_assignments_payload,
        "bulk-save-rooms": bulk_save_rooms_payload,
    }
    if normalized in bulk_savers:
        parsed = _parse_json_payload(payload)
        manager = StateManager()
        expected = parsed.get("expected_revision") if isinstance(parsed, dict) else None
        if expected is not None and expected != manager._data_revision:
            return _result_payload(status="error", state_manager=manager, saved=False,
                errors=["Τα δεδομένα άλλαξαν από τότε που φορτώθηκε η φόρμα. Επαναφορτώστε την πριν αποθηκεύσετε."])
        # The same captured manager performs the update; its atomic save also
        # rejects a concurrent writer between this check and the final commit.
        return bulk_savers[normalized](parsed, state_manager=manager)
    if normalized == "import-asc-xml":
        from src.services.asc_xml_import import xml_import_payload
        return xml_import_payload(payload)
    if normalized == "export-asc-xml":
        from src.services.asc_xml_export import xml_export_payload
        return xml_export_payload(payload)
    if normalized == "compare-schedules":
        from src.services.schedule_comparison import comparison_payload
        return comparison_payload(payload)
    if normalized in {"recommend-constraint-weights", "apply-constraint-weight-recommendations"}:
        from src.services.constraint_weight_recommendations import recommendation_payload, apply_recommendation_payload
        return (recommendation_payload(payload) if normalized == "recommend-constraint-weights" else apply_recommendation_payload(payload))
    if normalized == "improve-unlocked-teachers":
        from src.services.teacher_schedule_locks import improve_unlocked_payload
        return improve_unlocked_payload(payload)
    if normalized in {"commit-school-data", "school-recovery-status", "restore-school-backup"}:
        from src.services.school_data_store import run_storage_command
        return run_storage_command(normalized, payload)
    if normalized in {"inspect-school", "preview-intent", "load-agent-skill"}:
        from src.services.timetable_agent_tools import run_agent_tool
        return run_agent_tool(normalized, payload)
    if normalized == "editor-schedule":
        from src.services.schedule_editor_workflow import editor_schedule_payload
        return editor_schedule_payload(payload)
    if normalized == "editor-optimize":
        from src.services.schedule_editor_optimizer import optimize_editor_payload
        return optimize_editor_payload(payload)
    if normalized == "schema":
        return control_schema()
    if normalized == "status":
        return control_status()
    if normalized == "schedule-workflow":
        from src.services.solver_continuation import workflow_state
        from src.state_manager import DATA_FILE
        from src.services.schedule_report import report_input_manager
        from src.services.school_data_store import SchoolDataError
        try:
            return workflow_state(report_input_manager(DATA_FILE).data)
        except (OSError, ValueError, SchoolDataError):
            return dict(status="error", saved=False,
                        errors=["Δεν ήταν δυνατή η ασφαλής ανάγνωση του αποθηκευμένου προγράμματος."])
    if normalized == "fet-capabilities":
        from src.solvers.fet_capabilities import fet_capabilities
        values = json.loads(payload or '{}')
        manager = StateManager()
        return {'status': 'ok', 'saved': False, **fet_capabilities(manager.data, executable=values.get('executable'))}
    if normalized == "sync-app-database":
        return sync_app_database_payload()
    if normalized == "apply-intent":
        return apply_intent_payload(payload)
    if normalized == "generate-schedule":
        return generate_schedule()
    if normalized == "generate-schedule-candidate":
        return generate_schedule_candidate()
    if normalized == "accept-schedule-candidate":
        return accept_schedule_candidate_payload(payload)
    if normalized == "refine-schedule-candidate":
        return refine_schedule_candidate_payload(payload)
    if normalized == "last-improvement-result":
        from src.services.improvement_report import last_improvement_result_payload
        return last_improvement_result_payload()
    if normalized == "activate-improvement-checkpoint":
        from src.services.timetable_improvement import activate_improvement_checkpoint
        return activate_improvement_checkpoint(StateManager())
    if normalized == "optimize-schedule-candidate":
        from src.services.timetable_improvement import improve_schedule_candidate
        return improve_schedule_candidate(payload, StateManager())
    if normalized == "bulk-save-duty-posts":
        return bulk_save_duty_posts_payload(payload)
    if normalized == "generate-duties":
        return generate_duties_payload(payload)
    if normalized == "set-duty-assignment":
        return set_duty_assignment_payload(payload)
    if normalized == "clear-duties":
        return clear_duties_payload(payload)
    if normalized == "set-duty-exclusions":
        return set_duty_exclusions_payload(payload)
    if normalized == "duty-summary":
        return duty_summary_payload(payload)
    if normalized == "set-teacher-gap-rule":
        return set_teacher_gap_rule_payload(payload)
    if normalized == "assignment-audit":
        return assignment_audit_payload(state_manager=None)
    if normalized == "constraints-coverage-report":
        from src.services.constraints_coverage_report import constraints_coverage_report_payload
        return constraints_coverage_report_payload(payload)
    if normalized == "schedule-report":
        return schedule_report_payload(payload)
    if normalized == "set-constraint-weight":
        return set_constraint_weight_payload(payload)
    if normalized == "update-settings":
        return update_settings_payload(payload)
    if normalized == "export-constraints-report":
        from src.services.constraint_report_excel import export_constraint_report_payload
        return export_constraint_report_payload(payload)
    if normalized == "export-teacher-report":
        from src.services.teacher_report_excel import export_teacher_report_payload
        return export_teacher_report_payload(payload)
    if normalized == "export-excel":
        return export_excel_payload(payload)
    if normalized == "import-excel":
        return import_excel_payload(payload)
    if normalized == "edit-record":
        from src.services.record_editing import edit_record
        return edit_record(payload)
    if normalized == "pupil-memberships":
        from src.services.pupil_membership_editor import pupil_memberships
        return pupil_memberships(payload)
    if normalized == "bulk-save-teachers":
        return bulk_save_teachers_payload(payload)
    if normalized == "bulk-save-subjects":
        return bulk_save_subjects_payload(payload)
    if normalized == "bulk-save-sections":
        return bulk_save_sections_payload(payload)
    if normalized == "bulk-save-assignments":
        return bulk_save_assignments_payload(payload)
    if normalized == "bulk-save-rooms":
        return bulk_save_rooms_payload(payload)
    if normalized == "bulk-save-constraints":
        return bulk_save_constraints_payload(payload)
    if normalized == "move-schedule-entry":
        return move_schedule_entry_payload(payload)
    if normalized == "reoptimize-around-moves":
        return reoptimize_around_moves_payload(payload)
    if normalized == "validation-report":
        return validation_report()
    if normalized == "constraint-compliance":
        return constraint_compliance_report()
    if normalized == "preference-memory":
        return preference_memory_status()
    if normalized == "clear-schedule":
        return clear_schedule_payload(payload)
    if normalized == "list-schedule-archives":
        return list_schedule_archives_payload(payload)
    if normalized == "export-schedule-archive":
        from src.services.schedule_archive_export import export_schedule_archive_payload
        return export_schedule_archive_payload(payload)
    if normalized == "restore-schedule-archive":
        return restore_schedule_archive_payload(payload)
    if normalized == "delete-schedule-archive":
        return delete_schedule_archive_payload(payload)
    if normalized == "generate-emergency-schedule":
        return generate_emergency_schedule_payload(payload)
    if normalized == "prepare-emergency-request":
        from src.services.emergency_request import prepare_emergency_request
        return prepare_emergency_request(StateManager().data, json.loads(payload) if isinstance(payload, str) else payload)
    if normalized == "generate-emergency-schedule-candidate":
        return generate_emergency_schedule_payload(payload, save=False)
    if normalized == "accept-emergency-schedule-candidate":
        return accept_emergency_schedule_candidate_payload(payload)
    if normalized == "refine-emergency-schedule-candidate":
        return refine_emergency_schedule_candidate_payload(payload)
    if normalized == "delete-emergency-plan":
        return delete_emergency_plan_payload(payload)
    if normalized == "export-public-html":
        return export_public_html_payload(payload)
    if normalized == "export-ics":
        return export_ics_payload(payload)
    if normalized == "export-fet":
        return export_fet_payload(payload)
    if normalized == "import-fet":
        return import_fet_payload(payload)
    if normalized == "seed-defaults":
        return seed_defaults_payload(payload)
    if normalized == "record-schedule-review":
        return record_schedule_review_payload(payload)
    if normalized == "schedule-preference-fit":
        return schedule_preference_fit_payload(payload)
    if normalized == "assistant-local":
        return assistant_local_payload(payload)
    if normalized == "parse-constraints-rules":
        return parse_constraints_rules_payload(payload)
    if normalized == "build-general-sections":
        return build_general_sections_payload(payload)
    if normalized == "build-teaching-groups":
        return build_teaching_groups_payload(payload)
    if normalized == "convert-legacy-language-sections":
        return convert_legacy_language_sections_payload(payload)
    if normalized == "curriculum-coverage":
        return curriculum_coverage_payload(payload)
    if normalized == "subject-curriculum":
        return subject_curriculum_payload(payload)
    if normalized in {"external-import-preview", "external-import-apply"}:
        from src.services.external_import_service import external_import_command
        return external_import_command(normalized, payload)
    from src.services.external_school_service import COMMANDS as external_commands, external_school_command
    if normalized in external_commands:
        return external_school_command(normalized, payload)
    if normalized == "set-availability-grid":
        return set_availability_grid_payload(payload)
    return {"status": "error", "errors": [f"Unknown Timetable agent control command: {command}"]}
