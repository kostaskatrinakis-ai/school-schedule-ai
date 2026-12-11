# Availability cell click cycle — 2026-10-17

## Change and boundaries

`ConstraintTools.NativeAvailability` now applies the state computed by `AvailabilityCell.ConfigureCycle` instead of ignoring that value and painting the toolbar selection. The state toolbar was removed. Saved other-school hours and manual travel remain editable without opening a dialog. Strictness and weight remain separate settings. Optional details and source rules retain their own editors.

Required automatic travel displays a lock. Both the reason and next editable state are available in the tooltip and accessibility help. The existing atomic save payload is unchanged.

## Validation

- 50 assertions passed against the actual availability form in Avalonia Headless: five-state teacher cycle, independent cells, return to a clean baseline, cancel, selected strictness, saved external teaching, saved manual travel, optional metadata, protected source rules, and valid cycles for subject/section/room.
- 14 existing projected-availability assertions passed.
- 15 shared backend grid-edit tests passed on the macOS runtime. No backend code was changed for this feature.
- Self-contained `win-x64` Release publish completed successfully.
- ZIP CRC validation passed. Its DLL matches the published DLL; the package contains the embedded Python runtime and excludes school profiles and secrets.
- The Windows installation was updated while the app was closed. Its DLL SHA-256 matches the published assembly. Embedded Python and the external timetable display module are present.
- The Windows desktop shortcut points to the updated installation.
- No app launch, screenshots, visual review or screen control was performed. No school profile was modified.

## Commands and artifacts

```sh
dotnet run --project tests/AvailabilityUi/AvailabilityUi.csproj -c Release --no-restore
dotnet run --project tests/ExternalSchoolUi/ExternalSchoolUi.csproj -c Release --no-restore
dotnet restore src/SchoolScheduleAI/SchoolScheduleAI.csproj -p:RuntimeIdentifier=win-x64 -p:SelfContained=true -p:NuGetAudit=false --source /Users/kostaskatrinakis/.nuget/packages
dotnet publish src/SchoolScheduleAI/SchoolScheduleAI.csproj -c Release -r win-x64 --self-contained true --no-restore -o dist/SchoolScheduleAI-win-x64
python3 scripts/Package-Zip.py dist/SchoolScheduleAI-win-x64 dist/SchoolScheduleAI-win-x64.zip
```

Proof and logs: `output/availability-click-cycle-windows-validation.json` and `output/availability-click-cycle-*.log`.

Delivery: `dist/SchoolScheduleAI-win-x64.zip`, SHA-256 sidecar, and the updated `%LOCALAPPDATA%\Programs\SchoolScheduleAI` installation. Open the app using its existing desktop shortcut to review it.
