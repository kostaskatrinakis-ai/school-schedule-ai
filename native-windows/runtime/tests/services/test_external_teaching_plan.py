"""The unified school form either saves the whole weekly plan or changes nothing."""
from copy import deepcopy

import pytest

from src.data_models import SchoolScheduleInput, Teacher, TeacherConstraint
from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherTravel
from src.services.external_school_calendar import external_calendar
from src.services.external_school_service import apply_external_action, external_school_command


class MemoryManager:
    def __init__(self):
        self.data = SchoolScheduleInput(
            teachers=[Teacher(id="T", name="Εκπαιδευτικός", max_weekly_hours=20)],
            days=["Monday", "Tuesday"], periods_per_day=7)
        self.saved = 0

    def save_data(self, data):
        self.saved += 1
        self.data = data


def plan(**school_options):
    return {"school": {"id": "OTHER", "name": "Δεύτερο σχολείο", "co_located": True,
                       "travel_periods": 0, "details_known": True, **school_options},
            "commitments": [{"id": "MON", "teacher_id": "T", "school_id": "OTHER",
                             "day": "Monday", "periods": [3, 4]},
                            {"id": "TUE", "teacher_id": "T", "school_id": "OTHER",
                             "day": "Tuesday", "periods": [1, 2]}]}


def save(manager, payload):
    return external_school_command("save-external-teaching-plan", payload, state_manager=manager)


def test_new_school_and_multiple_days_saved_once_without_changing_local_load():
    manager = MemoryManager()
    response = save(manager, plan())
    assert response["status"] == "ok", response
    assert manager.saved == 1
    assert len(manager.data.external_schools) == 1
    assert len(manager.data.external_teaching) == 2
    assert manager.data.teachers[0].max_weekly_hours == 20
    assert not manager.data.assignments
    assert "επόμενο υπολογισμό" in response["message"]
    assert not external_calendar(manager.data)["T", "Monday"]["travel"]


@pytest.mark.parametrize("mutation", [
    lambda p: p["commitments"][1].update(periods=[8]),
    lambda p: p["commitments"][1].update(day="Friday"),
    lambda p: p["commitments"][1].update(teacher_id="missing"),
    lambda p: p["commitments"][1].update(school_id="missing"),
    lambda p: p["commitments"][1].update(id="MON"),
    lambda p: p["commitments"][1].update(day="Monday", periods=[3]),
    lambda p: p.update(commitments=[]),
    lambda p: p["school"].update(co_located=False, travel_periods=0),
    lambda p: p["school"].update(co_located=True, travel_periods=1),
    lambda p: p.update(replace_unavailability="true"),
])
def test_invalid_plan_never_saves_school_or_first_valid_day(mutation):
    manager = MemoryManager()
    payload = plan()
    mutation(payload)
    before = manager.data.model_dump_json()
    response = save(manager, payload)
    assert response["status"] == "error", response
    assert manager.saved == 0
    assert manager.data.model_dump_json() == before
    with pytest.raises(ValueError):
        apply_external_action(manager.data, "save-external-teaching-plan", payload)
    assert manager.data.model_dump_json() == before


def test_remote_school_reserves_travel_and_colocation_preserves_manual_travel():
    manager = MemoryManager()
    manager.data.teacher_travel = [TeacherTravel(id="MANUAL", teacher_id="T", day="Monday", periods=[7])]
    assert save(manager, plan(co_located=False, travel_periods=1))["status"] == "ok"
    cell = external_calendar(manager.data)["T", "Monday"]
    assert cell["travel"] == {2, 5, 7}
    payload = plan()
    assert save(manager, payload)["status"] == "ok"
    cell = external_calendar(manager.data)["T", "Monday"]
    assert cell["travel"] == {7}
    assert cell["manual_travel"] == {7}


def test_edit_preserves_unknown_all_day_exclusions_and_other_days():
    manager = MemoryManager()
    assert save(manager, plan())["status"] == "ok"
    payload = plan()
    payload["commitments"] = [{"id": "MON", "teacher_id": "T", "school_id": "OTHER",
                               "day": "Monday", "all_day": True, "teaching_hours_known": False,
                               "periods": [], "excluded_periods": [6, 7]}]
    tuesday_before = manager.data.external_teaching[1].model_dump_json()
    assert save(manager, payload)["status"] == "ok"
    assert len(manager.data.external_teaching) == 2
    assert next(row for row in manager.data.external_teaching if row.id == "TUE").model_dump_json() == tuesday_before
    cell = external_calendar(manager.data)["T", "Monday"]
    assert cell["blocked"] == {1, 2, 3, 4, 5}
    assert not cell["teaching"]
    assert not cell["complete"]


def test_failed_second_day_does_not_convert_existing_unavailability():
    manager = MemoryManager()
    manager.data.constraints = [TeacherConstraint(id="OFF", teacher_id="T", constraint_type="unavailable",
                                                 day="Monday", periods=[3, 4], is_hard=True)]
    payload = plan()
    payload["replace_unavailability"] = True
    payload["commitments"][1]["periods"] = [8]
    before = manager.data.model_dump_json()
    assert save(manager, payload)["status"] == "error"
    assert manager.data.model_dump_json() == before
    payload["commitments"][1]["periods"] = [1, 2]
    assert save(manager, payload)["status"] == "ok"
    assert not manager.data.constraints


def test_school_change_is_rejected_if_it_breaks_another_teachers_transfer():
    manager = MemoryManager()
    manager.data.teachers.append(Teacher(id="T2", name="Δεύτερος εκπαιδευτικός", max_weekly_hours=20))
    assert save(manager, plan())["status"] == "ok"
    manager.data.external_schools.append(ExternalSchool(id="THIRD", name="Τρίτο σχολείο"))
    manager.data.external_teaching.extend([
        ExternalTeaching(id="A", teacher_id="T2", school_id="OTHER", day="Monday", periods=[2]),
        ExternalTeaching(id="B", teacher_id="T2", school_id="THIRD", day="Monday", periods=[3])])
    before = manager.data.model_dump_json()
    response = save(manager, plan(co_located=False, travel_periods=1))
    assert response["status"] == "error"
    assert manager.data.model_dump_json() == before
    assert manager.saved == 1


def test_existing_record_cannot_be_reassigned_to_different_teacher():
    manager = MemoryManager()
    assert save(manager, plan())["status"] == "ok"
    manager.data.teachers.append(Teacher(id="T2", name="Δεύτερος εκπαιδευτικός", max_weekly_hours=20))
    payload = deepcopy(plan())
    for row in payload["commitments"]:
        row["teacher_id"] = "T2"
    assert save(manager, payload)["status"] == "error"
    assert {row.teacher_id for row in manager.data.external_teaching} == {"T"}


def test_known_full_day_teaching_can_reserve_excluded_slot_for_travel():
    manager = MemoryManager()
    payload = plan(co_located=False, travel_periods=1)
    payload["commitments"] = [{"id": "MON", "teacher_id": "T", "school_id": "OTHER",
                               "day": "Monday", "periods": [3], "all_day": True,
                               "teaching_hours_known": True, "excluded_periods": [2]}]
    assert save(manager, payload)["status"] == "ok"
    cell = external_calendar(manager.data)["T", "Monday"]
    assert cell["teaching"] == {3}
    assert cell["travel"] == {2}
    payload["commitments"][0].update(periods=[], teaching_hours_known=False)
    assert save(manager, payload)["status"] == "ok"
    assert not external_calendar(manager.data)["T", "Monday"]["travel"]


def existing_week_payload(manager):
    payload = plan()
    payload["original_commitments"] = [row.model_dump(mode="json") for row in manager.data.external_teaching
                                       if row.teacher_id == "T" and row.school_id == "OTHER"]
    payload["original_school"] = next(row.model_dump(mode="json") for row in manager.data.external_schools if row.id == "OTHER")
    return payload


def test_split_grid_entries_update_as_one_week_without_duplicate_hours():
    manager = MemoryManager()
    manager.data.external_schools = [ExternalSchool(id="OTHER", name="Δεύτερο σχολείο")]
    manager.data.external_teaching = [
        ExternalTeaching(id="SLOT1", teacher_id="T", school_id="OTHER", day="Monday", periods=[3]),
        ExternalTeaching(id="SLOT2", teacher_id="T", school_id="OTHER", day="Monday", periods=[4]),
        ExternalTeaching(id="SLOT3", teacher_id="T", school_id="OTHER", day="Tuesday", periods=[1]),
        ExternalTeaching(id="SLOT4", teacher_id="T", school_id="OTHER", day="Tuesday", periods=[2])]
    payload = existing_week_payload(manager)
    payload["school"].update(co_located=False, travel_periods=1)
    assert save(manager, payload)["status"] == "ok"
    assert manager.saved == 1
    assert len(manager.data.external_teaching) == 2
    assert external_calendar(manager.data)["T", "Monday"]["teaching"] == {3, 4}
    assert external_calendar(manager.data)["T", "Tuesday"]["travel"] == {3}
    # A repeat from an old open form is rejected, never appended a second time.
    before = manager.data.model_dump_json()
    assert save(manager, payload)["status"] == "error"
    assert manager.data.model_dump_json() == before


@pytest.mark.parametrize("change", ["add", "delete", "hours", "school"])
def test_stale_week_or_school_snapshot_never_overwrites_later_edits(change):
    manager = MemoryManager()
    assert save(manager, plan())["status"] == "ok"
    payload = existing_week_payload(manager)
    if change == "add":
        manager.data.external_teaching.append(ExternalTeaching(id="LATER", teacher_id="T", school_id="OTHER", day="Monday", periods=[7]))
    elif change == "delete":
        manager.data.external_teaching.pop()
    elif change == "hours":
        manager.data.external_teaching[0].periods = [5]
    else:
        manager.data.external_schools[0].name = "Νεότερο όνομα σχολείου"
    before = manager.data.model_dump_json()
    response = save(manager, payload)
    assert response["status"] == "error"
    assert "Άνοιξε ξανά" in response["errors"][0]
    assert manager.saved == 1
    assert manager.data.model_dump_json() == before


def test_completing_unknown_school_does_not_assign_other_teachers_to_that_campus():
    manager = MemoryManager()
    assert save(manager, plan())["status"] == "ok"
    unknown = ExternalSchool(id="OTHER", name="Άλλο σχολείο", details_known=False, co_located=False)
    manager.data.external_schools = [unknown]
    manager.data.teachers.append(Teacher(id="T2", name="Δεύτερος εκπαιδευτικός", max_weekly_hours=20))
    untouched = ExternalTeaching(id="UNRELATED", teacher_id="T2", school_id="OTHER", day="Monday", periods=[3])
    manager.data.external_teaching.append(untouched)
    payload = existing_week_payload(manager)
    response = save(manager, payload)
    assert response["status"] == "ok", response
    assert next(row for row in manager.data.external_teaching if row.id == "UNRELATED") == untouched
    assert next(s for s in manager.data.external_schools if s.id == "OTHER") == unknown
    current = [row for row in manager.data.external_teaching if row.teacher_id == "T"]
    assert {row.id for row in current} == {"MON", "TUE"}
    assert len({row.school_id for row in current}) == 1
    assert current[0].school_id != "OTHER"
    concrete = next(s for s in manager.data.external_schools if s.id == current[0].school_id)
    assert concrete.details_known and concrete.co_located


def test_unknown_school_cannot_be_confirmed_globally_through_secondary_editor():
    manager = MemoryManager()
    assert save(manager, plan())["status"] == "ok"
    manager.data.external_schools[0] = ExternalSchool(id="OTHER", name="Άλλο σχολείο", details_known=False, co_located=False)
    before = manager.data.model_dump_json()
    response = external_school_command("save-external-school", {"school": plan()["school"]}, state_manager=manager)
    assert response["status"] == "error"
    assert "Σχολείο & ώρες" in response["errors"][0]
    assert manager.data.model_dump_json() == before


def test_complex_week_metadata_update_preserves_full_day_unknown_and_exclusions():
    manager = MemoryManager()
    assert save(manager, plan())["status"] == "ok"
    manager.data.external_teaching[0] = ExternalTeaching(
        id="MON", teacher_id="T", school_id="OTHER", day="Monday", all_day=True,
        teaching_hours_known=False, periods=[], excluded_periods=[6, 7])
    payload = existing_week_payload(manager)
    payload["commitments"] = deepcopy(payload["original_commitments"])
    payload["school"]["name"] = "Συμπληρωμένο σχολείο"
    before = [r.model_dump_json() for r in manager.data.external_teaching]
    assert save(manager, payload)["status"] == "ok"
    assert [r.model_dump_json() for r in manager.data.external_teaching] == before


def test_genuine_other_school_conflict_is_human_readable_and_does_not_save():
    manager = MemoryManager()
    assert save(manager, plan())["status"] == "ok"
    payload = existing_week_payload(manager)
    manager.data.external_schools.append(ExternalSchool(id="THIRD", name="Τρίτο σχολείο"))
    manager.data.external_teaching.append(ExternalTeaching(id="OTHER_DAY", teacher_id="T", school_id="THIRD", day="Monday", periods=[6]))
    payload["commitments"][0]["periods"] = [6]
    before = manager.data.model_dump_json()
    response = save(manager, payload)
    assert response["status"] == "error"
    message = response["errors"][0]
    assert all(label in message for label in ["Εκπαιδευτικός", "Δευτέρα", "6η ώρα", "Δεύτερο σχολείο", "Τρίτο σχολείο"])
    assert "Monday" not in message and "OTHER_DAY" not in message
    assert manager.data.model_dump_json() == before


def test_weekly_replacement_cannot_steal_record_from_another_school():
    manager = MemoryManager()
    assert save(manager, plan())["status"] == "ok"
    manager.data.external_schools.append(ExternalSchool(id="THIRD", name="Τρίτο σχολείο"))
    manager.data.external_teaching.append(ExternalTeaching(id="UNRELATED", teacher_id="T", school_id="THIRD", day="Monday", periods=[6]))
    payload = existing_week_payload(manager)
    payload["commitments"][0]["id"] = "UNRELATED"
    before = manager.data.model_dump_json()
    assert save(manager, payload)["status"] == "error"
    assert manager.data.model_dump_json() == before
