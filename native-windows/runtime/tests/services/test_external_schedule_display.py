"""External overlays preserve local lessons, load and Excel import boundaries."""
from io import BytesIO

from openpyxl import load_workbook

from src.domain.external_school import ExternalSchool, ExternalTeaching
from src.services.external_schedule_display import external_teacher_slots
from src.services.schedule_excel_views import export_schedule_views
from tests.services.test_schedule_excel_views import sample


def school_with_external(**fields):
    data = sample()
    data.external_schools = [ExternalSchool(id="EXT", name="3ο Γυμνάσιο")]
    data.external_teaching = [ExternalTeaching(id="H", teacher_id="T1", school_id="EXT",
        day="Wednesday", periods=[1], **fields)]
    return data


def test_teacher_excel_shows_school_subject_section_in_both_modes_without_local_changes():
    data = school_with_external(subject_name="Μαθηματικά", section_name="Γ2")
    before = data.model_dump(mode="json")
    book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
    for name, cell in [("Συνολικό Εκπαιδευτικών", "B6"), ("Κ Teacher   one", "B5"),
                       ("Σ Κ Teacher   one", "B5")]:
        actual = book[name][cell]
        for label in ["Άλλο σχολείο", "3ο Γυμνάσιο", "Μαθηματικά", "Γ2"]:
            assert label in actual.value
        assert actual.font.italic and actual.font.color.rgb == "00666666"
        assert actual.fill.fgColor.rgb == "00EDEEF1"
        assert "Γ2" in actual.comment.text
        assert "άλλο σχολείο" in book[name]["A3"].value
    for name in ["Τ Α1", "Τ Α2", "Συνολικό Εβδομάδας"]:
        assert not any("3ο Γυμνάσιο" in str(cell.value) for row in book[name] for cell in row)
    assert data.model_dump(mode="json") == before


def test_missing_optional_details_still_show_fixed_external_hours():
    data = school_with_external()
    overlays = external_teacher_slots(data)
    assert overlays["T1", "Wednesday", 1][0]["external_kind"] == "teaching"
    book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
    text = book["Κ Teacher   one"]["B5"].value
    assert "Άλλο σχολείο" in text and "3ο Γυμνάσιο" in text
    assert "None" not in text


def test_full_day_distinguishes_actual_teaching_and_reservation_and_exclusions():
    data = school_with_external(all_day=True, excluded_periods=[2], subject_name="Φυσική", section_name="Γ1")
    overlays = external_teacher_slots(data)
    assert ("T1", "Wednesday", 2) not in overlays
    assert overlays["T1", "Wednesday", 1][0]["subject"] == "Φυσική"
    data.external_teaching[0].excluded_periods = []
    reservation = external_teacher_slots(data)["T1", "Wednesday", 2][0]
    assert reservation["external_kind"] == "reservation"
    assert reservation["subject"] == reservation["section"] == ""


def test_unknown_whole_day_never_fabricates_teaching_or_optional_details():
    data = school_with_external()
    data.external_teaching = [ExternalTeaching(id="D", teacher_id="T1", school_id="EXT", day="Friday",
        all_day=True, teaching_hours_known=False, subject_name="Δεν αφορά συγκεκριμένη ώρα", section_name="Γ3")]
    overlays = external_teacher_slots(data)
    assert len(overlays) == 2
    assert all(row[0]["external_kind"] == "reservation" and not row[0]["subject"] for row in overlays.values())


def test_conflicting_local_and_external_lessons_both_remain_visible():
    data = school_with_external(subject_name="Εξωτερικό μάθημα", section_name="Εξωτερικό τμήμα")
    data.external_teaching[0].day = data.schedule_frame.days[1]
    data.external_teaching[0].periods = [2]
    book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
    cell = book["Κ Teacher   one"]["C6"]
    assert "Σύμπτωση" in cell.value and "Γαλλικά" in cell.value
    assert "Εξωτερικό μάθημα" in cell.value and "Εξωτερικό τμήμα" in cell.value
    assert not cell.font.italic


def test_selected_day_projection_does_not_leak_other_days_or_create_assignments():
    data = school_with_external(subject_name="Φυσική", section_name="Γ1")
    data.schedule_frame.days = [data.schedule_frame.days[1]]
    assert not external_teacher_slots(data)


def test_editable_export_keeps_local_import_sheet_separate_from_external_reference():
    from src.services.excel_export import export_schedule_editable
    data = school_with_external(subject_name="Μαθηματικά", section_name="Γ2")
    book = load_workbook(BytesIO(export_schedule_editable(data, data.base_schedule)))
    assert book.sheetnames[:2] == ["Πρόγραμμα", "Άλλα σχολεία"]
    assert book["Πρόγραμμα"].max_row == 1 + len(data.base_schedule.entries())
    assert not any("Άλλο σχολείο" in str(cell.value) for row in book["Πρόγραμμα"] for cell in row)
    assert book['Άλλα σχολεία']['E5'].value == 'Μαθηματικά'
    assert book['Άλλα σχολεία']['F5'].value == 'Γ2'
    assert book['Άλλα σχολεία']['E5'].font.italic


def test_emergency_excel_includes_only_selected_day_external_lessons():
    from src.data_models import EmergencyPlan
    from src.services.emergency_excel import export_emergency_plan
    data = school_with_external(subject_name="Μαθηματικά", section_name="Γ2")
    data.external_teaching.append(ExternalTeaching(id="OTHER_DAY", teacher_id="T1", school_id="EXT", day="Friday", periods=[1], subject_name="Δεν ανήκει στην ημέρα"))
    before = data.model_dump(mode="json")
    plan = EmergencyPlan(id="DAY", day="Wednesday", repaired_schedule=data.base_schedule)
    book = load_workbook(BytesIO(export_emergency_plan(data, plan)))
    text = book['Κ Teacher   one']['B5'].value
    assert 'Άλλο σχολείο' in text and 'Μαθηματικά' in text and 'Γ2' in text
    assert not any('Δεν ανήκει στην ημέρα' in str(cell.value) for sheet in book for row in sheet for cell in row)
    assert data.model_dump(mode="json") == before
