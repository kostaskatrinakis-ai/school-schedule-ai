# Windows external-school form integration — 17 October 2026

**Result:** 141 assertions passed in Windows 11, using .NET 10.0.301 and Avalonia Headless 11.3.13. Build completed with zero warnings and zero errors. The final run includes the integer-only travel selector and form-locking fixes discovered during this task.

The actual compiled `ExternalSchoolDialog` control fields and its `SaveCommitment` handler were exercised. The handler called real `AppServices` and `PythonEngine`, using a copy of the installed Windows application's Python runtime. A unique process-local `SCHOOL_SCHEDULE_DATA_DIR` under Windows TEMP held only the synthetic two-teacher fixture. The checks compared persisted JSON with the `school_data` document read directly from SQLite.

Verified behavior:

- The screenshot's existing Tuesday 4th, Thursday 1st/2nd and Friday 2nd periods load into the form.
- Missing school location is rejected before writing.
- Completing the shared unknown school creates a concrete school for the selected teacher and preserves all four declaration IDs. The other teacher's unknown school and declaration remain unchanged.
- Repeated saving, constructing a fresh form, and reading with a fresh `AppServices` instance do not create duplicate IDs or teacher/period entries.
- Same-campus saves reserve no automatic travel. The separate manual Monday 7th period remains.
- One-period remote travel reserves Tuesday 3rd/5th, Thursday 3rd, Friday 1st/3rd. Two-period remote travel reserves Tuesday 2nd/3rd/5th/6th, Thursday 3rd/4th, Friday 1st/3rd/4th. These assertions use the actual engine's `reserved_travel_periods` output.
- Returning to the same campus clears automatic travel and retains manual travel.
- Replacing Thursday 1st with Thursday 3rd removes the old declaration, preserves unchanged declaration IDs, and leaves exactly the requested Thursday 2nd/3rd periods.
- A simultaneous second `SaveCommitment` call is ignored while `_saving` is true; the flag resets after success and failure.
- A real overlapping new-school save is rejected atomically. JSON remains byte-identical, SQLite still agrees, no orphan school is created, and the draft remains editable.
- An all-day declaration with unknown teaching hours blocks all seven periods without inventing lessons or travel. Repeated saves and reopening preserve its single ID.
- Editing that existing full-day declaration to a known teaching period retains its ID and does not create another declaration.
- A stale form cannot overwrite school metadata already saved by another form; the failed draft is retained.

The actual conflict message was:

> Έλεγχος Windows — Τρίτη, 4η ώρα: οι δηλώσεις στα «Σχολείο ελέγχου Windows» και «Σχολείο σύγκρουσης» συμπίπτουν. Ο εκπαιδευτικός δεν μπορεί να βρίσκεται σε δύο σχολεία την ίδια ώρα. Διόρθωσε μία από τις δύο δηλώσεις.

**Limitations:** This is actual form-handler integration running on Windows, not a live desktop interaction test. It does not establish pointer behavior, layout, accessibility, native modal placement, or discard-confirmation interaction. The root task performs those separately.

**Regression fixes verified:** The travel selector has exactly eight integer choices. The form is disabled during a real in-flight save and restored after success, engine rejection, and form validation rejection. The earlier draft-loss race and silent fractional-travel truncation have been corrected.

Raw test result: [results-final-20261017.txt](results-final-20261017.txt).

The final isolated test root was `C:\Users\kostaskatrinakis\AppData\Local\Temp\SchoolScheduleAI-FormIntegration-947895adc0ea4aeb86a6234bfcb96b43`. Test roots are disposable; they are never application install locations.
