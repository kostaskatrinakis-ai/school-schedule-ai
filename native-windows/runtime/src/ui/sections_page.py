import json
import pandas as pd
import streamlit as st

from src.services.section_identity import merge_section_rows, partition_section_rows, prepare_section_rows
from src.state_manager import StateManager
from src.utils import is_foreign_language_section

SECTIONS_PAGE_EDITOR_STATE_KEY = "sections_page_editor_rows_v1"
SECTIONS_PAGE_EDITOR_SOURCE_KEY = "sections_page_editor_source_v1"


def _rows_signature(rows: list[dict]) -> str:
    return json.dumps(list(rows or []), ensure_ascii=False, sort_keys=True, default=str)


def _set_sections_editor_state(rows: list[dict]) -> None:
    st.session_state[SECTIONS_PAGE_EDITOR_STATE_KEY] = list(rows or [])
    st.session_state[SECTIONS_PAGE_EDITOR_SOURCE_KEY] = _rows_signature(rows)


def _general_section_editor_row(row: dict) -> dict:
    return {
        "id": str(row.get("id", "") or ""),
        "name": str(row.get("name", "") or ""),
        "grade": str(row.get("grade", "") or ""),
        "count": int(row.get("count", 0) or 0),
    }


def _saved_sections_rows(state_manager: StateManager) -> list[dict]:
    general_rows, _ = partition_section_rows(state_manager.get_sections_df())
    general_rows = [
        row
        for row in general_rows
        if not is_foreign_language_section(str(row.get("id", "") or ""), str(row.get("name", "") or ""))
    ]
    return [_general_section_editor_row(row) for row in general_rows]


def _ensure_sections_editor_state(state_manager: StateManager) -> list[dict]:
    saved_rows = _saved_sections_rows(state_manager)
    saved_signature = _rows_signature(saved_rows)
    if (
        SECTIONS_PAGE_EDITOR_STATE_KEY not in st.session_state
        or st.session_state.get(SECTIONS_PAGE_EDITOR_SOURCE_KEY) != saved_signature
    ):
        _set_sections_editor_state(saved_rows)
    return st.session_state[SECTIONS_PAGE_EDITOR_STATE_KEY]


def render_sections_page(state_manager: StateManager):
    st.header("Διαχείριση Τμημάτων")
    st.caption("Συμπληρώστε μόνο όνομα τμήματος, τάξη και αριθμό μαθητών. Ο κωδικός δημιουργείται αυτόματα και δεν αλλάζει χειροκίνητα.")
    st.info("Οι ομάδες διδασκαλίας / split sets ρυθμίζονται από τη σελίδα Στοιχεία Σχολείου για να μη μπερδεύονται με τα βασικά τμήματα.")

    sections_rows = _ensure_sections_editor_state(state_manager)
    sections_df = (
        pd.DataFrame(sections_rows)
        if sections_rows
        else pd.DataFrame(columns=["id", "name", "grade", "count"])
    )

    edited_df = st.data_editor(
        sections_df,
        column_config={
            "id": st.column_config.TextColumn("Κωδικός", help="Συμπληρώνεται αυτόματα", required=False),
            "name": st.column_config.TextColumn("Όνομα Τμήματος", help="π.χ. Α1 Γενικής", required=True),
            "grade": st.column_config.TextColumn("Τάξη", help="π.χ. 1, 2, 3", required=True),
            "count": st.column_config.NumberColumn("Αριθμός Μαθητών", help="π.χ. 23", min_value=0, step=1),
        },
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        disabled=["id"],
        key="sections_page_editor",
        column_order=["id", "name", "grade", "count"],
    )

    normalized_rows = prepare_section_rows(edited_df.to_dict(orient="records"))
    st.session_state[SECTIONS_PAGE_EDITOR_STATE_KEY] = [_general_section_editor_row(row) for row in normalized_rows]
    raw_ids = [str(value).strip() for value in edited_df.get("id", pd.Series(dtype=str)).fillna("").tolist()]
    normalized_ids = [str(row.get("id", "")).strip() for row in normalized_rows]
    if raw_ids != normalized_ids:
        st.rerun()

    if st.button("Αποθήκευση Τμημάτων"):
        try:
            valid_rows = [
                row
                for row in normalized_rows
                if any(str(row.get(field, "")).strip() for field in ("id", "name", "grade")) or int(row.get("count") or 0) > 0
            ]
            if any(not str(row.get("name", "")).strip() for row in valid_rows):
                st.error("Όλα τα τμήματα πρέπει να έχουν όνομα.")
                return
            if any(not str(row.get("grade", "")).strip() for row in valid_rows):
                st.error("Όλα τα τμήματα πρέπει να έχουν τάξη.")
                return
            legacy_authoring_rows = [
                row
                for row in valid_rows
                if is_foreign_language_section(str(row.get("id", "") or ""), str(row.get("name", "") or ""))
            ]
            if legacy_authoring_rows:
                st.error("Τα legacy `_FR/_DE` sections δεν δημιουργούνται πλέον από εδώ. Χρησιμοποιήστε teaching groups.")
                return

            all_saved_rows = prepare_section_rows(state_manager.get_sections_df())
            teaching_group_rows = [row for row in all_saved_rows if bool(row.get("is_teaching_group"))]
            legacy_rows = [
                row
                for row in all_saved_rows
                if not bool(row.get("is_teaching_group"))
                and is_foreign_language_section(str(row.get("id", "") or ""), str(row.get("name", "") or ""))
            ]
            merged_rows = merge_section_rows(valid_rows + legacy_rows, teaching_group_rows)
            state_manager.update_sections_from_dicts(merged_rows)
            _set_sections_editor_state(_saved_sections_rows(state_manager))
            st.success("Τα τμήματα αποθηκεύτηκαν!")
            st.rerun()
        except Exception as exc:
            st.error(f"Σφάλμα: {exc}")

    # --- Excel Export ---
    if state_manager.data.sections:
        from src.services.excel_export import export_sections
        st.download_button(
            "📤 Εξαγωγή Τμημάτων σε Excel",
            data=export_sections(state_manager.data),
            file_name="sections.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="export_sections_btn",
        )
