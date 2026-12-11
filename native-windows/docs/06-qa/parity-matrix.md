# Source conversion inventory

“Implemented” below means the source implementation is present. Windows build, regression and UI results are now recorded in `qa-results.md`. This inventory does not claim pixel-for-pixel equivalence or live authenticated AI/Telegram coverage.

| macOS capability | Windows implementation |
|---|---|
| Navigation and theme | Same 12 workspace routes, resizable sidebar, light/dark/system, Windows Acrylic/Blur and opaque mode |
| School structure | School/frame metadata, sections, rooms and teaching groups with member sections |
| Teachers and subjects | Typed create/edit/copy/delete forms, specialty/hours and subject data |
| Curriculum | Assignment forms, entity selection, assignment audit, relation rules and teacher overview with assigned/remaining/overload hours, filters and edit/delete actions |
| Constraints | Typed constraints, availability/gap rules, solver settings, weight recommendations and reports |
| Weekly schedule | Generation, optimization, proposal preview, refinement, comparison and explicit acceptance |
| Manual editor | Section/teacher and aggregate views, moves/swaps, unplaced hours, locks, week/day scope, undo/redo, persisted draft, optimization, save and snapshot export |
| Emergency schedule | Absences by teacher/section/room, solver budget/workers, proposal refinement, reports, acceptance, saved plans and editor |
| Live | Current or selected day/period, teacher status, next lesson, search, active filter and selected emergency plan |
| Archives | Search/filter, frozen preview, Excel export, weekly comparison, revision-checked restore and delete |
| Duties | Posts, split shifts, assignments, exclusions, generation, summary and export |
| Validation | Assignment, compliance and preference reports; teacher evidence tables and Excel snapshots |
| Imports | School JSON, Excel, aSc XML mapping/preview, photo and website preview/refine/recheck/apply/defer/resume |
| Exports | Excel schedule variants, PDF, HTML, ICS, FET, aSc XML, teacher and constraint reports |
| Assistant | Floating launcher, movable/resizable panel, conversations/history, saved drafts, attachments, stop, per-bubble text size, models/login and Windows dictation |
| Telegram | Chat allowlist, long polling, text/callbacks, photos/documents, captions, conversation history, chunked replies and export delivery |
| Local state | Per-user files, optimistic revisions, atomic saves, backups, SQLite mirror and recovery UI |
| Windows runtime | Embedded CPython, Windows lock/process behavior, PDF parsing/rendering, Word/RTF reading and Windows file dialogs |

The original macOS source files are compared against their baseline hashes by `static_audit.py`. The Windows package starts with an empty school and imports user data explicitly through Settings.

The final source review is split into control-level inventories:

- [School forms and constraints](parity-school-forms.md)
- [Scheduling, emergency, Live, archives and duties](parity-scheduling.md)
- [Assistant, agent controls and Telegram](parity-assistant.md)
- [Shell, settings, imports and reports](parity-shell-settings-imports.md)
- [Runtime and all bundled agent resources](runtime-parity-inventory.json)

The runtime inventory compares the original source modules, command scripts and all 18 bundled agent skills. Windows-specific replacements are listed separately from identical copies. It is file-coverage evidence, not a claim that each runtime behavior has passed a test.
