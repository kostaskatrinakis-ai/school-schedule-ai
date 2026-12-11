# Emergency exception QA — 2026-10-13

- 249 Python emergency tests passed in each runtime. These include 63 explicit exception-contract tests and 45 independently generated cross-partition input tests.
- Seven independent school models: 1–6 base classes; 5/6/7-period frames; with/without co-teaching; mixed groups with different membership counts. The rectangular models assert baseline teacher weekly-load limits.
- 1,100 scenarios per runtime: 1,095 generated programmes and 5 proven capacity failures. Every weekday, every period and every base class was covered, including combined teacher/class/room absences.
- All 2,190 programmes passed independent occurrence/staffing/resource checks, acceptance validation, Excel export verification, operational pupil coverage checks and native Swift/C# projection checks. All 29,570 lesson entries stayed within period 7.
- Per platform: 120 programmes put a teacher absent at periods 6/7 into actual teaching at periods 1/2; 485 include primary-teacher replacement; 10 require pupil supervision before a later lesson, and 85 include earlier departure for some pupils. These are visible operational requirements, not automatically assigned supervision staff.
- The 42 original invalid inputs were rechecked strictly and with all eligible exceptions: 84 checks per runtime, all rejected before the solver for unknown intersections between pupil partitions. Independent reproduction uses 18/23/31 pupils, all five weekdays and 5/6/7-period frames.
- Native macOS tests cover acknowledgement gating, cancellation, solving after approval, export, acceptance, reload and runtime-module upgrade without replacing school data. Layout checks cover compact/wide and light/dark. Offscreen image rendering does not capture native scroll-view contents completely; those images are not full visual acceptance evidence.
- Windows was cross-compiled for win-x64. Python and actual C# grid projections were exercised on macOS; a physical Windows GUI session was not run.

## Reproduce

From the macOS Python runtime directory: `.venv/bin/python -m pytest tests/services/test_emergency*.py -q`.

The identical tests live in `native-windows/runtime/tests/services`. Use the configured interpreter from that runtime directory.

Run `scripts/qa/run_generic_emergency_audit.py OUTPUT PLATFORM` using each platform's corresponding script/runtime. Run `review_emergency_outputs.py MODEL_ROOT macos windows` for each model. Native projections use `EMERGENCY_AUDIT_DIRECTORY` with Swift `EmergencyScenarioAuditTests` and the Windows `EmergencyReplacement` test executable's `--audit` argument.

Detailed evidence is in the local `native-macos/output/emergency-generic-schools-20261013` directory. This is a finite tested matrix, not proof that every possible school configuration is solvable.
