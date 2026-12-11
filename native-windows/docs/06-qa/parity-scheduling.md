# Scheduling parity audit — macOS to Windows

> Historical source review. The later Windows execution and UI parity pass supersedes its no-build status; see [current QA results](qa-results.md).

Scope: macOS scheduling workflows were compared against the Windows Avalonia scheduling pages. The audit covers weekly schedule generation/improvement, teacher locks, candidate accept/refine/discard, schedule editor drafts, emergency schedules, live view, archives, duties, exports/imports, and constraint-weight recommendations.

No Windows build, restore, app launch, Python runtime import, or runtime command test was run during this audit.

| macOS workflow/control | Windows implementation | Status |
|---|---|---|
| Generate weekly candidate | `SchedulePage` → `generate-schedule-candidate` | Present |
| Improve with natural-language prompt | `SchedulePage` → `optimize-schedule-candidate` | Present |
| Improve while keeping selected teachers fixed | `SchedulePage` teacher lock checkboxes → `improve-unlocked-teachers`; refine keeps candidate envelope | Present |
| Accept/refine/compare/discard weekly candidate | `SchedulePage` candidate preview actions; compare opens `ScheduleComparisonDialog` with teacher/section filters | Present |
| Schedule report and assignment audit | `SchedulePage` actions | Present |
| Solver diagnostics review | `SchedulePage` → `SolverDiagnosticsDialog`; retains latest generate/improve/refine source, result and error payload | Added |
| Archive reload from schedule page | `ScheduleArchiveReloadDialog` → `list-schedule-archives` / `restore-schedule-archive` | Added |
| Full archive page preview/restore/export/compare/delete | `ArchivesPage`; compare opens `ScheduleComparisonDialog` with before/after/archive/current selectors and teacher/section filters | Present |
| Excel/PDF/HTML/ICS/FET/aSc exports | `ScheduleExportDialog` and schedule page entry point | Present |
| aSc XML import preview/apply | `AscImportDialog` from `SchedulePage` | Added |
| Main schedule constraint-weight recommendations | `ScheduleWeightRecommendationsDialog` → recommend/apply endpoints | Added |
| Editor weekly/day scope, section/teacher/all views, search, compact mode | `ScheduleEditorDialog` | Present |
| Editor drag/move/unplace, automatic adjustment, lock mode | `ScheduleEditorDialog` → `editor-schedule` / `editor-optimize` | Present |
| Editor undo/redo/save/export/discard/cancel | `ScheduleEditorDialog` | Present |
| Editor locked teachers retained in local drafts | Draft persistence now includes `locked_teacher_ids` | Added |
| Emergency candidate generation with absent teachers/sections/rooms | `EmergencyPage` → `generate-emergency-schedule-candidate` | Present |
| Emergency accept/refine/discard/diagnostics grid | `EmergencyPage` | Present |
| Emergency saved plan view/editor/export/delete | `EmergencyPage` | Present |
| Emergency constraint-weight recommendations | `ScheduleWeightRecommendationsDialog` from saved emergency plans | Added |
| Live current/manual mode, day/period, emergency plan selector, teacher search, active-only | `LivePage` | Present |
| Live auto-refresh toggle and interval | `LivePage` | Added |
| Duties posts CRUD, generate, summary, clear, export | `DutiesPage` | Present |
| Duties manual teacher assignment and exclusions | `DutiesPage` | Present |
| FET connection settings | `FetConnectionTools.Build(AppServices)` provides OR-Tools/FET engine selector, `*.exe` picker, stale-response-safe `fet-capabilities` gate, translated/unsupported lists and same-revision save to `solver_rules` | Shared helper wired into Settings and constraints |

Control mapping notes:

- `ScheduleComparisonDialog` mirrors the macOS `ScheduleComparisonSheet` selectors: source before, source after, teacher filter, section filter and compare action. Candidate comparison fixes before/current and after/candidate while retaining the same teacher/section filters.
- `SolverDiagnosticsDialog` mirrors the macOS solver diagnostics sheet and stores the report source (`Δημιουργία προγράμματος`, `Βελτίωση προγράμματος`, locked-teacher improvement, or candidate refinement) with the last success or failure payload.
- `ScheduleArchiveReloadDialog` includes preview and restore from the schedule page. Export/compare/delete remain on the dedicated `ArchivesPage` to keep archive management in one place.
- `FetConnectionTools` is shared by Settings and constraints. The solver-rule editor preserves connection fields instead of allowing an unchecked FET engine change. The helper tracks checked executable path and school revision, discards stale capability responses, suppresses initial selection races and blocks saving while a check is running.
