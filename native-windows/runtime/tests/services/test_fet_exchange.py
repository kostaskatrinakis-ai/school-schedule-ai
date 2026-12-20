"""Isolated import, recovery, solved XML and comparison checks. No user profiles."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from src import state_manager
from src.data_models import SchoolScheduleInput
from src.services import fet_exchange as exchange, school_data_store
from src.services.fet_comparison import control_fet, _preferences, explain_candidates
from src.services.fet_import import parse_fet_file
from src.solvers.fet_source import digest_json
from src.solvers.ortools_adapter import ORToolsSolverAdapter


def school(solved=True, preferences=False):
    return SchoolScheduleInput(
        school_name="Δοκιμή", days=["Monday", "Tuesday"], periods_per_day=3,
        teachers=[dict(id="T", name="Διδάσκων", max_weekly_hours=17)],
        subjects=[dict(id="M", name="Μαθηματικά")],
        sections=[dict(id="A1", name="Α1", count=23, grade="Α")],
        rooms=[dict(id="R", name="Εργαστήριο", capacity=25)],
        assignments=[dict(id="A", teacher_id="T", section_id="A1", subject_id="M", hours_per_week=2,
                          schedule_entries=[dict(day=d, period=p, room_id="R")
                                            for d, p in [("Monday", 1), ("Tuesday", 2)]] if solved else [])],
        constraints=[dict(scope="teacher", teacher_id="T", constraint_type="unavailable",
                          day="Monday", period=p, is_hard=False) for p in (1, 2)] if preferences else [],
        solver_rules=dict(enforce_teacher_daily_presence=False, avoid_student_gaps=False, solver_workers=1,
                          enforce_different_days_for_short_subjects=False, enforce_max_continuous=False),
    )


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "school_data.json"
    monkeypatch.setattr(state_manager, "DATA_FILE", path)
    current = SchoolScheduleInput(school_name="Πριν", solver_rules={"fet_executable": "local-only"})
    local = dict(current.model_dump(mode="json"), local_setting=123)
    path.write_text(json.dumps(local), encoding="utf-8")
    return SimpleNamespace(file_path=path)


def preview(manager, path):
    old = manager.file_path.read_bytes()
    p = exchange.import_school({"path": path}, preview=True, manager=manager)
    assert manager.file_path.read_bytes() == old and not p["saved"] and p["can_import"]
    assert "1 τμήμα," in p["summary"] and "1 αίθουσα." in p["summary"]
    return dict(path=path, confirm=True, preview_token=p["preview_token"])


@pytest.mark.parametrize("paired", [True, False])
def test_no_loss_on_export_preview_commit_and_reopen(profile, tmp_path, paired):
    before = profile.file_path.read_bytes()
    source = school()
    source.solver_rules.fet_executable = "foreign-executable"
    source.assistant_settings.telegram_bot_token = "test-marker"
    path = tmp_path / "school.fet"
    exchange.export_school(source, path)
    for file in tmp_path.glob("school.*"):
        assert b"foreign-executable" not in file.read_bytes() and b"test-marker" not in file.read_bytes()
    if not paired:
        path = path.rename(tmp_path / "standalone.fet")
    args = preview(profile, path)
    assert not (tmp_path / "schedule_archives").exists()
    result = exchange.import_school(args, manager=profile)
    assert Path(result["backup_path"]).read_bytes() == before
    assert result["restored_sidecar"] is paired
    assert json.loads(profile.file_path.read_bytes())["local_setting"] == 123
    data = state_manager.StateManager.load_data(profile)
    assert data.solver_rules.fet_executable == "local-only"
    assert data.sections[0].count == 23
    assert data.teaching_requirements[0].hours_per_week == 2
    assert data.base_schedule == source.base_schedule
    if paired:
        assert exchange._portable(data) == exchange._portable(source)
    else:
        assert not ORToolsSolverAdapter().solve(data).feasible
        returned = tmp_path / "returned.fet"
        exchange.export_school(data, returned)
        assert returned.read_bytes() == path.read_bytes()


@pytest.mark.parametrize("edit", ["school", "xml", "companion", "confirmation"])
def test_inputs_bound_to_review_and_confirmation(profile, tmp_path, edit):
    path = tmp_path / "incoming.fet"
    exchange.export_school(school(), path)
    args = preview(profile, path)
    if edit == "confirmation":
        args["confirm"] = False
    else:
        file = {"xml": path, "school": profile.file_path, "companion": path.with_suffix(".ssa.json")}[edit]
        file.write_bytes(file.read_bytes() + b" ")
    original = profile.file_path.read_bytes()
    with pytest.raises(ValueError, match="επιβεβαίωση"):
        exchange.import_school(args, manager=profile)
    assert profile.file_path.read_bytes() == original


@pytest.mark.parametrize("failure", ["backup", "sqlite"])
def test_failed_write_never_replaces_school(profile, tmp_path, monkeypatch, failure):
    path = tmp_path / "incoming.fet"
    exchange.export_school(school(), path)
    args = preview(profile, path)
    before = profile.file_path.read_bytes()

    def fail(*args):
        raise OSError("test failure")

    if failure == "backup":
        monkeypatch.setattr(exchange, "atomic_bytes", fail)
    else:
        monkeypatch.setattr(school_data_store, "sync_app_database", fail)
    with pytest.raises((OSError, school_data_store.SchoolDataError)):
        exchange.import_school(args, manager=profile)
    assert profile.file_path.read_bytes() == before


def test_companion_rejects_inconsistent_school_even_when_rehashed(profile, tmp_path):
    path = tmp_path / "x.fet"
    exchange.export_school(school(), path)
    aux = path.with_suffix(".ssa.json")
    value = json.loads(aux.read_bytes())
    value["school"]["sections"][0]["count"] = 11
    value["school_sha256"] = digest_json(value["school"])
    aux.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(ValueError, match="ssa.json"):
        preview(profile, path)


def test_new_solution_of_foreign_problem_preserves_its_rules_and_labels(profile, tmp_path):
    path = tmp_path / "from-fet.fet"
    from src.solvers.fet_xml import export_fet
    export_fet(school(False), path)
    tree = ET.parse(path)
    tree.find("Hours_List/Hour/Name").text = "08:15"
    times = tree.find("Time_Constraints_List")
    times.append(ET.fromstring("""<ConstraintTeacherMaxSpanPerDay><Weight_Percentage>97</Weight_Percentage>
        <Teacher>T</Teacher><Max_Span>3</Max_Span><Active>true</Active></ConstraintTeacherMaxSpanPerDay>"""))
    tree.write(path, encoding="utf-8")
    exchange.import_school(preview(profile, path), manager=profile)
    incoming = profile.data
    assert not incoming.base_schedule.entries()
    incoming.base_schedule = school().base_schedule
    incoming.sync_legacy_from_core()
    target = tmp_path / "solved.fet"
    exchange.export_school(incoming, target)
    result = parse_fet_file(target)
    assert not result.blocking_issues and len(result.scheduled_entries) == 2
    assert ET.parse(target).findtext(".//ConstraintActivityPreferredStartingTime/Hour") == "08:15"
    assert ET.parse(target).findtext(".//ConstraintTeacherMaxSpanPerDay/Weight_Percentage") == "97"
    assert exchange._new_school(result, target.read_bytes()).base_schedule == incoming.base_schedule
    incoming.sections[0].count += 1
    with pytest.raises(ValueError, match="άλλαξε"):
        exchange.export_school(incoming, tmp_path / "different.fet")


def test_percent_counts_registered_preferences_without_inventing_a_default():
    data = school()
    assert _preferences(data, data.base_schedule) == (None, 0, 0)
    data = school(preferences=True)
    assert _preferences(data, data.base_schedule) == (50, 1, 2)
    a = dict(label="OR-Tools", feasible=True, gaps=4, preference_met=2, preference_total=2, seconds=2)
    b = dict(a, label="FET", gaps=2, preference_met=1, seconds=1)
    explanation = explain_candidates([a, b], 5)
    assert "FET (2 λιγότερα)" in explanation and "OR-Tools (2 από 2)" in explanation


@pytest.mark.skipif(not os.getenv("SSA_TEST_FET_CLI"), reason="Requires installed FET")
@pytest.mark.parametrize("choice", ["ortools", "fet", "stale", "tampered"])
def test_compare_fresh_results_and_guard_acceptance(profile, choice):
    data = school(False, preferences=True)
    data.solver_rules.fet_executable = os.environ["SSA_TEST_FET_CLI"]
    path = profile.file_path
    path.write_text(data.model_dump_json(), encoding="utf-8")
    before = path.read_bytes()
    test = control_fet("compare-fet", {"seconds": 3})
    assert not test["saved"] and path.read_bytes() == before
    assert len(test["candidates"]) == 2
    for row in test["candidates"]:
        assert row["feasible"] and row["hard_errors"] == 0 and row["covered"] == 2
        assert row["preference_total"] == 2 and 0 <= row["preference_percent"] <= 100
    from src.services.assistant_queries import answer_data_query
    query = "Εξήγησέ μου τη σύγκριση λύσεων OR-Tools και FET"
    answer = answer_data_query(query, profile)
    assert answer.count("2/2 ώρες") == 2 and "Διδάσκων" not in answer and "Δοκιμή" not in answer
    assert path.read_bytes() == before
    key = test["comparison_id"]
    if choice in ("stale", "tampered"):
        if choice == "stale":
            path.write_bytes(before + b" ")
        else:
            (path.parent / ".fet-comparisons" / (key + ".json")).write_bytes(b"{}")
        expected = path.read_bytes()
        with pytest.raises(ValueError):
            control_fet("accept-fet-comparison", dict(comparison_id=key, engine="fet"))
        assert path.read_bytes() == expected
        assert "Δεν υπάρχει πρόσφατη" in answer_data_query(query, profile)
    else:
        result = control_fet("accept-fet-comparison", dict(comparison_id=key, engine=choice))
        assert Path(result["backup_path"]).read_bytes() == before
        new = SchoolScheduleInput.model_validate_json(path.read_bytes())
        assert len(new.base_schedule.entries()) == 2 and new.solver_rules == data.solver_rules


@pytest.mark.parametrize("solved", [False, True])
def test_windows_crlf_pair_and_platform_neutral_new_export(profile, tmp_path, solved):
    path = tmp_path / "portable.fet"
    exchange.export_school(school(solved), path)
    xml = path.read_bytes()
    assert b"\r\n" not in xml
    aux = path.with_suffix(".ssa.json")
    package = json.loads(aux.read_bytes())
    legacy = xml.replace(b"\n", b"\r\n")
    path.write_bytes(legacy)
    with pytest.raises(ValueError, match="ssa.json"):
        preview(profile, path)  # an edit without a matching companion must still be rejected
    package["xml_sha256"] = school_data_store.revision(legacy)
    aux.write_bytes(json.dumps(package).encode())
    result = exchange.import_school(preview(profile, path), manager=profile)
    assert result["restored_sidecar"] and result["schedule_entry_count"] == (2 if solved else 0)
