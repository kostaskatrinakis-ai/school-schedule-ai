# Emergency group regression verification — 2026-10-13

The report in `native-macos/output/emergency-membership-final-20261013/Αναφορά ελέγχου έκτακτου.txt` records the final count-only run. The 42 previous input rejections now yield 41 strict solutions and one solution with rearrangement within seven periods, without any rule relaxation or pupil roster. Both platforms match.

- macos: 1723 cases, 1661 generated, 37008 independently checked possible paths, no practical/native projection errors.
- windows: 1723 cases, 1661 generated, 37008 independently checked possible paths, no practical/native projection errors.

Run backend checks with `.venv/bin/python -m pytest tests/services/test_emergency*.py tests/services/test_pupil_membership.py tests/solvers/test_pupil_coverage.py tests/solvers/test_regular_staffing_departure.py tests/services/test_record_editing.py tests/services/test_school_data_store.py tests/services/test_app_database.py tests/services/test_section_identity.py tests/services/test_timetable_agent_control_sections.py tests/services/test_schedule_excel_views.py -q` (Windows may use a compatible Python with the locked dependencies). Results: 536/538 passing.

`run_emergency_scenario_audit.py SOURCE OUTPUT MATRIX` generates detached previews, checks occurrences/resources, revalidates acceptance and exports every result. `review_conservative_pupil_outputs.py OUTPUT...` is the independent transportation-model/itinerary oracle. It verifies group blocks, rotation, per-path minimums and original horizons, and maximizes supervision counts over all feasible intersections. It writes a practical JSON report per output.

`run_pupil_membership_audit.py` covers declared exact memberships; `pupil_practical_review.py` checks each pupil independently. `run_generic_emergency_audit.py` covers unrelated school models. Native projections are audited with `EMERGENCY_AUDIT_DIRECTORY` (newline-separated output folders) and Swift `EmergencyScenarioAuditTests`, or the C# EmergencyReplacement test program's `--audit` argument.

Native workflow tests exercise command read/save, atomic rejection, stale revision, generate/export/accept, no-roster generation, count-bound presentation and serialization, appearance layouts and runtime upgrades. Actual Windows desktop UI operation remains unverified. macOS release build retains the pre-existing EngineProcessRunner unreachable-code warning; the build succeeds.
