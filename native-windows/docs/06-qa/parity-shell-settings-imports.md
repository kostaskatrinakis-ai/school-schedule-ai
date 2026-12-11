# Shell, settings, imports and reporting parity

> Historical source review. The later Windows execution and UI parity pass supersedes its no-build status; see [current QA results](qa-results.md).

This is a source comparison against `native-macos/Sources/SchoolScheduleAINative`. The macOS files were read only. It does not certify compilation, live behavior, or pixel-level equivalence.

| macOS surface | Windows controls and behavior | Implementation |
|---|---|---|
| Main window and application commands | Twelve workspace routes; school name and counts; resizable sidebar; hide/show button and menu; settings, assistant, updates and exit actions; Ctrl+B, Ctrl+J, Ctrl+R, Ctrl+Comma | `Views/MainWindow.cs`, `Models/NavigationPage.cs` |
| Appearance | System/light/dark selection, desktop-through Acrylic/Blur, opaque mode for reduced transparency and Windows high contrast | `MainWindow`, `Services/WindowsAppearance.cs`, `Styles/Glass.axaml` |
| School and solver settings | School identity/type, teaching days, periods, director/deputy, defaults, all solver rule toggles, search budget/workers and gap fairness | `SettingsPage`, shared `ConstraintTools.SolverRulesEditor` |
| FET connection | Executable picker, capability check, version and unsupported rules, guarded engine selection; path/revision changes invalidate a previous check | `FetConnectionTools` |
| Codex and Telegram settings | Open assistant/models; Codex status/login/logout; write/network preferences; protected Telegram token, chat/offset/enable settings; connection test/restart/reset | `SettingsPage`, assistant action contract |
| Local runtime and diagnostics | Version/runtime/data paths, status/database synchronization, validation refresh, secret-filtered diagnostics export, recovery status and revision-checked restore | `RuntimeSettingsTools`, `DiagnosticsBundle`, `SettingsPage` |
| aSc XML import | File chooser, schedule import and clear switches, automatic/existing-record mapping per incoming entity, refreshable preview, warnings/errors, counts, file digest/revision guard and confirmed apply | `AscImportDialog`; accessible from Settings and Schedule |
| Photo/website import | Photo selection/open/remove, URLs, prompt, preview/refine/recheck/apply/defer/resume/cancel/stop, next clarification and source links, persisted draft/preview, stale-source guard; retain preview on failed apply | `SourceImportDialog`, shared `AppServices.Session` |
| Photo preparation | EXIF orientation, first frame, bounded dimensions, transparency flattened to white, temporary JPEGs, original files preserved | `runtime/src/services/photo_import_images.py` |
| Excel and JSON | Correct import kinds separate from presentation-only Excel exports; structured JSON import/export; imported data revision handling; Telegram secrets excluded from exported school JSON | `SettingsPage`, school-form import/export actions |
| Schedule export | Editable and presentation Excel variants, PDF selection, HTML, ICS, FET, aSc XML; save dialog and readable result | `ScheduleExportDialog` |
| Calendar export | Whole-school/teacher/section selection, target picker, inclusive date range with Athens defaults, optional duties with availability note, saved timetable and teaching-requirements snapshot checks | `ScheduleExportDialog`, `calendar_ics_request.py` |
| Validation | Recheck and reload; severity selector; counts and severity/code/message/related columns; assignment/compliance reports | `ValidationPage` |
| Teacher evidence | Teacher selector; summary, days, rules, assignments, staffing, objectives and observations; selectable text; export of selected report snapshot with actual report source label | `TeacherEvidenceDialog` |
| Shared reports | Expandable structured reports with selectable/copyable scalar text | `ReportView` |

## Platform boundary

Windows uses native file pickers, window chrome, DPAPI secret storage and Windows speech facilities. SwiftUI/AppKit/Sparkle APIs are not copied into the Windows executable. The current project has no configured Windows update feed/signing infrastructure: the update action reports that state and the release guide describes local package updates. This is not an active automatic updater.

## Evidence

`static-audit.json` records source parsing, command-name checks and the macOS source hash comparison. `runtime-parity-inventory.json` records original-versus-Windows runtime file coverage, including every bundled agent skill. Neither report launches application code or compiles the project. Windows compilation, end-to-end tests and side-by-side visual comparison remain in `test-plan.md`.
