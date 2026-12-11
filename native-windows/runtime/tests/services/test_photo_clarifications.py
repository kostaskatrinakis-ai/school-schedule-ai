import json
from copy import deepcopy

import pytest

from src.data_models import SchoolScheduleInput
from src.services.photo_import_clarifications import current_clarification
from src.services.photo_import_models import PhotoExtraction
from src.services.photo_import_service import PhotoImportService


class Engine:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def run_streamed(self, prompt, **kwargs):
        self.calls.append(prompt)
        yield {"type": "chunk", "content": json.dumps(self.result, ensure_ascii=False)}


def setup(tmp_path):
    (tmp_path / "school_data.json").write_text(SchoolScheduleInput().model_dump_json())
    api = PhotoImportService(tmp_path)
    data = dict(
        teachers=[dict(name=name, evidence=name, certain=False) for name in ("Θολό Ελένη", "Άλλο Μαρία")],
        assignments=[dict(teacher=name, subject=subject, sections=[section], hours_per_section=2,
                          total_hours=2, evidence=f"{section} {subject} 2", certain=False)
                     for name, subject, section in (("Θολό Ελένη", "Ιστορία", "Α1"),
                                                   ("Θολό Ελένη", "Γλώσσα", "Α2"),
                                                   ("Άλλο Μαρία", "Φυσική", "Β1"))],
        rules=[dict(teacher="Θολό Ελένη", kind="working_days", value=3, evidence="3 ημέρες", certain=False)],
        questions=["Ποια είναι η σωστή γραφή του ονόματος Θολό Ελένη;"])
    preview = api.preview(PhotoExtraction.model_validate(data))["preview"]
    return api, preview


def scope_for(api, preview):
    draft = api._read_draft(preview["token"])
    question = current_clarification(draft)
    refs = set(question["record_refs"])
    scope = {key: [deepcopy(record) for index, record in enumerate(draft["extraction"][key])
                   if f"{key}:{index}" in refs] for key in ("teachers", "assignments", "rules", "questions")}
    return draft, question, scope


def test_one_name_question_groups_all_related_rows_and_duplicate_question(tmp_path):
    api, preview = setup(tmp_path)
    assert len(preview["clarifications"]) == 2
    _, current, scope = scope_for(api, preview)
    assert current["teacher_name"] == "Θολό Ελένη"
    assert len(scope["assignments"]) == 2 and len(scope["rules"]) == 1
    assert len(scope["questions"]) == 1
    assert all("Άλλο" not in row["title"] for row in current["rows"])


def test_name_answer_updates_related_rows_only_and_advances(tmp_path):
    api, preview = setup(tmp_path)
    original, question, scope = scope_for(api, preview)
    before = api.data_path.read_bytes()
    for collection in ("teachers", "assignments", "rules"):
        for record in scope[collection]:
            record["name" if collection == "teachers" else "teacher"] = "Καθαρό Ελένη"
            record["certain"] = True
    scope["questions"] = []
    # Even a misbehaving model must not change teaching hours while fixing a name.
    scope["assignments"][0]["hours_per_section"] = 9
    engine = Engine(scope)
    result = api.run("photo-refine", {"token": preview["token"], "clarification_id": question["id"],
                                     "prompt": "Καθαρό Ελένη"}, engine)["preview"]
    updated = api._read_draft(result["token"])["extraction"]
    assert updated["assignments"][0]["teacher"] == "Καθαρό Ελένη"
    assert updated["assignments"][0]["hours_per_section"] == 2
    assert updated["assignments"][2] == original["extraction"]["assignments"][2]
    assert updated["teachers"][1] == original["extraction"]["teachers"][1]
    assert current_clarification(api._read_draft(result["token"]))["teacher_name"] == "Άλλο Μαρία"
    assert "Ποιο είναι το σωστό ονοματεπώνυμο" in engine.calls[0]
    assert "Άλλο Μαρία" not in engine.calls[0]
    assert api.data_path.read_bytes() == before


def test_ambiguous_answer_keeps_current_question(tmp_path):
    api, preview = setup(tmp_path)
    _, question, scope = scope_for(api, preview)
    result = api.run("photo-refine", {"token": preview["token"], "prompt": "Δεν ξέρω"}, Engine(scope))["preview"]
    assert current_clarification(api._read_draft(result["token"]))["id"] == question["id"]
    assert result["ready_count"] == 0


def test_wrong_question_id_is_rejected_before_model_call(tmp_path):
    api, preview = setup(tmp_path)
    engine = Engine({})
    with pytest.raises(ValueError, match="ερώτηση άλλαξε"):
        api.run("photo-refine", {"token": preview["token"], "clarification_id": "outdated", "prompt": "Ελένη"}, engine)
    assert engine.calls == []


def test_defer_moves_to_next_without_answering_or_changing_school(tmp_path):
    api, preview = setup(tmp_path)
    original = api.data_path.read_bytes()
    first = preview["clarifications"][0]["id"]
    api.run("photo-defer", {"token": preview["token"], "clarification_id": first})
    draft = api._read_draft(preview["token"])
    assert current_clarification(draft)["teacher_name"] == "Άλλο Μαρία"
    refreshed = api.run("photo-recheck", {"token": preview["token"]})["preview"]
    assert first in refreshed["deferred_ids"]
    api.run("photo-defer", {"token": refreshed["token"]})
    draft = api._read_draft(refreshed["token"])
    assert current_clarification(draft) is None
    with pytest.raises(ValueError, match="ενεργή ερώτηση"):
        api.run("photo-refine", {"token": refreshed["token"], "prompt": "κάτι"}, Engine({}))
    resumed = api.run("photo-resume", {"token": refreshed["token"]})["preview"]
    assert resumed["deferred_ids"] == []
    assert current_clarification(api._read_draft(resumed["token"]))["id"] == first
    assert api.data_path.read_bytes() == original


def test_name_answer_cannot_insert_extra_assignments(tmp_path):
    api, preview = setup(tmp_path)
    _, _, scope = scope_for(api, preview)
    scope["assignments"].append(deepcopy(scope["assignments"][0]))
    with pytest.raises(ValueError, match="άλλες εγγραφές"):
        api.run("photo-refine", {"token": preview["token"], "prompt": "Ελένη"}, Engine(scope))
    assert api._draft_path(preview["token"]).is_file()


def test_hours_answer_changes_only_current_assignment_then_moves_on(tmp_path):
    api, _ = setup(tmp_path)
    data = {"assignments": [dict(teacher="Καθαρό Ελένη", subject="Ιστορία", sections=[section],
                                hours_per_section=None, total_hours=None, evidence=f"{section} ώρες;", certain=True)
                            for section in ("Α1", "Α2")]}
    preview = api.preview(PhotoExtraction.model_validate(data))["preview"]
    original, question, scope = scope_for(api, preview)
    scope["assignments"][0]["hours_per_section"] = 3
    scope["assignments"][0]["total_hours"] = 3
    result = api.run("photo-refine", {"token": preview["token"], "clarification_id": question["id"],
                                     "prompt": "3 ώρες"}, Engine(scope))["preview"]
    updated = api._read_draft(result["token"])
    assert updated["extraction"]["assignments"][0]["hours_per_section"] == 3
    assert updated["extraction"]["assignments"][1] == original["extraction"]["assignments"][1]
    assert "Α2" in current_clarification(updated)["title"]


def test_deferred_record_stays_deferred_when_unrelated_records_change_index(tmp_path):
    api, preview = setup(tmp_path)
    data = api._read_draft(preview["token"])["extraction"]
    data["rules"] = [dict(teacher="Καθαρό Ελένη", kind="consecutive", value=2, certain=True, evidence="δίωρο συνεχόμενο")]
    first = api.preview(PhotoExtraction.model_validate(data))["preview"]
    question = next(c for c in first["clarifications"] if c["title"].startswith("Περιορισμός"))
    data["rules"].insert(0, dict(teacher="Καθαρό Ελένη", kind="max_period", value=5, certain=True, evidence="μέχρι 5η"))
    second = api.preview(PhotoExtraction.model_validate(data), deferred_ids=[question["id"]])["preview"]
    assert second["deferred_ids"] == [question["id"]]
