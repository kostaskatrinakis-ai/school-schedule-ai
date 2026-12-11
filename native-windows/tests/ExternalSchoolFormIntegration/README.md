# External school form persistence integration

This runner creates the actual Avalonia `ExternalSchoolDialog`, changes its actual controls, and invokes its private `SaveCommitment` handler through reflection. The handler builds its own payload, calls `AppServices`/`PythonEngine`, persists through the installed Windows Python runtime, and reloads the form. No payload or persistence implementation is substituted.

It must run on Windows. The runner accepts the installed application's `runtime` folder, copies runtime code and Python to a new GUID-named directory under Windows TEMP, and writes only the included synthetic fixture there. `SCHOOL_SCHEDULE_DATA_DIR` is set only in the test process. It never reads or writes the user's normal school data.

Build:

```sh
dotnet build native-windows/tests/ExternalSchoolFormIntegration/ExternalSchoolFormIntegration.csproj
```

Run in PowerShell:

```powershell
dotnet .\native-windows\tests\ExternalSchoolFormIntegration\bin\Debug\net10.0-windows\ExternalSchoolFormIntegration.dll "$env:LOCALAPPDATA\Programs\SchoolScheduleAI\runtime"
```

The isolated directory is printed as `ISOLATED_DATA_ROOT`. Retain it for failure diagnosis or remove that exact directory after reviewing the results.

Coverage includes missing-location validation, unknown-school isolation between teachers, preservation of saved record identities, repeated saves, fresh form/service reload, same-campus and remote-campus travel for one/two periods, preservation of manual travel, replacing a selected period, concurrent-save guarding, atomic rejection of overlaps without orphan schools, readable errors, retained drafts after failed saving, all-day unknown-hours persistence, editing an existing full day to known teaching, and rejection of a stale form after another form has saved newer metadata. Assertions compare actual engine calendar output with explicit expected periods and query SQLite in read-only mode to compare its stored school document with the persisted JSON.

This is a headless Windows integration test. It does not verify desktop mouse forwarding, rendering/layout, accessibility, native dialog placement, or live modal confirmation interaction. Those require separate live Windows UI checks.
