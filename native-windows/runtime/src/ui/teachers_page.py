import json
import pandas as pd
import re
import streamlit as st

from src.greek_curriculum import GREEK_SPECIALTIES
from src.services.teacher_identity import prepare_teacher_rows
from src.state_manager import StateManager
from src.ui.table_help import render_excel_upload_guide, upload_preview_column_config

TEACHERS_EDITOR_STATE_KEY = "teachers_page_editor_rows_v1"
TEACHERS_EDITOR_SOURCE_KEY = "teachers_page_editor_source_v1"


def _rows_signature(rows: list[dict]) -> str:
    return json.dumps(list(rows or []), ensure_ascii=False, sort_keys=True, default=str)


def _set_teachers_editor_state(rows: list[dict]) -> None:
    st.session_state[TEACHERS_EDITOR_STATE_KEY] = list(rows or [])
    st.session_state[TEACHERS_EDITOR_SOURCE_KEY] = _rows_signature(rows)


def _saved_teacher_rows(state_manager: StateManager) -> list[dict]:
    return prepare_teacher_rows(state_manager.get_teachers_df())


def _ensure_teachers_editor_state(state_manager: StateManager) -> list[dict]:
    saved_rows = _saved_teacher_rows(state_manager)
    saved_signature = _rows_signature(saved_rows)
    if (
        TEACHERS_EDITOR_STATE_KEY not in st.session_state
        or st.session_state.get(TEACHERS_EDITOR_SOURCE_KEY) != saved_signature
    ):
        _set_teachers_editor_state(saved_rows)
    return st.session_state[TEACHERS_EDITOR_STATE_KEY]


def render_teachers_page(state_manager: StateManager):
    st.header("Διαχείριση Εκπαιδευτικών")
    st.caption("Συμπληρώστε μόνο ονοματεπώνυμο, ειδικότητα και ωράριο. Το αναγνωριστικό δημιουργείται αυτόματα και παραμένει κλειδωμένο.")

    teachers_rows = _ensure_teachers_editor_state(state_manager)
    teachers_df = (
        pd.DataFrame(teachers_rows)
        if teachers_rows
        else pd.DataFrame(columns=["id", "name", "specialty", "max_weekly_hours"])
    )

    edited_df = st.data_editor(
        teachers_df,
        column_config={
            "id": st.column_config.TextColumn(
                "Αναγνωριστικό",
                help="Συμπληρώνεται αυτόματα από το ονοματεπώνυμο και δεν αλλάζει χειροκίνητα.",
                required=False,
            ),
            "name": st.column_config.TextColumn("Ονοματεπώνυμο", help="π.χ. Γιώργος Παπαδόπουλος", required=True),
            "specialty": st.column_config.SelectboxColumn(
                "Ειδικότητα",
                options=GREEK_SPECIALTIES,
                help="π.χ. ΠΕ02, ΠΕ03, ΠΕ04.01",
                required=False,
                width="medium",
            ),
            "max_weekly_hours": st.column_config.NumberColumn(
                "Ωράριο",
                help="π.χ. 23, 21 ή 14 ώρες",
                min_value=1,
                max_value=40,
                step=1,
                required=True,
                default=23,
            ),
        },
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        disabled=["id"],
        key="teachers_editor",
        column_order=["id", "name", "specialty", "max_weekly_hours"],
    )

    normalized_rows = prepare_teacher_rows(edited_df.to_dict(orient="records"))
    st.session_state[TEACHERS_EDITOR_STATE_KEY] = normalized_rows
    raw_ids = [str(value).strip() for value in edited_df.get("id", pd.Series(dtype=str)).fillna("").tolist()]
    normalized_ids = [str(row.get("id", "")).strip() for row in normalized_rows]
    if raw_ids != normalized_ids:
        st.rerun()

    c1, c2 = st.columns([1, 4])
    with c1:
        if st.button("Αποθήκευση Αλλαγών", type="primary"):
            try:
                valid_rows = [
                    row
                    for row in normalized_rows
                    if any(str(row.get(field, "")).strip() for field in ("id", "name", "specialty"))
                ]
                if any(not str(row.get("name", "")).strip() for row in valid_rows):
                    st.error("Κάθε εκπαιδευτικός πρέπει να έχει ονοματεπώνυμο.")
                    return
                state_manager.update_teachers_from_dicts(valid_rows)
                _set_teachers_editor_state(_saved_teacher_rows(state_manager))
                st.success("Οι εκπαιδευτικοί αποθηκεύτηκαν.")
                st.rerun()
            except Exception as exc:
                st.error(f"Σφάλμα αποθήκευσης: {exc}")

    confirm_delete_key = "confirm_clear_teachers"

    def clear_all_teachers():
        state_manager.data.teachers = []
        state_manager.save_data(state_manager.data)
        _set_teachers_editor_state([])
        st.session_state.pop(confirm_delete_key, None)
        st.success("Όλοι οι εκπαιδευτικοί διαγράφηκαν.")
        st.rerun()

    with c2:
        if st.button("🗑️ Διαγραφή Όλων", type="secondary"):
            if len(state_manager.data.teachers) > 0:
                st.session_state[confirm_delete_key] = True
            else:
                st.info("Η λίστα είναι ήδη κενή.")

    if st.session_state.get(confirm_delete_key):
        warning_text = (
            "Επιβεβαίωση: Αν πατήσετε **OK**, θα διαγραφούν όλοι οι εκπαιδευτικοί "
            "και **δεν γίνεται αναίρεση**."
        )

        if hasattr(st, "dialog"):
            @st.dialog("⚠️ Επιβεβαίωση Διαγραφής", width="small")
            def confirm_delete_dialog():
                st.error(warning_text)
                ok_col, cancel_col = st.columns(2)
                with ok_col:
                    if st.button("OK", type="primary", use_container_width=True, key="confirm_ok_clear_teachers"):
                        clear_all_teachers()
                with cancel_col:
                    if st.button("Cancel", use_container_width=True, key="confirm_cancel_clear_teachers"):
                        st.session_state.pop(confirm_delete_key, None)
                        st.rerun()

            confirm_delete_dialog()
        else:
            st.error(warning_text)
            ok_col, cancel_col = st.columns(2)
            with ok_col:
                if st.button("OK", type="primary", use_container_width=True, key="confirm_ok_inline_clear_teachers"):
                    clear_all_teachers()
            with cancel_col:
                if st.button("Cancel", use_container_width=True, key="confirm_cancel_inline_clear_teachers"):
                    st.session_state.pop(confirm_delete_key, None)
                    st.rerun()

    st.caption("ℹ️ Για να διαγράψετε μια συγκεκριμένη γραμμή, επιλέξτε την και πατήστε το πλήκτρο **Delete** στο πληκτρολόγιό σας.")

    # --- Excel Export ---
    if state_manager.data.teachers:
        from src.services.excel_export import export_teachers
        st.download_button(
            "📤 Εξαγωγή Εκπαιδευτικών σε Excel",
            data=export_teachers(state_manager.data),
            file_name="teachers.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="export_teachers_btn",
        )

    st.divider()
    st.markdown("### 📥 Μαζική Εισαγωγή (Excel)")
    st.caption("Στήλες: `name`, `specialty`, `max_weekly_hours`. Η στήλη `id` είναι προαιρετική.")
    render_excel_upload_guide(
        title="Το αρχείο Excel για εκπαιδευτικούς πρέπει να έχει μία γραμμή ανά εκπαιδευτικό.",
        required_columns=[
            ("name", "Το ονοματεπώνυμο του εκπαιδευτικού", "Παπαδόπουλος Γιώργος"),
        ],
        optional_columns=[
            ("specialty", "Την ειδικότητα ή τον κωδικό ΠΕ", "ΠΕ02 ή ΠΕ04.01"),
            ("max_weekly_hours", "Το μέγιστο εβδομαδιαίο ωράριο", "23"),
            ("id", "Προαιρετικό αναγνωριστικό. Αν λείπει, δημιουργείται αυτόματα και κλειδώνει", "PAPADOPOULOS_G"),
        ],
        notes=[
            "Τα ονόματα των στηλών πρέπει να είναι στην πρώτη γραμμή του αρχείου.",
            "Η στήλη `specialty` δέχεται είτε πλήρη τιμή από τη λίστα ειδικοτήτων είτε κωδικό όπως `ΠΕ02`.",
            "Αν λείπει το `max_weekly_hours`, το σύστημα χρησιμοποιεί προεπιλεγμένα `23`.",
            "Αν δοθεί `id` που υπάρχει ήδη, η γραμμή δεν θα εισαχθεί δεύτερη φορά.",
        ],
        sample_lines=[
            "name,specialty,max_weekly_hours,id",
            "Παπαδόπουλος Γιώργος,ΠΕ02,23,PAPADOPOULOS_G",
            "Ιωάννου Μαρία,ΠΕ03,21,",
        ],
    )

    uploaded_file = st.file_uploader("Επιλέξτε αρχείο (.xlsx)", type=["xlsx"], key="teachers_uploader")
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
                if st.button("Εισαγωγή Εκπαιδευτικών"):
                    def normalize_specialty(raw_val):
                        if not raw_val or pd.isnull(raw_val):
                            return ""
                        val_str = str(raw_val).strip()
                        if val_str in GREEK_SPECIALTIES:
                            return val_str
                        match = re.search(r'([ΠP][ΕE]\d{2}(?:\.\d{1,2})?)', val_str, re.IGNORECASE)
                        if match:
                            code = match.group(1).upper().replace("P", "Π").replace("E", "Ε")
                            for accepted in GREEK_SPECIALTIES:
                                if accepted.startswith(code):
                                    return accepted
                        return ""

                    current_ids = {teacher.id for teacher in state_manager.data.teachers}
                    final_list = [teacher.model_dump() for teacher in state_manager.data.teachers]
                    added = 0

                    for row in excel_df.to_dict(orient="records"):
                        row["specialty"] = normalize_specialty(row.get("specialty"))
                        try:
                            row["max_weekly_hours"] = int(float(row.get("max_weekly_hours"))) if pd.notnull(row.get("max_weekly_hours")) else 23
                        except Exception:
                            row["max_weekly_hours"] = 23
                        row_id = str(row.get("id", "")).strip()
                        if row_id and row_id in current_ids:
                            continue
                        final_list.append(row)
                        added += 1

                    state_manager.update_teachers_from_dicts(final_list)
                    _set_teachers_editor_state(_saved_teacher_rows(state_manager))
                    st.success(f"Προστέθηκαν {added} εκπαιδευτικοί.")
                    st.rerun()

        except Exception as exc:
            st.error(f"Error: {exc}")
