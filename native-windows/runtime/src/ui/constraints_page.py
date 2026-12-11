import html
import uuid
from collections import defaultdict
from typing import Any, Optional

import pandas as pd
import streamlit as st

from src.data_models import (
    ConstraintType,
    Day,
    RoomConstraint,
    SectionConstraint,
    SubjectConstraint,
    TeacherConstraint,
    TimeSlot,
)
from src.services.period_times import export_period_label, period_time_range
from src.state_manager import StateManager


STATUS_ALLOWED = "✓ Επιτρέπεται"
STATUS_CONDITIONAL = "? Υπό όρους"
STATUS_BLOCKED = "✕ Απαγορεύεται"
STATUS_OPTIONS = [STATUS_ALLOWED, STATUS_CONDITIONAL, STATUS_BLOCKED]
STATUS_CLASS = {
    STATUS_ALLOWED: "allowed",
    STATUS_CONDITIONAL: "conditional",
    STATUS_BLOCKED: "blocked",
}
STATUS_SYMBOL = {
    STATUS_ALLOWED: "✓",
    STATUS_CONDITIONAL: "?",
    STATUS_BLOCKED: "✕",
}
STATUS_WEIGHT = {
    STATUS_ALLOWED: 0,
    STATUS_CONDITIONAL: 1,
    STATUS_BLOCKED: 2,
}

SCOPE_LABELS = {
    "teacher": "Εκπαιδευτικός",
    "subject": "Μάθημα",
    "section": "Τμήμα",
    "room": "Αίθουσα",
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

CONSTRAINT_TYPE_BY_SCOPE = {
    "teacher": ConstraintType.UNAVAILABLE,
    "subject": ConstraintType.SUBJECT_UNAVAILABLE,
    "section": ConstraintType.SECTION_UNAVAILABLE,
    "room": ConstraintType.ROOM_UNAVAILABLE,
}

CONSTRAINT_CLASS_BY_SCOPE = {
    "teacher": TeacherConstraint,
    "subject": SubjectConstraint,
    "section": SectionConstraint,
    "room": RoomConstraint,
}

TARGET_FIELD_BY_SCOPE = {
    "teacher": "teacher_id",
    "subject": "subject_id",
    "section": "section_id",
    "room": "room_id",
}

DAY_LABELS = {
    Day.MONDAY.value: "Δευτέρα",
    Day.TUESDAY.value: "Τρίτη",
    Day.WEDNESDAY.value: "Τετάρτη",
    Day.THURSDAY.value: "Πέμπτη",
    Day.FRIDAY.value: "Παρασκευή",
}


def _day_values(state_manager: StateManager) -> list[str]:
    days = list(getattr(state_manager.data.schedule_frame, "days", []) or [])
    if not days:
        days = [Day(value) for value in Day.list()]
    return [day.value if hasattr(day, "value") else str(day) for day in days]


def _period_values(state_manager: StateManager) -> list[int]:
    period_count = int(getattr(state_manager.data.schedule_frame, "periods_per_day", 7) or 7)
    return list(range(1, period_count + 1))


def _period_column_label(period: int) -> str:
    return f"{period}η\n{period_time_range(period)}"


def _period_header_html(period: int) -> str:
    return (
        f'<span class="availability-period-main">{html.escape(f"{period}η")}</span>'
        f'<span class="availability-period-time">{html.escape(period_time_range(period))}</span>'
    )


def _scope_value(constraint: Any) -> str:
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
    return str(getattr(constraint, TARGET_FIELD_BY_SCOPE.get(scope, ""), "") or "").strip()


def _is_availability_constraint_for_target(constraint: Any, scope: str, target_id: str) -> bool:
    if _scope_value(constraint) != scope:
        return False
    if _constraint_target_id(constraint, scope) != str(target_id):
        return False
    return _constraint_type_value(constraint) in AVAILABILITY_TYPES_BY_SCOPE.get(scope, set())


def _periods_for_constraint(constraint: Any, period_values: list[int]) -> list[int]:
    periods: list[int] = []
    if getattr(constraint, "periods", None):
        for period in getattr(constraint, "periods", []):
            try:
                period_value = int(period)
            except Exception:
                continue
            if period_value in period_values:
                periods.append(period_value)
    period = getattr(constraint, "period", None)
    if period not in (None, ""):
        try:
            period_value = int(period)
            if period_value in period_values:
                periods.append(period_value)
        except Exception:
            pass
    return sorted(set(periods)) if periods else list(period_values)


def _days_for_constraint(constraint: Any, day_values: list[str]) -> list[str]:
    day = getattr(constraint, "day", None)
    if not day:
        return list(day_values)
    day_value = day.value if hasattr(day, "value") else str(day)
    return [day_value] if day_value in day_values else []


def _empty_grid(day_values: list[str], period_values: list[int]) -> dict[str, dict[int, str]]:
    return {
        day_value: {period: STATUS_ALLOWED for period in period_values}
        for day_value in day_values
    }


def _set_grid_status(grid: dict[str, dict[int, str]], day_value: str, period: int, status: str) -> None:
    current_status = grid.get(day_value, {}).get(period, STATUS_ALLOWED)
    if STATUS_WEIGHT.get(status, 0) >= STATUS_WEIGHT.get(current_status, 0):
        grid[day_value][period] = status


def _grid_from_constraints(state_manager: StateManager, scope: str, target_id: str) -> dict[str, dict[int, str]]:
    day_values = _day_values(state_manager)
    period_values = _period_values(state_manager)
    grid = _empty_grid(day_values, period_values)

    if scope == "room":
        room = next((item for item in state_manager.data.rooms if str(item.id) == str(target_id)), None)
        for slot in list(getattr(room, "unavailable_slots", []) or []):
            day_value = slot.day.value if hasattr(slot.day, "value") else str(slot.day)
            period = int(getattr(slot, "period", 0) or 0)
            if day_value in grid and period in grid[day_value]:
                _set_grid_status(grid, day_value, period, STATUS_BLOCKED)

    for constraint in list(state_manager.data.constraints or []):
        if not _is_availability_constraint_for_target(constraint, scope, target_id):
            continue
        status = STATUS_BLOCKED if bool(getattr(constraint, "is_hard", True)) else STATUS_CONDITIONAL
        for day_value in _days_for_constraint(constraint, day_values):
            for period in _periods_for_constraint(constraint, period_values):
                _set_grid_status(grid, day_value, period, status)

    return grid


def _grid_to_dataframe(grid: dict[str, dict[int, str]], day_values: list[str], period_values: list[int]) -> pd.DataFrame:
    rows = []
    for day_value in day_values:
        row = {"Ημέρα": DAY_LABELS.get(day_value, day_value)}
        for period in period_values:
            row[str(period)] = grid.get(day_value, {}).get(period, STATUS_ALLOWED)
        rows.append(row)
    return pd.DataFrame(rows, columns=["Ημέρα"] + [str(period) for period in period_values])


def _grid_from_dataframe(edited_df: pd.DataFrame, day_values: list[str], period_values: list[int]) -> dict[str, dict[int, str]]:
    grid = _empty_grid(day_values, period_values)
    rows = edited_df.fillna(STATUS_ALLOWED).to_dict(orient="records")
    for day_value, row in zip(day_values, rows):
        for period in period_values:
            raw_value = str(row.get(str(period), STATUS_ALLOWED) or STATUS_ALLOWED).strip()
            grid[day_value][period] = raw_value if raw_value in STATUS_OPTIONS else STATUS_ALLOWED
    return grid


def _availability_counts(grid: dict[str, dict[int, str]]) -> dict[str, int]:
    counts = {status: 0 for status in STATUS_OPTIONS}
    for periods in grid.values():
        for status in periods.values():
            counts[status if status in counts else STATUS_ALLOWED] += 1
    return counts


def _render_preview(grid: dict[str, dict[int, str]], day_values: list[str], period_values: list[int]) -> None:
    header_cells = "".join(f"<th>{_period_header_html(period)}</th>" for period in period_values)
    body_rows = []
    for day_value in day_values:
        cells = []
        for period in period_values:
            status = grid.get(day_value, {}).get(period, STATUS_ALLOWED)
            cells.append(
                f'<td class="{STATUS_CLASS.get(status, "allowed")}">{html.escape(STATUS_SYMBOL.get(status, "✓"))}</td>'
            )
        body_rows.append(
            f"<tr><th>{html.escape(DAY_LABELS.get(day_value, day_value))}</th>{''.join(cells)}</tr>"
        )

    st.markdown(
        """
        <style>
        .availability-preview {
            border-collapse: separate;
            border-spacing: 4px;
            width: 100%;
            table-layout: fixed;
            margin-top: 0.35rem;
        }
        .availability-preview th {
            color: var(--text-secondary);
            font-size: 0.82rem;
            font-weight: 600;
            text-align: center;
            padding: 0.35rem 0.2rem;
        }
        .availability-preview th:first-child {
            text-align: left;
            width: 7.2rem;
        }
        .availability-preview .availability-period-main,
        .availability-preview .availability-period-time {
            display: block;
            line-height: 1.1;
            white-space: nowrap;
        }
        .availability-preview .availability-period-time {
            margin-top: 0.1rem;
            font-size: 0.72rem;
            opacity: 0.72;
        }
        .availability-preview td {
            border-radius: 7px;
            font-weight: 800;
            height: 2rem;
            text-align: center;
            border: 1px solid rgba(127, 127, 127, 0.22);
        }
        .availability-preview td.allowed {
            background: rgba(52, 199, 89, 0.18);
            color: #16813a;
        }
        .availability-preview td.conditional {
            background: rgba(0, 122, 255, 0.18);
            color: #085fbd;
        }
        .availability-preview td.blocked {
            background: rgba(255, 59, 48, 0.16);
            color: #b82018;
        }
        </style>
        """
        + f'<table class="availability-preview"><thead><tr><th></th>{header_cells}</tr></thead><tbody>{"".join(body_rows)}</tbody></table>',
        unsafe_allow_html=True,
    )


def _constraints_from_grid(
    scope: str,
    target_id: str,
    grid: dict[str, dict[int, str]],
    day_values: list[str],
    period_values: list[int],
) -> list[Any]:
    constraint_class = CONSTRAINT_CLASS_BY_SCOPE[scope]
    constraint_type = CONSTRAINT_TYPE_BY_SCOPE[scope]
    target_field = TARGET_FIELD_BY_SCOPE[scope]
    new_constraints = []

    for day_value in day_values:
        for status, is_hard, weight in (
            (STATUS_BLOCKED, True, 100),
            (STATUS_CONDITIONAL, False, 25),
        ):
            periods = [
                period
                for period in period_values
                if grid.get(day_value, {}).get(period, STATUS_ALLOWED) == status
            ]
            if not periods:
                continue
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
    return new_constraints


def _sync_room_unavailable_slots(
    state_manager: StateManager,
    target_id: str,
    grid: dict[str, dict[int, str]],
    day_values: list[str],
    period_values: list[int],
) -> None:
    room = next((item for item in state_manager.data.rooms if str(item.id) == str(target_id)), None)
    if room is None:
        return
    slots = []
    for day_value in day_values:
        for period in period_values:
            if grid.get(day_value, {}).get(period, STATUS_ALLOWED) == STATUS_BLOCKED:
                slots.append(TimeSlot(day=Day(day_value), period=period))
    room.unavailable_slots = slots


def _entity_options(state_manager: StateManager, scope: str) -> list[tuple[str, str]]:
    if scope == "teacher":
        return [(teacher.id, f"{teacher.name} ({teacher.id})") for teacher in state_manager.data.teachers]
    if scope == "subject":
        return [(subject.id, f"{subject.name} ({subject.id})") for subject in state_manager.data.subjects]
    if scope == "section":
        return [(section.id, f"{section.name} ({section.id})") for section in state_manager.data.sections]
    if scope == "room":
        return [(room.id, f"{room.name} ({room.id})") for room in state_manager.data.rooms]
    return []


def _related_constraint_rows(state_manager: StateManager, scope: str, target_id: str) -> list[dict[str, Any]]:
    rows = []
    for constraint in list(state_manager.data.constraints or []):
        if _scope_value(constraint) != scope:
            continue
        if _constraint_target_id(constraint, scope) != str(target_id):
            continue
        day = getattr(constraint, "day", None)
        rows.append(
            {
                "id": getattr(constraint, "id", ""),
                "τύπος": getattr(getattr(constraint, "constraint_type", None), "value", getattr(constraint, "constraint_type", "")),
                "ημέρα": day.value if hasattr(day, "value") else str(day or ""),
                "περίοδοι": ", ".join(str(period) for period in (getattr(constraint, "periods", None) or []))
                or str(getattr(constraint, "period", "") or ""),
                "hard": bool(getattr(constraint, "is_hard", True)),
                "βάρος": int(getattr(constraint, "weight", 10) or 10),
            }
        )
    return rows


def render_constraints_page(state_manager: StateManager) -> None:
    st.header("Περιορισμοί Διαθεσιμότητας")
    st.caption("Επιλέξτε οντότητα και ορίστε ανά ημέρα/ώρα τι επιτρέπεται, τι αποφεύγεται και τι απαγορεύεται.")

    scope_label = st.radio(
        "Κατηγορία",
        options=list(SCOPE_LABELS.values()),
        horizontal=True,
        key="availability_scope_label",
    )
    scope = next(key for key, label in SCOPE_LABELS.items() if label == scope_label)

    options = _entity_options(state_manager, scope)
    if not options:
        st.info(f"Δεν υπάρχουν εγγραφές για: {SCOPE_LABELS[scope]}.")
        return

    option_labels = {option_id: label for option_id, label in options}
    target_id = st.selectbox(
        SCOPE_LABELS[scope],
        options=[option_id for option_id, _label in options],
        format_func=lambda option_id: option_labels.get(option_id, option_id),
        key=f"availability_target_{scope}",
    )

    day_values = _day_values(state_manager)
    period_values = _period_values(state_manager)
    grid = _grid_from_constraints(state_manager, scope, str(target_id))
    editor_df = _grid_to_dataframe(grid, day_values, period_values)

    column_config = {
        "Ημέρα": st.column_config.TextColumn("Ημέρα"),
    }
    for period in period_values:
        column_config[str(period)] = st.column_config.SelectboxColumn(
            _period_column_label(period),
            help=export_period_label(period),
            options=STATUS_OPTIONS,
            required=True,
            width="small",
        )

    edited_df = st.data_editor(
        editor_df,
        column_config=column_config,
        disabled=["Ημέρα"],
        hide_index=True,
        width="stretch",
        key=f"availability_grid_{scope}_{target_id}_{len(day_values)}_{len(period_values)}",
    )
    edited_grid = _grid_from_dataframe(edited_df, day_values, period_values)

    counts = _availability_counts(edited_grid)
    metric_cols = st.columns(3)
    metric_cols[0].metric("Επιτρέπεται", counts[STATUS_ALLOWED])
    metric_cols[1].metric("Υπό όρους", counts[STATUS_CONDITIONAL])
    metric_cols[2].metric("Απαγορεύεται", counts[STATUS_BLOCKED])

    st.markdown("**Προεπισκόπηση**")
    _render_preview(edited_grid, day_values, period_values)

    save_col, clear_col = st.columns([1, 1])
    with save_col:
        if st.button("Αποθήκευση Πλέγματος", type="primary", width="stretch"):
            preserved_constraints = [
                constraint
                for constraint in list(state_manager.data.constraints or [])
                if not _is_availability_constraint_for_target(constraint, scope, str(target_id))
            ]
            state_manager.data.constraints = preserved_constraints + _constraints_from_grid(
                scope,
                str(target_id),
                edited_grid,
                day_values,
                period_values,
            )
            if scope == "room":
                _sync_room_unavailable_slots(state_manager, str(target_id), edited_grid, day_values, period_values)
            state_manager.save_data(state_manager.data)
            st.success("Οι περιορισμοί αποθηκεύτηκαν.")
            st.rerun()

    with clear_col:
        if st.button("Καθαρισμός Επιλογής", width="stretch"):
            state_manager.data.constraints = [
                constraint
                for constraint in list(state_manager.data.constraints or [])
                if not _is_availability_constraint_for_target(constraint, scope, str(target_id))
            ]
            if scope == "room":
                _sync_room_unavailable_slots(
                    state_manager,
                    str(target_id),
                    _empty_grid(day_values, period_values),
                    day_values,
                    period_values,
                )
            state_manager.save_data(state_manager.data)
            st.success("Οι περιορισμοί της επιλογής καθαρίστηκαν.")
            st.rerun()

    related_rows = _related_constraint_rows(state_manager, scope, str(target_id))
    if related_rows:
        with st.expander("Αποθηκευμένοι περιορισμοί επιλογής", expanded=False):
            st.dataframe(pd.DataFrame(related_rows), width="stretch", hide_index=True)
