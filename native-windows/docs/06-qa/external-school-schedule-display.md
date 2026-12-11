# External-school timetable display — 2026-10-17

Implemented the same external-school display and optional subject / section metadata as macOS. The shared nine Python modules match byte for byte in source and published runtime. External lessons remain separate from local lesson records and workload. Individual, overview and emergency teacher grids use a secondary-text tile labelled explicitly as another school. Optional metadata is entered in a collapsed form section and preserved during subsequent edits and reviewed file imports.

Validation:

- Release self-contained `win-x64` publish completed without errors.
- 53 headless checks passed, including eight new external-display checks for labels, exact periods, unchanged source data, local / external totals, whole-day reservations, excluded periods and older data without optional metadata.
- 122 Python checks passed on macOS for the shared backend, exports and persistence. These do not substitute for Windows filesystem or live desktop testing.
- Published runtime was checked against source. The ZIP passed its integrity check and contains the same nine updated modules. User profile JSON, SQLite and `.env` are excluded.

Artifact: `dist/SchoolScheduleAI-win-x64.zip` with SHA-256 in `dist/SchoolScheduleAI-win-x64.zip.sha256`. Machine-readable results are in `output/external-school-display-validation.json`.

The Windows VM was suspended. This update was not installed in the VM and no live Windows visual check was performed. Installation uses the existing `scripts/Install-Local.ps1` workflow after Windows is resumed; the application must be closed. The local school profile remains outside the application install directory.

The complete usage description is shared with `native-macos/docs/05-user-guides/external-school-schedule-display.md`. Subject / section names apply to the periods of one declaration; different subjects need separate declarations or source rows. Unknown full-day teaching is shown as a reservation and never as fabricated lessons.
