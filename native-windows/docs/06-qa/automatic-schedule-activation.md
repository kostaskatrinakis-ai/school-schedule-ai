# Automatic weekly schedule activation

Weekly generation, improvement, and refinement now retain the returned candidate
for retry and automatically activate it after backend validation. Both the
Schedule page and generation from Live use the same acceptance-payload builder;
teacher locks and proposal-origin metadata are preserved. Successful activation
clears the retained candidate, reloads the timetable, and shows the report.

The backend archives and verifies the previous schedule before replacing it.
An archive failure, stale revision, failed hard-rule check, or failed SQLite
commit keeps the previous active data. Archive publication is atomic and uses
the platform-specific file/directory flushing behavior in SchoolDataStore.

Validation on 2026-10-17:

- Windows x64 self-contained Release publish succeeded without errors/warnings.
- 45 headless checks passed, including four acceptance-payload checks for result
  transfer, metadata, clone isolation, and teacher locks/origin preservation.
- The shared archive/replacement modules match the macOS-tested sources. The
  macOS Python suite passed 25 storage/archive checks, including nine replacement
  boundary cases and an actual abrupt writer exit, plus two existing acceptance
  checks. These are not a substitute for exercising Windows filesystem behavior.
- The Windows VM was suspended after the host graphical-session failure.
  No VM resume, Windows installation, visual inspection, or live Windows process
  checks were performed for this change. The freshly built package is local in
  `dist/SchoolScheduleAI-win-x64`; use `scripts/Install-Local.ps1` on Windows with
  the app closed to install it. User profile data must not be replaced.

The separate host WindowServer/APFS incident is not repaired by this app change.
