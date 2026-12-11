import json
from typing import Any

import pandas as pd
import streamlit as st

from src.greek_curriculum import get_default_hours
from src.services.subject_identity import prepare_subject_rows
from src.split_language_logic import FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID, TWO_LANG_SUBJECT_ID
from src.state_manager import StateManager
from src.ui.table_help import render_excel_upload_guide, upload_preview_column_config

SUBJECTS_EDITOR_STATE_KEY = "subjects_page_editor_rows_v1"
SUBJECTS_EDITOR_SOURCE_KEY = "subjects_page_editor_source_v1"
SUBJECTS_EDITOR_WIDGET_KEY = "subjects_editor_v2"
SUBJECTS_CUSTOM_EDITOR_WIDGET_KEY = "subjects_custom_editor_v1"
SUBJECTS_SECOND_LANGUAGE_WIDGET_KEY = "subjects_second_language_editor_v1"
GRADE_KEYS = ("A", "B", "C")
SECOND_LANGUAGE_DISPLAY_OPTIONS = {
    "FR": "Μόνο Γαλλικά",
    "DE": "Μόνο Γερμανικά",
    "BOTH": "Γαλλικά και Γερμανικά",
}
SECOND_LANGUAGE_DEFAULT_ROWS = {
    FRENCH_LANGUAGE_SUBJECT_ID: {"id": FRENCH_LANGUAGE_SUBJECT_ID, "name": "Γαλλικά", "is_lab": False},
    GERMAN_LANGUAGE_SUBJECT_ID: {"id": GERMAN_LANGUAGE_SUBJECT_ID, "name": "Γερμανικά", "is_lab": False},
}


def _rows_signature(rows: list[dict]) -> str:
    return json.dumps(list(rows or []), ensure_ascii=False, sort_keys=True, default=str)


def _set_subjects_editor_state(rows: list[dict]) -> None:
    st.session_state[SUBJECTS_EDITOR_STATE_KEY] = list(rows or [])
    st.session_state[SUBJECTS_EDITOR_SOURCE_KEY] = _rows_signature(rows)


def _saved_subject_rows(state_manager: StateManager) -> list[dict]:
    return prepare_subject_rows(
        state_manager.get_subjects_df(),
        school_type=state_manager.data.school_type,
    )


def _ensure_subjects_editor_state(state_manager: StateManager) -> list[dict]:
    saved_rows = _saved_subject_rows(state_manager)
    saved_signature = _rows_signature(saved_rows)
    if (
        SUBJECTS_EDITOR_STATE_KEY not in st.session_state
        or st.session_state.get(SUBJECTS_EDITOR_SOURCE_KEY) != saved_signature
    ):
        _set_subjects_editor_state(saved_rows)
    return st.session_state[SUBJECTS_EDITOR_STATE_KEY]


def _clean_subject_value(value: Any) -> str:
    return str(value or "").strip()


def _subject_row_has_content(row: dict) -> bool:
    return any(_clean_subject_value(row.get(field)) for field in ("id", "name")) or bool(row.get("is_lab", False))


def _is_second_language_subject_id(subject_id: str) -> bool:
    normalized_subject_id = _clean_subject_value(subject_id)
    return normalized_subject_id in {TWO_LANG_SUBJECT_ID, FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID}


def _all_standard_subject_ids(school_type: str) -> set[str]:
    subject_ids: set[str] = set()
    for grade_key in GRADE_KEYS:
        subject_ids.update(
            _clean_subject_value(subject_id)
            for subject_id in get_default_hours(school_type, grade_key).keys()
            if _clean_subject_value(subject_id)
        )
    return subject_ids


def _partition_subject_rows(
    rows: list[dict],
    school_type: str,
    selected_grade_key: str,
) -> tuple[list[dict], list[dict], list[dict]]:
    grade_subject_ids = {
        _clean_subject_value(subject_id)
        for subject_id in get_default_hours(school_type, selected_grade_key).keys()
        if _clean_subject_value(subject_id)
    }
    all_standard_subject_ids = _all_standard_subject_ids(school_type)

    grade_rows: list[dict] = []
    custom_rows: list[dict] = []
    hidden_rows: list[dict] = []
    for row in list(rows or []):
        if not isinstance(row, dict):
            continue
        row_id = _clean_subject_value(row.get("id"))
        if _is_second_language_subject_id(row_id):
            hidden_rows.append(row)
            continue
        if row_id in grade_subject_ids:
            grade_rows.append(row)
        elif row_id and row_id in all_standard_subject_ids:
            hidden_rows.append(row)
        elif _subject_row_has_content(row):
            custom_rows.append(row)

    grade_order = {subject_id: index for index, subject_id in enumerate(get_default_hours(school_type, selected_grade_key).keys())}
    grade_rows.sort(key=lambda row: grade_order.get(_clean_subject_value(row.get("id")), len(grade_order)))
    return grade_rows, custom_rows, hidden_rows


def _second_language_rows(rows: list[dict]) -> list[dict]:
    second_language_rows = []
    for row in list(rows or []):
        row_id = _clean_subject_value(row.get("id"))
        if row_id in {FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID}:
            second_language_rows.append(row)
    second_language_rows.sort(key=lambda row: 0 if _clean_subject_value(row.get("id")) == FRENCH_LANGUAGE_SUBJECT_ID else 1)
    return second_language_rows


def _default_second_language_display_mode(rows: list[dict]) -> str:
    available_ids = {_clean_subject_value(row.get("id")) for row in _second_language_rows(rows)}
    if available_ids == {FRENCH_LANGUAGE_SUBJECT_ID}:
        return "FR"
    if available_ids == {GERMAN_LANGUAGE_SUBJECT_ID}:
        return "DE"
    return "BOTH"


def _build_second_language_editor_rows(rows: list[dict], display_mode: str) -> list[dict]:
    saved_rows_by_id = {
        _clean_subject_value(row.get("id")): dict(row)
        for row in _second_language_rows(rows)
        if _clean_subject_value(row.get("id"))
    }
    ordered_ids = [FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID]
    if display_mode == "FR":
        ordered_ids = [FRENCH_LANGUAGE_SUBJECT_ID]
    elif display_mode == "DE":
        ordered_ids = [GERMAN_LANGUAGE_SUBJECT_ID]
    editor_rows = []
    for subject_id in ordered_ids:
        row = dict(saved_rows_by_id.get(subject_id) or SECOND_LANGUAGE_DEFAULT_ROWS[subject_id])
        editor_rows.append(
            {
                "id": subject_id,
                "name": _clean_subject_value(row.get("name")) or SECOND_LANGUAGE_DEFAULT_ROWS[subject_id]["name"],
                "is_lab": bool(row.get("is_lab", False)),
            }
        )
    return prepare_subject_rows(editor_rows, school_type="gymnasium")


def _merge_specific_subject_rows(all_rows: list[dict], updated_rows: list[dict]) -> list[dict]:
    updated_by_id = {
        _clean_subject_value(row.get("id")): row
        for row in list(updated_rows or [])
        if _clean_subject_value(row.get("id")) and _subject_row_has_content(row)
    }
    if not updated_by_id:
        return list(all_rows or [])

    merged_rows: list[dict] = []
    replaced_ids: set[str] = set()
    for row in list(all_rows or []):
        row_id = _clean_subject_value(row.get("id"))
        replacement = updated_by_id.get(row_id)
        if replacement is not None:
            merged_rows.append(replacement)
            replaced_ids.add(row_id)
        else:
            merged_rows.append(row)

    for row_id, row in updated_by_id.items():
        if row_id not in replaced_ids:
            merged_rows.append(row)
    return merged_rows


def _editor_subject_rows_from_df(
    edited_df: pd.DataFrame,
    *,
    hidden_lab_by_id: dict[str, bool],
    school_type: Any,
) -> list[dict]:
    editor_rows = []
    for row in edited_df.to_dict(orient="records"):
        row_id = _clean_subject_value(row.get("id"))
        editor_rows.append(
            {
                "id": row_id,
                "name": _clean_subject_value(row.get("name")),
                "is_lab": hidden_lab_by_id.get(row_id, False),
            }
        )
    return prepare_subject_rows(editor_rows, school_type=school_type)


def _merge_subject_rows(
    all_rows: list[dict],
    original_grade_rows: list[dict],
    updated_grade_rows: list[dict],
    original_custom_rows: list[dict],
    updated_custom_rows: list[dict],
) -> list[dict]:
    original_grade_ids = {
        _clean_subject_value(row.get("id"))
        for row in original_grade_rows
        if _clean_subject_value(row.get("id"))
    }
    original_custom_ids = {
        _clean_subject_value(row.get("id"))
        for row in original_custom_rows
        if _clean_subject_value(row.get("id"))
    }

    updated_grade_by_id = {
        _clean_subject_value(row.get("id")): row
        for row in updated_grade_rows
        if _clean_subject_value(row.get("id"))
    }
    updated_custom_by_id = {
        _clean_subject_value(row.get("id")): row
        for row in updated_custom_rows
        if _clean_subject_value(row.get("id"))
    }

    merged_rows: list[dict] = []
    for row in list(all_rows or []):
        row_id = _clean_subject_value(row.get("id"))
        if row_id in original_grade_ids:
            replacement = updated_grade_by_id.pop(row_id, None)
            if replacement and _subject_row_has_content(replacement):
                merged_rows.append(replacement)
            continue
        if row_id in original_custom_ids:
            replacement = updated_custom_by_id.pop(row_id, None)
            if replacement and _subject_row_has_content(replacement):
                merged_rows.append(replacement)
            continue
        if _subject_row_has_content(row):
            merged_rows.append(row)

    for row in list(updated_grade_rows) + list(updated_custom_rows):
        row_id = _clean_subject_value(row.get("id"))
        if not _subject_row_has_content(row):
            continue
        if row_id and row_id not in original_grade_ids and row_id not in original_custom_ids:
            merged_rows.append(row)

    return merged_rows


def _raw_editor_ids(edited_df: pd.DataFrame) -> list[str]:
    return [_clean_subject_value(value) for value in edited_df.get("id", pd.Series(dtype=str)).fillna("").tolist()]


def render_subjects_page(state_manager: StateManager):
    st.header("Διαχείριση Μαθημάτων")
    st.caption(
        "Συμπληρώστε τίτλο μαθήματος. "
        "Ο κωδικός δημιουργείται ή διατηρείται αυτόματα και παραμένει κλειδωμένος."
    )

    subjects_rows = _ensure_subjects_editor_state(state_manager)
    subjects_df = (
        pd.DataFrame(subjects_rows)
        if subjects_rows
        else pd.DataFrame(columns=["id", "name", "is_lab"])
    )

    st.subheader("Πρόγραμμα Σπουδών ανά Τάξη")
    school_type_obj = state_manager.data.school_type or "gymnasium"
    school_type = school_type_obj.value if hasattr(school_type_obj, "value") else str(school_type_obj)

    grades_map = {"A": "Α' Τάξη", "B": "Β' Τάξη", "C": "Γ' Τάξη"}
    selected_grade_key = st.radio(
        "Επιλέξτε Τάξη για προβολή ωρών:",
        options=["A", "B", "C"],
        format_func=lambda x: grades_map[x],
        horizontal=True,
    )

    grade_hours = get_default_hours(school_type, selected_grade_key)
    grade_rows, custom_rows, _hidden_rows = _partition_subject_rows(subjects_rows, school_type, selected_grade_key)
    grade_subjects_df = (
        pd.DataFrame(grade_rows)
        if grade_rows
        else pd.DataFrame(columns=["id", "name", "is_lab"])
    )
    grade_subjects_df["hours"] = grade_subjects_df.get("id", pd.Series(dtype=str)).map(grade_hours).fillna(0).astype(int)
    subjects_df["is_lab"] = subjects_df.get("is_lab", pd.Series(dtype=bool)).fillna(False).astype(bool)
    hidden_lab_by_id = {
        str(row.get("id", "")).strip(): bool(row.get("is_lab", False))
        for row in subjects_df.to_dict(orient="records")
        if str(row.get("id", "")).strip()
    }
    subjects_display_df = grade_subjects_df[["id", "name", "hours"]].copy()

    total_hours = sum(int(value or 0) for value in grade_hours.values())
    st.markdown(f"**Σύνολο Ωρών {grades_map[selected_grade_key]}:** `{total_hours}`")
    st.caption("Εμφανίζονται μόνο τα μαθήματα της επιλεγμένης τάξης. Τα μαθήματα άλλων τάξεων εμφανίζονται όταν αλλάξετε επιλογή τάξης.")

    edited_df = st.data_editor(
        subjects_display_df,
        column_config={
            "id": st.column_config.TextColumn(
                "Κωδικός",
                help="Συμπληρώνεται αυτόματα ή προέρχεται από το standard πρόγραμμα σπουδών και δεν αλλάζει χειροκίνητα.",
                required=False,
            ),
            "name": st.column_config.TextColumn(
                "Τίτλος Μαθήματος",
                help="π.χ. Μαθηματικά, Ιστορία, Τεχνολογία",
                required=True,
            ),
            "hours": st.column_config.NumberColumn(
                "Ώρες/Εβδ.",
                help=f"Προεπιλεγμένες ώρες για {grades_map[selected_grade_key]}",
                disabled=True,
            ),
        },
        num_rows="fixed",
        use_container_width=True,
        hide_index=True,
        disabled=["id", "hours"],
        key=SUBJECTS_EDITOR_WIDGET_KEY,
        column_order=["id", "name", "hours"],
    )

    normalized_grade_rows = _editor_subject_rows_from_df(
        edited_df,
        hidden_lab_by_id=hidden_lab_by_id,
        school_type=state_manager.data.school_type,
    )

    second_language_hours = int(grade_hours.get(TWO_LANG_SUBJECT_ID, 0) or 0)
    second_language_rows = _second_language_rows(subjects_rows)
    second_language_display_mode = _default_second_language_display_mode(second_language_rows)
    if second_language_hours > 0:
        st.markdown("#### 2η Ξένη Γλώσσα")
        second_language_mode = st.radio(
            "Προβολή 2ης Ξένης Γλώσσας",
            options=list(SECOND_LANGUAGE_DISPLAY_OPTIONS.keys()),
            format_func=lambda key: SECOND_LANGUAGE_DISPLAY_OPTIONS.get(key, key),
            horizontal=True,
            key=f"second_language_display_mode_{selected_grade_key}",
            index=list(SECOND_LANGUAGE_DISPLAY_OPTIONS.keys()).index(second_language_display_mode),
        )
        st.caption(
            f"Στο ωρολόγιο της {grades_map[selected_grade_key]} η 2η ξένη γλώσσα αντιστοιχεί σε {second_language_hours} ώρες/εβδομάδα. "
            "Η παρακάτω προβολή είναι πληροφοριακή και δεν προσθέτει διπλάσιες ώρες στο συνολικό πρόγραμμα της τάξης."
        )
        second_language_editor_rows = _build_second_language_editor_rows(subjects_rows, second_language_mode)
        second_language_df = pd.DataFrame(second_language_editor_rows)
        second_language_df["hours"] = second_language_hours
        second_language_edited_df = st.data_editor(
            second_language_df[["id", "name", "hours"]].copy(),
            column_config={
                "id": st.column_config.TextColumn(
                    "Κωδικός",
                    help="Σταθερός subject code για τη 2η ξένη γλώσσα.",
                    required=False,
                ),
                "name": st.column_config.TextColumn(
                    "Τίτλος Μαθήματος",
                    help="π.χ. Γαλλικά ή Γερμανικά",
                    required=True,
                ),
                "hours": st.column_config.NumberColumn(
                    "Ώρες/Εβδ.",
                    help="Ώρες της 2ης ξένης γλώσσας από το επίσημο ωρολόγιο.",
                    disabled=True,
                ),
            },
            num_rows="fixed",
            use_container_width=True,
            hide_index=True,
            disabled=["id", "hours"],
            key=f"{SUBJECTS_SECOND_LANGUAGE_WIDGET_KEY}_{selected_grade_key}",
            column_order=["id", "name", "hours"],
        )
        normalized_second_language_rows = _editor_subject_rows_from_df(
            second_language_edited_df,
            hidden_lab_by_id=hidden_lab_by_id,
            school_type=state_manager.data.school_type,
        )
    else:
        second_language_edited_df = pd.DataFrame(columns=["id", "name", "hours"])
        normalized_second_language_rows = []

    custom_df = (
        pd.DataFrame(custom_rows)
        if custom_rows
        else pd.DataFrame(columns=["id", "name", "is_lab"])
    )
    custom_df["hours"] = 0

    with st.expander("Πρόσθετα / Custom Μαθήματα", expanded=False):
        st.caption("Εδώ εμφανίζονται μόνο μαθήματα που δεν ανήκουν στο standard πρόγραμμα συγκεκριμένης τάξης.")
        custom_edited_df = st.data_editor(
            custom_df[["id", "name", "hours"]].copy(),
            column_config={
                "id": st.column_config.TextColumn(
                    "Κωδικός",
                    help="Συμπληρώνεται αυτόματα αν λείπει και παραμένει κλειδωμένος.",
                    required=False,
                ),
                "name": st.column_config.TextColumn(
                    "Τίτλος Μαθήματος",
                    help="Προαιρετικό custom μάθημα εκτός standard ωρολογίου.",
                    required=True,
                ),
                "hours": st.column_config.NumberColumn(
                    "Ώρες/Εβδ.",
                    help="Τα custom μαθήματα δεν ανήκουν αυτόματα στο standard ωρολόγιο ανά τάξη.",
                    disabled=True,
                ),
            },
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            disabled=["id", "hours"],
            key=SUBJECTS_CUSTOM_EDITOR_WIDGET_KEY,
            column_order=["id", "name", "hours"],
        )

    normalized_custom_rows = _editor_subject_rows_from_df(
        custom_edited_df,
        hidden_lab_by_id=hidden_lab_by_id,
        school_type=state_manager.data.school_type,
    )

    merged_rows = _merge_subject_rows(
        subjects_rows,
        grade_rows,
        normalized_grade_rows,
        custom_rows,
        normalized_custom_rows,
    )
    merged_rows = _merge_specific_subject_rows(merged_rows, normalized_second_language_rows)
    st.session_state[SUBJECTS_EDITOR_STATE_KEY] = merged_rows

    raw_ids = _raw_editor_ids(edited_df)
    normalized_ids = [_clean_subject_value(row.get("id")) for row in normalized_grade_rows]
    raw_custom_ids = _raw_editor_ids(custom_edited_df)
    normalized_custom_ids = [_clean_subject_value(row.get("id")) for row in normalized_custom_rows]
    raw_second_language_ids = _raw_editor_ids(second_language_edited_df)
    normalized_second_language_ids = [_clean_subject_value(row.get("id")) for row in normalized_second_language_rows]
    if (
        raw_ids != normalized_ids
        or raw_custom_ids != normalized_custom_ids
        or raw_second_language_ids != normalized_second_language_ids
    ):
        st.rerun()

    if st.button("Αποθήκευση Μαθημάτων", type="primary"):
        try:
            valid_rows = [
                row
                for row in merged_rows
                if any(str(row.get(field, "")).strip() for field in ("id", "name"))
            ]
            if any(not str(row.get("name", "")).strip() for row in valid_rows):
                st.error("Κάθε μάθημα πρέπει να έχει τίτλο.")
                return

            state_manager.update_subjects_from_dicts(valid_rows)
            _set_subjects_editor_state(_saved_subject_rows(state_manager))
            st.success("Τα μαθήματα αποθηκεύτηκαν.")
            st.rerun()
        except Exception as exc:
            st.error(f"Σφάλμα αποθήκευσης: {exc}")

    # --- Excel Export ---
    if state_manager.data.subjects:
        from src.services.excel_export import export_subjects
        st.download_button(
            "📤 Εξαγωγή Μαθημάτων σε Excel",
            data=export_subjects(state_manager.data),
            file_name="subjects.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="export_subjects_btn",
        )

    st.divider()
    st.markdown("### 📥 Μαζική Εισαγωγή (Excel)")
    st.caption("Στήλες: `name`. Η στήλη `id` είναι προαιρετική και αν λείπει δημιουργείται αυτόματα.")
    render_excel_upload_guide(
        title="Το αρχείο Excel για μαθήματα πρέπει να έχει μία γραμμή ανά μάθημα.",
        required_columns=[
            ("name", "Τον τίτλο του μαθήματος", "Μαθηματικά"),
        ],
        optional_columns=[
            ("id", "Προαιρετικός κωδικός. Για standard μαθήματα καλό είναι να μένει όπως έχει", "MATH_GYM"),
        ],
        notes=[
            "Τα standard subject codes του προγράμματος σπουδών παραμένουν κλειδωμένα μέσα στην εφαρμογή.",
            "Αν λείπει το `id`, το σύστημα δημιουργεί αυτόματα νέο κωδικό για custom μάθημα.",
            "Αν δοθεί `id` που υπάρχει ήδη, η γραμμή δεν θα εισαχθεί δεύτερη φορά.",
        ],
        sample_lines=[
            "name,id",
            "Μαθηματικά,MATH_GYM",
            "Τεχνολογία,",
        ],
    )

    uploaded_file = st.file_uploader("Επιλέξτε αρχείο (.xlsx)", type=["xlsx"], key="subjects_uploader")
    if uploaded_file:
        try:
            excel_df = pd.read_excel(uploaded_file)
            st.write("Preview:")
            st.dataframe(
                excel_df.head(),
                use_container_width=True,
                hide_index=True,
                column_config=upload_preview_column_config(list(excel_df.columns)),
            )

            excel_df.columns = [c.lower().strip() for c in excel_df.columns]
            required = {"name"}
            if not required.issubset(excel_df.columns):
                st.error(f"Λείπουν στήλες. Απαιτείται τουλάχιστον η στήλη: {required}")
            else:
                if st.button("Εισαγωγή Μαθημάτων"):
                    current_ids = {subject.id for subject in state_manager.data.subjects}
                    final_list = [subject.model_dump() for subject in state_manager.data.subjects]
                    added = 0

                    for row in excel_df.to_dict(orient="records"):
                        row_id = str(row.get("id", "")).strip()
                        if row_id and row_id in current_ids:
                            continue
                        if "is_lab" not in row or pd.isnull(row.get("is_lab")):
                            row["is_lab"] = False
                        final_list.append(row)
                        added += 1

                    state_manager.update_subjects_from_dicts(final_list)
                    _set_subjects_editor_state(_saved_subject_rows(state_manager))
                    st.success(f"Προστέθηκαν {added} μαθήματα.")
                    st.rerun()
        except Exception as exc:
            st.error(f"Error: {exc}")
