import streamlit as st
import pandas as pd
from src.state_manager import StateManager
from src.data_models import Assignment, Teacher, Subject, Section
from src.services.assignment_import import (
    resolve_section_for_import,
    resolve_subject_for_import,
    resolve_teacher_for_import,
)
from src.services.section_setup_service import find_related_teaching_groups
from src.split_language_logic import (
    FRENCH_LANGUAGE_SUBJECT_ID,
    GERMAN_LANGUAGE_SUBJECT_ID,
    TWO_LANG_SUBJECT_ID,
    is_two_lang_subject,
)
from src.teaching_group_logic import (
    build_section_name_by_id,
    build_sections_by_id,
    effective_section_hours,
    group_subject_ids_for_section,
    is_teaching_group_section,
    section_allows_subject,
)
from src.ui.table_help import curriculum_summary_column_config, render_excel_upload_guide, upload_preview_column_config

def render_curriculum_page(state_manager: StateManager):
    st.header("Αναθέσεις Μαθημάτων (Curriculum)")
    st.caption("Για κάθε Τμήμα, ορίστε ποιο Μάθημα διδάσκεται και από ποιόν Καθηγητή.")

    # We need lists for dropdowns
    sections = state_manager.data.sections
    subjects = state_manager.data.subjects
    teachers = state_manager.data.teachers

    if not sections or not subjects:
        st.warning("Παρακαλώ ορίστε πρώτα Μαθήματα και Τμήματα.")
        return

    # Basic Selector for quick filtering
    section_option_map = {
        f"{s.name} ({s.id}){' [Group]' if is_teaching_group_section(s) else ''}": s
        for s in sections
    }
    selected_section_label = st.selectbox("Επιλέξτε Τμήμα:", list(section_option_map.keys()))
    selected_section = section_option_map[selected_section_label]

    st.subheader(f"Πρόγραμμα Σπουδών: {selected_section.name}")

    # Build a DataFrame of existing assignments for this section
    # Logic: We find all assignments where assignment.section_id == selected_section.id
    current_assignments = [a for a in state_manager.data.assignments if a.section_id == selected_section.id]
    
    # We want a Grid: Subject | Teacher | Hours | Co-Teacher | Delete
    
    # Helper to resolve names
    def get_subject_name(sid):
        return next((s.name for s in subjects if s.id == sid), sid)
    
    def get_teacher_name(tid):
        return next((t.name for t in teachers if t.id == tid), tid)

    def get_teacher_by_id(tid):
        return next((t for t in teachers if t.id == tid), None)

    def related_teaching_groups_for_subject(subject_id: str):
        return find_related_teaching_groups(selected_section.id, subject_id, sections)

    # 1. Determine Grade
    # Improved Logic: Look for specific patterns "A1", "Β2", "Γ3" or "Grade A"
    # Avoid matching "Γ" in "ΓΕΝΙΚΗΣ"
    import re
    
    grade = "A" # Default
    name_upper = selected_section.name.upper()
    
    # Check for Grade indicators (A, B, C, Γ) followed by digit or space, or at start
    if re.search(r'\b(B|Β)\d?', name_upper): # Matches B1, Β2, or B alone
        grade = "B"
    elif re.search(r'\b(C|Γ|G)\d?', name_upper): # Matches C1, Γ1, but NOT Γ in ΓΕΝΙΚΗΣ (middle of word)
        # However, "ΓΕΝΙΚΗΣ" starts with Γ. \b matches boundary.
        # "ΓΕΝΙΚΗΣ" starts with Γ, so \bΓ matches.
        # We need to exclude "ΓΕΝΙΚΗΣ".
        # Better: Look for A/B/Γ followed optionally by number, AND check if start of name or space before.
        
        # Simple heuristic: "A" usually at start for sections "A1", "A2"
        if name_upper.startswith("Γ") or name_upper.startswith("G") or name_upper.startswith("C"):
             # If "ΓΕΝΙΚΗΣ", we might be fooling ourselves if it's "Γενικής Παιδείας" but for Grade A?
             # Usually "A1 ΓΕΝΙΚΗΣ"... starts with A.
             grade = "C"
             
             # Double check: if it started with A, we wouldn't be here if we check A first.
    
    # Let's do a rigorous priority check
    if re.search(r'\b(A|Α)\d*', name_upper):
        grade = "A"
    elif re.search(r'\b(B|Β)\d*', name_upper):
        grade = "B"
    elif re.search(r'\b(C|G|Γ)\d*', name_upper):
         # Careful with ΓΕΝΙΚΗΣ
         # If matches "Γ" alone or "Γ" + Digit.
         # "ΓΕΝΙΚΗΣ" matches "Γ" + non-digit? No, \d* matches empty.
         # We need to ensure NOT followed by other letters.
         match = re.search(r'\b(C|G|Γ)(\d+|\b)', name_upper)
         if match:
             grade = "C"
        
    from src.greek_curriculum import get_default_hours, get_eligible_teachers, GYMNASIUM_SUBJECTS

    school_type_obj = state_manager.data.school_type or "gymnasium"
    school_type = school_type_obj.value if hasattr(school_type_obj, "value") else str(school_type_obj)
    
    # Get standard subjects and hours
    default_hours = get_default_hours(school_type, grade)

    def expand_display_subject_ids(subject_ids: list[str]) -> list[str]:
        expanded_ids = []
        for subject_id in list(subject_ids or []):
            if str(subject_id) == TWO_LANG_SUBJECT_ID:
                expanded_ids.extend([FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID])
            else:
                expanded_ids.append(str(subject_id))
        deduped_ids = []
        for subject_id in expanded_ids:
            if subject_id not in deduped_ids:
                deduped_ids.append(subject_id)
        return deduped_ids

    def target_hours_for_subject(subject_id: str) -> int:
        base_hours = 0
        if subject_id in default_hours:
            base_hours = int(default_hours.get(subject_id, 0) or 0)
        elif is_two_lang_subject(subject_id):
            base_hours = int(default_hours.get(TWO_LANG_SUBJECT_ID, 0) or 0)
            
        # For STEM split groups, if the subject is TECH or IT, double the required hours so classes can swap
        if is_teaching_group_section(selected_section):
            group_subjs = group_subject_ids_for_section(selected_section)
            if subject_id in {"TECH_GYM", "IT_GYM"} and subject_id in group_subjs:
                 # Standard curriculum hours per student is 1, but we need 2 hours of teacher time to cover BOTH halves
                 if base_hours == 1:
                     return 2
                     
        return base_hours

    def total_target_hours(subject_ids: list[str]) -> int:
        non_language_total = 0
        language_targets = []
        for subject_id in list(subject_ids or []):
            subject_hours = target_hours_for_subject(subject_id)
            if is_two_lang_subject(subject_id):
                language_targets.append(subject_hours)
            else:
                non_language_total += subject_hours
        return non_language_total + (max(language_targets) if language_targets else 0)

    def normalize_assignment_type(value: str) -> str:
        value_str = (value or "").strip().upper()
        if value_str in {"A", "Α"}:
            return "Α"
        if value_str in {"B", "Β"}:
            return "Β"
        if value_str in {"ANY", "A/B", "Α/Β"}:
            return "Any"
        return "Any"

    def infer_assignment_type(subject_id: str, teacher_id: str) -> str:
        teacher_obj = get_teacher_by_id(teacher_id)
        specialty = teacher_obj.specialty if teacher_obj else ""
        supports_a = get_eligible_teachers(subject_id, specialty or "", "A")
        supports_b = get_eligible_teachers(subject_id, specialty or "", "B")
        # Always resolve to one concrete type for display/storage.
        # Priority: A -> B -> Any.
        if supports_a:
            return "A"
        if supports_b:
            return "B"
        return "Any"

    def editor_assignment_type(value: str) -> str:
        value_str = (value or "").strip().upper()
        if value_str in {"A", "Α"}:
            return "A"
        if value_str in {"B", "Β"}:
            return "B"
        if value_str in {"ANY", "A/B", "Α/Β", "ANY/ALL", "—", ""}:
            return "Any"
        return "Any"

    # Ordered subject list for this grade (all required subjects)
    valid_subject_ids = [
        s["id"]
        for s in GYMNASIUM_SUBJECTS
        if int(default_hours.get(s["id"], 0)) > 0
    ]
    extra_subject_ids = [
        sid for sid, hours in default_hours.items()
        if int(hours) > 0 and sid not in valid_subject_ids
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

    # --- GLOBAL OVERVIEW & EDITING (moved directly under section title) ---
    st.markdown(f"### 📋 Συνολική Εικόνα Αναθέσεων ({selected_section.name})")
    st.caption("Μπορείτε να δείτε όλες τις αναθέσεις, να αλλάξετε τις ώρες ή να διαγράψετε γραμμές.")

    all_section_assignments = [a for a in state_manager.data.assignments if a.section_id == selected_section.id]
    assigned_by_subject = {}
    for assignment in all_section_assignments:
        assigned_by_subject[assignment.subject_id] = assigned_by_subject.get(assignment.subject_id, 0) + assignment.hours_per_week

    summary_rows = []
    for subject_id in valid_subject_ids:
        target_for_subject = target_hours_for_subject(subject_id)
        assigned_for_subject = int(assigned_by_subject.get(subject_id, 0))

        if target_for_subject > 0 and assigned_for_subject >= target_for_subject:
            coverage_status = "Πλήρης"
        elif assigned_for_subject > 0:
            coverage_status = "Μερική"
        else:
            coverage_status = "Χωρίς κάλυψη"

        summary_rows.append(
            {
                "Μάθημα": get_subject_name(subject_id),
                "Ώρες/Εβδ.": target_for_subject,
                "Κάλυψη": coverage_status,
            }
        )

    def highlight_coverage_row(row):
        status = row.get("Κάλυψη", "")
        if status == "Πλήρης":
            color = "rgba(34, 197, 94, 0.20)"  # green
        elif status == "Μερική":
            color = "rgba(245, 158, 11, 0.22)"  # amber
        else:
            color = "rgba(239, 68, 68, 0.12)"  # red
        return [f"background-color: {color}"] * len(row)

    table_col, manage_col = st.columns([1.7, 1.3], gap="large")

    with table_col:
        if summary_rows:
            df_summary = pd.DataFrame(summary_rows)
            styled_summary_df = df_summary.style.apply(highlight_coverage_row, axis=1)
            summary_height = 44 + (len(df_summary) + 1) * 35

            st.dataframe(
                styled_summary_df,
                use_container_width=True,
                hide_index=True,
                height=summary_height,
                column_config=curriculum_summary_column_config(),
            )
            st.caption("Πράσινο: πλήρης κάλυψη, πορτοκαλί: μερική κάλυψη, κόκκινο: χωρίς κάλυψη.")
        else:
            st.info("Δεν υπάρχουν διαθέσιμα μαθήματα για προβολή.")

    with manage_col:
        st.markdown("#### 📝 Διαχείριση Ανά Μάθημα")

        # Calculate Teacher Remaining Hours (Global)
        teacher_assigned_hours = {t.id: 0 for t in teachers}
        for a in state_manager.data.assignments:
            if a.teacher_id in teacher_assigned_hours:
                teacher_assigned_hours[a.teacher_id] += a.hours_per_week

        def format_teacher_option(t):
            rem = t.max_weekly_hours - teacher_assigned_hours.get(t.id, 0)
            return f"{t.name} (Υπόλ: {rem}ω)"

        subj_options = {get_subject_name(sid): sid for sid in valid_subject_ids}

        if not subj_options:
            st.warning("Δεν βρέθηκαν μαθήματα για αυτή την τάξη στο Πρόγραμμα Σπουδών.")
        else:
            selected_subj_name = st.selectbox("Επιλέξτε Μάθημα:", list(subj_options.keys()))
            selected_s_id = subj_options[selected_subj_name]
            blocking_groups = []
            if not is_teaching_group_section(selected_section):
                blocking_groups = related_teaching_groups_for_subject(selected_s_id)

            # Target hours for this subject
            target_hours = target_hours_for_subject(selected_s_id) or 2

            # Find existing assignments for this Section + Subject
            existing_assigns = [a for a in current_assignments if a.subject_id == selected_s_id]

            # Calculate assigned sum
            assigned_sum = sum(a.hours_per_week for a in existing_assigns)
            remaining_subj_hours = max(0, target_hours - assigned_sum)

            st.info(f"Στόχος Προγράμματος: **{target_hours} ώρες**. Έχουν ανατεθεί: **{assigned_sum}** (Υπολείπονται: {remaining_subj_hours}).")
            if blocking_groups:
                blocking_group_labels = ", ".join(f"{group.name} ({group.id})" for group in blocking_groups)
                st.warning(
                    "Για αυτό το μάθημα υπάρχει ενεργό split teaching group. "
                    "Η ανάθεση πρέπει να γίνει στην ομάδα διδασκαλίας και όχι στο βασικό τμήμα.\n\n"
                    f"Σχετικές ομάδες: {blocking_group_labels}"
                )

            if existing_assigns:
                st.markdown("###### Ήδη Ανατεθειμένοι Καθηγητές:")
                for idx, assign in enumerate(existing_assigns):
                    t_name = get_teacher_name(assign.teacher_id)
                    stored_type = getattr(assign, "assignment_type", "")
                    assign_type_label = normalize_assignment_type(stored_type) if stored_type else infer_assignment_type(assign.subject_id, assign.teacher_id)
                    c1, c2, c3, c4 = st.columns([3, 1, 1, 1])
                    with c1:
                        st.write(f"👤 {t_name}")
                    with c2:
                        st.write(f"🕒 **{assign.hours_per_week}** ώρες")
                    with c3:
                        st.write(f"🏷️ **{assign_type_label}**")
                    with c4:
                        if st.button("🗑️", key=f"del_{assign.id}", help="Διαγραφή"):
                            state_manager.data.assignments = [a for a in state_manager.data.assignments if a.id != assign.id]
                            state_manager.save_data(state_manager.data)
                            st.rerun()
                st.divider()

            # --- ADD NEW ASSIGNMENT FORM ---
            st.markdown("###### ➕ Προσθήκη Καθηγητή")
            with st.container():
                c3, c4, c_act = st.columns([1, 1.5, 1])

                with c3:
                    assign_type = st.selectbox(
                        "Τύπος Ανάθεσης",
                        options=["A", "B", "Any"],
                        key=f"type_new_{selected_section.id}",
                        index=0
                    )

                    default_input_h = remaining_subj_hours if remaining_subj_hours > 0 else 1
                    hours_val = st.number_input(
                        "Ώρες Διδασκαλίας",
                        min_value=1,
                        max_value=10,
                        value=default_input_h,
                        key=f"h_new_{selected_section.id}_{selected_s_id}"
                    )

                with c4:
                    eligible_teachers = []
                    for t in teachers:
                        if get_eligible_teachers(selected_s_id, t.specialty, assign_type if assign_type != "Any" else "ANY"):
                            eligible_teachers.append(t)

                    eligible_teachers.sort(key=lambda x: x.name)
                    option_map = {format_teacher_option(t): t for t in eligible_teachers}
                    options_labels = ["-- Επιλογή --"] + list(option_map.keys())

                    selected_label = st.selectbox(
                        "Επιλογή Καθηγητή",
                        options=options_labels,
                        key=f"t_new_{selected_section.id}"
                    )
                    selected_teacher_obj = option_map.get(selected_label)

                with c_act:
                    st.write("")
                    st.write("")

                    is_fully_assigned = (remaining_subj_hours <= 0)
                    if is_fully_assigned:
                        st.warning("⚠️ Πλήρης Ανάθεση")
                        add_disabled = True
                    elif blocking_groups:
                        add_disabled = True
                    else:
                        add_disabled = False

                    if st.button("Προσθήκη", type="primary", use_container_width=True, disabled=add_disabled):
                        if selected_teacher_obj:
                            import uuid
                            new_id = f"ASN_{selected_section.id}_{selected_s_id}_{selected_teacher_obj.id}_{uuid.uuid4().hex[:4]}"

                            new_assign = Assignment(
                                id=new_id,
                                teacher_id=selected_teacher_obj.id,
                                subject_id=selected_s_id,
                                section_id=selected_section.id,
                                hours_per_week=hours_val,
                                assignment_type=assign_type if assign_type in {"A", "B"} else infer_assignment_type(selected_s_id, selected_teacher_obj.id)
                            )
                            state_manager.data.assignments.append(new_assign)
                            state_manager.save_data(state_manager.data)
                            assignment_type_msg = normalize_assignment_type(new_assign.assignment_type)
                            st.success(f"Προστέθηκε! Τύπος ανάθεσης: {assignment_type_msg}")
                            st.rerun()
                        else:
                            st.error("Επιλέξτε καθηγητή!")

                    if is_fully_assigned:
                        st.caption("Για προσθήκη 2ου καθηγητή, μειώστε τις ώρες του 1ου.")

    if all_section_assignments:
        data_rows = []
        for assignment in all_section_assignments:
            target_for_subject = target_hours_for_subject(assignment.subject_id)
            assigned_for_subject = int(assigned_by_subject.get(assignment.subject_id, 0))

            if target_for_subject > 0 and assigned_for_subject >= target_for_subject:
                coverage_status = "Πλήρης"
            elif assigned_for_subject > 0:
                coverage_status = "Μερική"
            else:
                coverage_status = "Χωρίς κάλυψη"

            stored_type = getattr(assignment, "assignment_type", "")
            inferred_type = infer_assignment_type(assignment.subject_id, assignment.teacher_id)
            stored_type_label = editor_assignment_type(stored_type)
            assignment_type_label = stored_type_label if stored_type_label in {"A", "B"} else inferred_type

            data_rows.append(
                {
                    "_id": assignment.id,  # Hidden ID for tracking
                    "Μάθημα": get_subject_name(assignment.subject_id),
                    "Καθηγητής": get_teacher_name(assignment.teacher_id),
                    "Τύπος Ανάθεσης": assignment_type_label,
                    "Ώρες": int(assignment.hours_per_week),
                    "Στόχος": target_for_subject,
                    "Κάλυψη": coverage_status,
                }
            )

        df_overview = pd.DataFrame(data_rows)

        with st.expander("Επεξεργασία Ωρών / Διαγραφή Γραμμών", expanded=True):
            edited_df = st.data_editor(
                df_overview,
                column_config={
                    "_id": None,  # Hide ID
                    "Μάθημα": st.column_config.TextColumn("Μάθημα", help="Παράδειγμα: Μαθηματικά", disabled=True),
                    "Καθηγητής": st.column_config.TextColumn("Καθηγητής", help="Παράδειγμα: Παπαδόπουλος Νίκος", disabled=True),
                    "Τύπος Ανάθεσης": st.column_config.TextColumn("Τύπος Ανάθεσης", help="Παράδειγμα: A, B ή Any", disabled=True),
                    "Ώρες": st.column_config.NumberColumn("Ώρες", help="Παράδειγμα: 2 ή 4 ώρες την εβδομάδα", min_value=1, max_value=10, step=1),
                    "Στόχος": st.column_config.NumberColumn("Στόχος", help="Παράδειγμα: 4 ώρες/εβδομάδα", disabled=True),
                    "Κάλυψη": st.column_config.TextColumn("Κάλυψη", help="Παράδειγμα: Πλήρης, Μερική, Χωρίς κάλυψη", disabled=True),
                },
                num_rows="dynamic",
                key=f"overview_{selected_section.id}",
                use_container_width=True,
            )

            # 1. Detect pending deletions.
            current_ids_in_editor = {
                str(assignment_id).strip()
                for assignment_id in edited_df["_id"].dropna().astype(str).tolist()
                if str(assignment_id).strip()
            }
            original_ids = {a.id for a in all_section_assignments}
            deleted_ids = original_ids - current_ids_in_editor

            # 2. Detect pending hour changes. The database write happens only
            # after the explicit save button below.
            id_to_hours = {}
            parse_errors = []
            for _, row in edited_df.iterrows():
                assignment_id = str(row.get("_id", "") or "").strip()
                if not assignment_id:
                    continue
                try:
                    id_to_hours[assignment_id] = int(row["Ώρες"])
                except Exception:
                    parse_errors.append(f"Η ανάθεση {assignment_id} έχει μη έγκυρες ώρες.")

            changed_hours = {
                assignment.id
                for assignment in all_section_assignments
                if assignment.id in id_to_hours and assignment.hours_per_week != id_to_hours[assignment.id]
            }
            has_changes = bool(deleted_ids or changed_hours)

            save_col, status_col = st.columns([1.1, 2.4], gap="small")
            with save_col:
                save_assignments_clicked = st.button(
                    "💾 Αποθήκευση Αναθέσεων",
                    key=f"save_assignments_overview_{selected_section.id}",
                    type="primary" if has_changes else "secondary",
                    width="stretch",
                    disabled=bool(parse_errors),
                )
            with status_col:
                if parse_errors:
                    st.error(" ".join(parse_errors))
                elif has_changes:
                    change_parts = []
                    if changed_hours:
                        change_parts.append(f"{len(changed_hours)} αλλαγές ωρών")
                    if deleted_ids:
                        change_parts.append(f"{len(deleted_ids)} διαγραφές")
                    st.warning(
                        "Υπάρχουν μη αποθηκευμένες αλλαγές: "
                        + ", ".join(change_parts)
                        + "."
                    )
                else:
                    st.caption("Δεν υπάρχουν μη αποθηκευμένες αλλαγές στον πίνακα.")

            if save_assignments_clicked:
                if deleted_ids:
                    state_manager.data.assignments = [
                        assignment
                        for assignment in state_manager.data.assignments
                        if assignment.id not in deleted_ids
                    ]

                for assignment in state_manager.data.assignments:
                    if assignment.id in id_to_hours:
                        assignment.hours_per_week = id_to_hours[assignment.id]

                state_manager.save_data(state_manager.data)
                if has_changes:
                    st.toast("Οι αλλαγές αναθέσεων αποθηκεύτηκαν στη βάση δεδομένων.")
                else:
                    st.toast("Οι αναθέσεις συγχρονίστηκαν στη βάση δεδομένων.")
                st.rerun()
    else:
        st.info("Δεν υπάρχουν ακόμη αναθέσεις.")

    # --- SECTION WEEKLY HOURS REMAINING ---
    # Placed right below the 2nd table as requested
    total_weekly_hours = total_target_hours(valid_subject_ids)
    if is_teaching_group_section(selected_section):
        assigned_hours = sum(a.hours_per_week for a in all_section_assignments)
    else:
        assigned_hours = effective_section_hours(
            str(selected_section.id),
            state_manager.data.assignments,
            sections_by_id=build_sections_by_id(state_manager.data.sections),
            section_name_by_id=build_section_name_by_id(state_manager.data.sections),
        )
    remaining_hours = total_weekly_hours - assigned_hours

    confirm_delete_key = "confirm_clear_assignments_section_id"

    def clear_all_assignments_for_section():
        deleted_count = sum(1 for a in state_manager.data.assignments if a.section_id == selected_section.id)
        state_manager.data.assignments = [a for a in state_manager.data.assignments if a.section_id != selected_section.id]
        state_manager.save_data(state_manager.data)
        st.session_state.pop(f"overview_{selected_section.id}", None)
        st.session_state.pop(confirm_delete_key, None)
        st.toast(f"Διαγράφηκαν {deleted_count} αναθέσεις από το τμήμα {selected_section.name}.")
        st.rerun()

    title_col, action_col = st.columns([2.2, 1], gap="small")
    with title_col:
        st.markdown("### ⏳ Υπόλοιπο Ωρών Τμήματος")
    with action_col:
        if st.button("🗑️ Διαγραφή Όλων των Αναθέσεων", key=f"clear_assignments_{selected_section.id}", use_container_width=True):
            st.session_state[confirm_delete_key] = selected_section.id

    pending_delete = st.session_state.get(confirm_delete_key) == selected_section.id
    if pending_delete:
        warning_text = (
            "Επιβεβαίωση: Αν πατήσετε **OK**, θα διαγραφούν όλες οι αναθέσεις του τμήματος "
            f"**{selected_section.name}** και **δεν γίνεται αναίρεση**."
        )

        if hasattr(st, "dialog"):
            @st.dialog("⚠️ Επιβεβαίωση Διαγραφής", width="small")
            def confirm_delete_dialog():
                st.error(warning_text)
                ok_col, cancel_col = st.columns(2)
                with ok_col:
                    if st.button("OK", type="primary", use_container_width=True, key=f"confirm_ok_{selected_section.id}"):
                        clear_all_assignments_for_section()
                with cancel_col:
                    if st.button("Cancel", use_container_width=True, key=f"confirm_cancel_{selected_section.id}"):
                        st.session_state.pop(confirm_delete_key, None)
                        st.rerun()

            confirm_delete_dialog()
        else:
            st.error(warning_text)
            ok_col, cancel_col = st.columns(2)
            with ok_col:
                if st.button("OK", type="primary", use_container_width=True, key=f"confirm_ok_inline_{selected_section.id}"):
                    clear_all_assignments_for_section()
            with cancel_col:
                if st.button("Cancel", use_container_width=True, key=f"confirm_cancel_inline_{selected_section.id}"):
                    st.session_state.pop(confirm_delete_key, None)
                    st.rerun()

    if total_weekly_hours == 0:
        st.info("Δεν υπάρχουν διαθέσιμες ώρες προγράμματος για αυτό το τμήμα.")
    else:
        st.markdown(
            f"**Σύνολο Ωρών/Εβδομάδα:** `{total_weekly_hours}`  \n"
            f"**Ανατεθειμένες Ώρες:** `{assigned_hours}`  \n"
            f"**Υπόλοιπο:** `{remaining_hours}`"
        )
        if remaining_hours < 0:
            st.warning("⚠️ Έχετε υπερβεί τις ώρες του εβδομαδιαίου προγράμματος για αυτό το τμήμα.")

    # --- Excel Export ---
    if state_manager.data.teaching_requirements:
        from src.services.excel_export import export_assignments
        st.download_button(
            "📤 Εξαγωγή Αναθέσεων σε Excel",
            data=export_assignments(state_manager.data),
            file_name="assignments.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="export_assignments_btn",
        )

    st.divider()
    st.markdown("### 📥 Μαζική Εισαγωγή (Excel)")
    st.caption("Στήλες: 'section', 'subject', 'teacher', 'hours'")
    render_excel_upload_guide(
        title="Το αρχείο Excel για αναθέσεις πρέπει να έχει μία γραμμή ανά ανάθεση μαθήματος σε τμήμα.",
        required_columns=[
            ("section", "Το τμήμα σε όνομα ή κωδικό", "Α1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ ή A1"),
            ("subject", "Το μάθημα σε όνομα ή κωδικό", "Μαθηματικά ή MATH_GYM"),
            ("teacher", "Τον εκπαιδευτικό σε όνομα ή αναγνωριστικό", "Παπαδόπουλος Γιώργος ή PAPADOPOULOS_G"),
            ("hours", "Τις ώρες ανά εβδομάδα για τη συγκεκριμένη ανάθεση", "4"),
        ],
        notes=[
            "Το `section`, το `subject` και ο `teacher` πρέπει να υπάρχουν ήδη στο σύστημα πριν γίνει η εισαγωγή.",
            "Η στήλη `hours` πρέπει να περιέχει ακέραιο αριθμό.",
            "Γίνονται δεκτές και σχολικές ονομασίες όπως `Αγγλικά Α`, `Νεοελ Γλώσσα Α`, `Λογοτεχνία Α`, `Οδύσσεια`, `Γαλ-Γερμ Α`.",
            "Στα ονόματα καθηγητών επιτρέπονται μικρές αποκλίσεις γραφής, αρκεί να προκύπτει μοναδική αντιστοίχιση.",
            "Οι γραμμές με άγνωστο τμήμα, μάθημα ή εκπαιδευτικό θα εμφανιστούν ως προβληματικές στην εισαγωγή.",
        ],
        sample_lines=[
            "section,subject,teacher,hours",
            "A1,Μαθηματικά,Παπαδόπουλος Γιώργος,4",
            "Α2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ,Τεχνολογία,Ιωάννου Μαρία,1",
        ],
    )
    
    uploaded_file = st.file_uploader("Επιλέξτε αρχείο (.xlsx)", type=["xlsx"], key="curr_uploader")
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
            
            # Navigate columns
            excel_df.columns = [c.lower().strip() for c in excel_df.columns]
            required = {'section', 'subject', 'teacher', 'hours'}
            
            if not required.issubset(excel_df.columns):
                st.error(f"Λείπουν στήλες. Απαιτούνται: {required}")
            else:
                if st.button("Εισαγωγή Αναθέσεων"):
                    added = 0
                    errors = []
                    notes = []
                    skipped_duplicates = []

                    def assignment_signature(assignment: Assignment) -> tuple[str, str, str, int, str, str, str]:
                        return (
                            str(getattr(assignment, "teacher_id", "") or "").strip(),
                            str(getattr(assignment, "subject_id", "") or "").strip(),
                            str(getattr(assignment, "section_id", "") or "").strip(),
                            int(getattr(assignment, "hours_per_week", 0) or 0),
                            editor_assignment_type(str(getattr(assignment, "assignment_type", "") or "")),
                            str(getattr(assignment, "co_teacher_id", "") or "").strip(),
                            str(getattr(assignment, "room_id", "") or "").strip(),
                        )

                    existing_assignment_signatures = {
                        assignment_signature(assignment)
                        for assignment in state_manager.data.assignments
                    }
                    
                    for idx, row in excel_df.iterrows():
                        row_number = int(idx) + 2
                        s_key = str(row['section']).strip()
                        sub_key = str(row['subject']).strip()
                        t_key = str(row['teacher']).strip()

                        teacher_obj = resolve_teacher_for_import(t_key, teachers)
                        if teacher_obj is None:
                            errors.append(f"Row {row_number}: Unknown Teacher '{t_key}'")
                            continue

                        subject_obj = resolve_subject_for_import(sub_key, subjects, teacher=teacher_obj)
                        if subject_obj is None:
                            errors.append(f"Row {row_number}: Invalid Subject '{sub_key}'")
                            continue

                        section_obj = resolve_section_for_import(
                            s_key,
                            sections,
                            subject_id=subject_obj.id,
                            teacher=teacher_obj,
                        )
                        if section_obj is None:
                            errors.append(f"Row {row_number}: Invalid Section '{s_key}'")
                            continue

                        hours = int(row['hours']) if pd.notnull(row['hours']) else 2
                        new_id = f"IMP_{section_obj.id}_{subject_obj.id}_{teacher_obj.id}_{idx}"
                        inferred_type = infer_assignment_type(subject_obj.id, teacher_obj.id)
                        new_assignment = Assignment(
                            id=new_id,
                            section_id=section_obj.id,
                            subject_id=subject_obj.id,
                            teacher_id=teacher_obj.id,
                            hours_per_week=hours,
                            assignment_type=inferred_type
                        )
                        new_assignment_signature = assignment_signature(new_assignment)
                        if new_assignment_signature in existing_assignment_signatures:
                            skipped_duplicates.append(
                                f"Row {row_number}: Η ίδια ανάθεση υπάρχει ήδη για '{section_obj.id}' / '{sub_key}' / '{t_key}'."
                            )
                            continue
                        if (
                            is_two_lang_subject(str(subject_obj.id))
                            and s_key not in {str(section_obj.id), str(section_obj.name)}
                        ):
                            notes.append(
                                f"Row {row_number}: Το split μάθημα '{sub_key}' αντιστοιχίστηκε στο τμήμα '{section_obj.id}'."
                            )
                        state_manager.data.assignments.append(new_assignment)
                        existing_assignment_signatures.add(new_assignment_signature)
                        added += 1
                    
                    state_manager.save_data(state_manager.data)
                    st.success(f"Προστέθηκαν {added} αναθέσεις!")
                    if skipped_duplicates:
                        st.info("\n".join(f"- {note}" for note in skipped_duplicates))
                    if notes:
                        st.info("\n".join(f"- {note}" for note in notes))
                    if errors:
                        st.warning(f"Προβλήματα ({len(errors)}):")
                        st.write(errors)
                    st.rerun()
 
        except Exception as e:
            st.error(f"Error: {e}")
