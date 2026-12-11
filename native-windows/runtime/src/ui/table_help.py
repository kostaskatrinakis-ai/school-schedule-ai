from __future__ import annotations

import streamlit as st
from typing import Optional


def help_text(example: str, note: str = "") -> str:
    message = f"Παράδειγμα: {example}"
    if note:
        message = f"{message}. {note}"
    return message


def render_excel_upload_guide(
    *,
    title: str,
    required_columns: list[tuple[str, str, str]],
    optional_columns: Optional[list[tuple[str, str, str]]] = None,
    notes: Optional[list[str]] = None,
    sample_lines: Optional[list[str]] = None,
) -> None:
    with st.expander("Οδηγίες Excel", expanded=False):
        st.markdown(f"**{title}**")

        st.markdown("**Υποχρεωτικές στήλες**")
        for column_name, description, example in required_columns:
            st.markdown(f"- `{column_name}`: {description}. Παράδειγμα: `{example}`")

        if optional_columns:
            st.markdown("**Προαιρετικές στήλες**")
            for column_name, description, example in optional_columns:
                st.markdown(f"- `{column_name}`: {description}. Παράδειγμα: `{example}`")

        if notes:
            st.markdown("**Σημαντικές σημειώσεις**")
            for note in notes:
                st.markdown(f"- {note}")

        if sample_lines:
            st.markdown("**Παράδειγμα δομής αρχείου**")
            st.code("\n".join(sample_lines), language="text")


def day_schedule_column_config(section_names: list[str]) -> dict[str, object]:
    config: dict[str, object] = {
        "Ώρα": st.column_config.TextColumn(
            "Ώρα",
            help=help_text("1", "Βάλτε τη διδακτική ώρα της ημέρας, π.χ. 1, 2, 3"),
            disabled=True,
        )
    }
    for section_name in section_names:
        config[section_name] = st.column_config.TextColumn(
            section_name,
            help=help_text(
                "Μαθηματικά (Παπαδόπουλος)",
                "Για split γλώσσας μπορεί να εμφανιστεί και ως Γαλλικά [FR] (Ιωάννου)",
            ),
            disabled=True,
        )
    return config


def curriculum_summary_column_config() -> dict[str, object]:
    return {
        "Μάθημα": st.column_config.TextColumn(
            "Μάθημα",
            help=help_text("Μαθηματικά", "Το μάθημα για το οποίο βλέπετε κάλυψη ωρών"),
            disabled=True,
        ),
        "Ώρες/Εβδ.": st.column_config.NumberColumn(
            "Ώρες/Εβδ.",
            help=help_text("4", "Ο στόχος ωρών ανά εβδομάδα για το μάθημα"),
            disabled=True,
        ),
        "Κάλυψη": st.column_config.TextColumn(
            "Κάλυψη",
            help=help_text("Πλήρης", "Άλλες τιμές: Μερική, Χωρίς κάλυψη"),
            disabled=True,
        ),
    }


def upload_preview_column_config(columns: list[str]) -> dict[str, object]:
    known = {
        "id": help_text("A1 ή MATH_GYM ή PAPADOPOULOS_N", "Βάλτε τον βασικό κωδικό της γραμμής"),
        "name": help_text("Α1 Γενικής ή Μαθηματικά ή Παπαδόπουλος Νίκος", "Το εμφανιζόμενο όνομα"),
        "specialty": help_text("ΠΕ04.01", "Η ειδικότητα του εκπαιδευτικού"),
        "max_weekly_hours": help_text("23", "Οι μέγιστες ώρες ανά εβδομάδα"),
        "section": help_text("A1", "Το τμήμα στο οποίο ανήκει η εγγραφή"),
        "subject": help_text("Μαθηματικά ή MATH_GYM", "Το μάθημα σε όνομα ή κωδικό"),
        "teacher": help_text("Παπαδόπουλος Νίκος ή PAPADOPOULOS_N", "Ο εκπαιδευτικός σε όνομα ή κωδικό"),
        "hours": help_text("2", "Οι ώρες ανά εβδομάδα"),
        "grade": help_text("1 ή A", "Η τάξη του τμήματος"),
        "count": help_text("24", "Αριθμός μαθητών"),
    }
    config: dict[str, object] = {}
    for column in columns:
        config[column] = st.column_config.TextColumn(
            str(column),
            help=known.get(str(column).lower(), help_text("Συμπληρώστε τιμή συμβατή με τη στήλη")),
            disabled=True,
        )
    return config
