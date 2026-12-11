# Module map

| Area | Files / responsibility |
|---|---|
| Startup | `Program.cs`, `App.axaml`, `App.axaml.cs`, `Views/MainWindow.cs`: single-instance startup, composition, navigation, recovery and appearance |
| Infrastructure | `Services/AppPaths.cs`, `PythonEngine.cs`, `SchoolStore.cs`, `AppServices.cs`: copied local runtime, JSON processes, revisions and drafts |
| School forms | `Views/Pages/DataCollectionPage.cs`, `SchoolStructureTools.cs`, `ConstraintTools.cs`, `SettingsPage.cs` |
| Timetables | `SchedulePage.cs`, `ScheduleEditorDialog.cs`, `TimetableGrid.cs`, `ScheduleData.cs` |
| Operations | `EmergencyPage.cs`, `ArchivesPage.cs`, `DutiesPage.cs`, `LivePage.cs`, `ValidationPage.cs` |
| Reports / imports | `TeacherEvidenceDialog.cs`, `ScheduleExportDialog.cs`, `SourceImportDialog.cs`, `ReportView.cs` |
| Assistant | `Views/Assistant/AssistantHost.cs`, `AssistantHost.Models.cs`, `AssistantHost.Telegram.cs`, `Services/Assistant/*`: conversations, panel geometry, dynamic model choices, dictation and Telegram |
| Design | `Styles/Glass.axaml`, `Services/SubjectPalette.cs`, `Services/WindowsAppearance.cs`, `Assets/*` |
| Python entry points | `runtime/scripts/timetable_agent_control.py`, `timetable_codex_cli.py`, `windows_bridge.py` |
| Windows adaptations | `runtime/src/services/school_data_store.py`, `windows_pdf_export.py`, `runtime/src/codex_app_server.py`, `codex_attachments.py`, website fetch/render services |
| Packaging | `scripts/Prepare-Runtime.ps1`, `Build-Windows.ps1`, `Verify-Windows.ps1`, `Install-Local.ps1` |

All relative paths in this document are within `native-windows`. User state lives outside the installation directory.
