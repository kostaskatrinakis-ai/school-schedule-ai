import json
from copy import deepcopy

import pytest
from pydantic import ValidationError

from src.data_models import SchoolScheduleInput
from src.services.photo_import_extractor import extract_photo
from src.services.photo_import_models import PhotoExtraction
from src.services.photo_import_planner import plan_import
from src.services.photo_import_service import PhotoImportService


def extraction(**changes):
    record = dict(teacher="Δοκιμή Μαρίνα", subject="Γλώσσα", sections=["Α1", "Α2", "Α3"],
                  hours_per_section=2, total_hours=6, evidence="Α1 Α2 Α3 Γλώσσα 3×2=6", certain=True)
    record.update(changes)
    return PhotoExtraction.model_validate({"assignments": [record]})


def school():
    return SchoolScheduleInput().model_dump(mode="json")


def service(tmp_path):
    (tmp_path / "school_data.json").write_text(json.dumps(school()), encoding="utf-8")
    return PhotoImportService(tmp_path)


def test_group_hours_are_per_section_and_preview_has_no_side_effects(tmp_path):
    api = service(tmp_path)
    before = api.data_path.read_bytes()
    preview = api.preview(extraction())["preview"]
    assert api.data_path.read_bytes() == before
    assert preview["counts"]["teaching_requirements"] == 3
    assert preview["counts"]["sections"] == 3
    result = api.run("photo-apply", {"token": preview["token"]})
    assert result["saved"] is True
    saved = json.loads(api.data_path.read_text())
    assert [r["hours_per_week"] for r in saved["teaching_requirements"]] == [2, 2, 2]
    assert (tmp_path / "app_data.sqlite3").is_file()
    assert (api.drafts / "backups" / (preview["token"] + ".json")).is_file()


def test_reimport_matches_accents_order_and_latin_sections():
    first = plan_import(school(), extraction())
    repeated = plan_import(first["candidate"], extraction(teacher="Μαρινα Δοκιμη", sections=["A1", "A2", "A3"]))
    assert repeated["ready_count"] == 0
    assert repeated["rows"][0]["status"] == "existing"


@pytest.mark.parametrize("changes", [dict(total_hours=18), dict(hours_per_section=None),
                                     dict(sections=["Α1", "A1", "Α3"]), dict(certain=False)])
def test_invalid_or_unclear_group_is_not_partially_added(changes):
    result = plan_import(school(), extraction(**changes))
    assert result["ready_count"] == 0
    assert result["candidate"]["teachers"] == []
    assert result["review_count"] == 1


def test_existing_conflicting_hours_and_other_teacher_are_preserved():
    first = plan_import(school(), extraction())
    for changed in (extraction(hours_per_section=3, total_hours=9), extraction(teacher="Παραδείγματος Ελένη")):
        result = plan_import(first["candidate"], changed)
        assert result["candidate"] == first["candidate"]
        assert result["review_count"] == 1


def test_conflicts_inside_same_photo_never_choose_first_row():
    records = extraction().model_dump()
    records["assignments"].append(extraction(hours_per_section=3, total_hours=9).assignments[0].model_dump())
    result = plan_import(school(), PhotoExtraction.model_validate(records))
    assert result["ready_count"] == 0
    assert result["review_count"] == 2


def test_similar_teacher_requires_clarification_not_duplicate():
    data = school()
    data["teachers"] = [{"id": "T", "name": "Αμυγδαλοπούλου Εύη", "max_weekly_hours": 23}]
    result = plan_import(data, extraction(teacher="Αμυγδαλοπούλου Ευδοκία"))
    assert result["ready_count"] == 0
    assert "Εύη" in result["rows"][0]["detail"]


def test_common_first_name_does_not_prevent_new_teacher():
    data = school()
    data["teachers"] = [{"id": "T", "name": "Δρυμώνου Μαρία", "max_weekly_hours": 23}]
    result = plan_import(data, extraction(teacher="Σπαθάκη Μαρία"))
    assert result["counts"]["teachers"] == 1


def test_subject_alias_matches_existing_subject():
    data = school()
    data["subjects"] = [{"id": "LANG", "name": "Νεοελληνική Γλώσσα", "is_lab": False}]
    result = plan_import(data, extraction())
    assert result["counts"]["subjects"] == 0
    assert result["candidate"]["teaching_requirements"][0]["subject_id"] == "LANG"


def test_constraints_preserve_day_scope_and_unsupported_notes():
    data = extraction().model_dump()
    data["rules"] = [dict(teacher="Δοκιμή Μαρίνα", kind="max_period", value=5,
                          day="Tuesday", certain=True, evidence="Τρίτη μέχρι 5η"),
                     dict(teacher="Δοκιμή Μαρίνα", kind="consecutive", value=2,
                          certain=True, evidence="δίωρο συνεχόμενο")]
    result = plan_import(school(), PhotoExtraction.model_validate(data))
    assert result["counts"]["constraints"] == 1
    assert result["candidate"]["constraints"][0]["day"] == "Tuesday"
    assert result["review_count"] == 1


def test_stale_preview_cannot_overwrite_new_school_changes(tmp_path):
    api = service(tmp_path)
    token = api.preview(extraction())["preview"]["token"]
    data = json.loads(api.data_path.read_text())
    data["school_name"] = "Νεότερο όνομα"
    api.data_path.write_text(json.dumps(data))
    result = api.run("photo-apply", {"token": token})
    assert result["stale"] is True and result["saved"] is False
    refreshed = api.run("photo-recheck", {"token": token})
    assert api.run("photo-apply", {"token": refreshed["preview"]["token"]})["saved"]
    assert json.loads(api.data_path.read_text())["school_name"] == "Νεότερο όνομα"


def test_partial_apply_keeps_uncertainties_and_repeated_apply_adds_nothing(tmp_path):
    api = service(tmp_path)
    data = extraction().model_dump()
    data["questions"] = ["Ποιο είναι το δυσανάγνωστο όνομα στο τέλος;"]
    token = api.preview(PhotoExtraction.model_validate(data))["preview"]["token"]
    result = api.run("photo-apply", {"token": token})
    assert result["saved"] and result["preview"]["review_count"] == 1
    assert result["preview"]["ready_count"] == 0
    before = api.data_path.read_bytes()
    second = api.run("photo-apply", {"token": result["preview"]["token"]})
    assert not second["saved"] and api.data_path.read_bytes() == before


def test_preserves_unrelated_settings_and_existing_records(tmp_path):
    api = service(tmp_path)
    data = school()
    data["custom_metadata"] = {"retained": True}
    data["assistant_settings"]["telegram_chat_id"] = "test-id"
    api.data_path.write_text(json.dumps(data))
    token = api.preview(extraction())["preview"]["token"]
    api.run("photo-apply", {"token": token})
    saved = json.loads(api.data_path.read_text())
    for key in ("assistant_settings", "solver_rules", "custom_metadata", "base_schedule"):
        assert saved[key] == data[key]


def test_cancel_expiry_and_invalid_tokens_cannot_apply(tmp_path):
    api = service(tmp_path)
    token = api.preview(extraction())["preview"]["token"]
    api.run("photo-cancel", {"token": token})
    for value in (token, "../../school_data", None):
        with pytest.raises(ValueError):
            api.run("photo-apply", {"token": value})
    token = api.preview(extraction())["preview"]["token"]
    path = api._draft_path(token)
    draft = json.loads(path.read_text()); draft["created_at"] = 0
    path.write_text(json.dumps(draft))
    with pytest.raises(ValueError, match="έληξε"):
        api.run("photo-apply", {"token": token})


@pytest.mark.parametrize("changes", [dict(hours_per_section=True), dict(hours_per_section=2.5),
                                     dict(hours_per_section="2"), dict(action_type="delete_teacher")])
def test_schema_rejects_wrong_types_and_app_commands(changes):
    with pytest.raises(ValidationError):
        extraction(**changes)


class Engine:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def run_streamed(self, prompt, **kwargs):
        self.calls.append((prompt, kwargs))
        yield {"type": "chunk", "content": self.response}


def test_extraction_uses_existing_readonly_transport_and_selected_images(tmp_path):
    image = tmp_path / "photo.jpg"
    from PIL import Image
    Image.new("RGB", (32, 24), "white").save(image)
    engine = Engine(extraction().model_dump_json())
    result = extract_photo(engine, {"images": [str(image)], "model": "selected-model"}, school())
    assert len(result.assignments) == 1
    options = engine.calls[0][1]
    assert options["sandbox_mode"] == "read-only" and options["network_access"] is False
    assert options["model"] == "selected-model"
    assert len(options["image_attachments"]) == 1
    assert __import__("pathlib").Path(options["image_attachments"][0]["path"]).name == "photo-1.jpg"
    assert image.is_file()  # The original remains intact after temporary normalization.


def test_refinement_uses_explicit_correction_and_full_previous_extraction(tmp_path):
    api = service(tmp_path)
    token = api.preview(extraction(certain=False))["preview"]["token"]
    engine = Engine(extraction().model_dump_json())
    result = api.run("photo-refine", {"token": token, "prompt": "Το όνομα είναι Δοκιμή Μαρίνα"}, engine)
    assert result["preview"]["counts"]["teaching_requirements"] == 3
    assert "Προηγούμενη εξαγωγή" in engine.calls[0][0]
    assert not json.loads(api.data_path.read_text())["teaching_requirements"]


def test_bad_model_output_never_changes_school(tmp_path):
    api = service(tmp_path)
    image = tmp_path / "photo.jpg"
    from PIL import Image
    Image.new("RGB", (32, 24), "white").save(image)
    before = api.data_path.read_bytes()
    for response in ('{"actions":[{"action_type":"delete_teacher"}]}', "Δεν βλέπω εικόνα"):
        with pytest.raises(ValueError, match="έγκυρα"):
            api.run("photo-preview", {"images": [str(image)]}, Engine(response))
    assert api.data_path.read_bytes() == before


def test_postcommit_preview_failure_still_reports_saved(tmp_path, monkeypatch):
    api = service(tmp_path)
    data = extraction().model_dump(); data["questions"] = ["Έλεγχος"]
    token = api.preview(PhotoExtraction.model_validate(data))["preview"]["token"]
    monkeypatch.setattr(api, "preview", lambda *args: (_ for _ in ()).throw(OSError("disk")))
    assert api.run("photo-apply", {"token": token})["saved"]
    assert len(json.loads(api.data_path.read_text())["teaching_requirements"]) == 3
