using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Media;
using Avalonia.Styling;
using Avalonia.Themes.Fluent;
using Avalonia.Threading;
using SchoolScheduleAI;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Controls;

AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
Application.Current!.Styles.Add(new FluentTheme());
foreach (var key in new[] { "OpaqueCanvasBrush", "GlassPanelBrush", "GlassBorderBrush" })
    Application.Current.Resources[key] = Brushes.Gray;
var checks = 0;
void Check(bool condition, string name) { if (!condition) throw new Exception(name); checks++; Console.WriteLine("PASS " + name); }
SolverOperation Operation(string command = "generate-schedule-candidate", CancellationToken token = default) => SolverOperation.Create(command, 3600, token)!;
JsonObject Read(WeeklySearchProgress reader) => Task.Run(() => reader.ReadAsync(default)).GetAwaiter().GetResult();

var generated = new JsonObject { ["base_schedule"] = new JsonObject { ["marker"] = "new" }, ["candidate_data"] = new JsonObject { ["school_name"] = "School" } };
var generatedPayload = ScheduleActivation.AcceptancePayload(generated);
Check(generatedPayload["base_schedule"]?["marker"]?.ToString() == "new", "Generated schedule is passed to activation");
Check(generatedPayload["candidate_data"]?["school_name"]?.ToString() == "School", "Candidate school metadata is preserved");
generatedPayload["base_schedule"]!["marker"] = "changed";
Check(generated["base_schedule"]?["marker"]?.ToString() == "new", "Activation payload does not mutate the retained result");
var lockedResult = new JsonObject { ["candidate"] = new JsonObject { ["locked_teacher_ids"] = new JsonArray("T1"), ["origin_digest"] = "revision", ["base_schedule"] = new JsonObject() } };
var lockedPayload = ScheduleActivation.AcceptancePayload(lockedResult);
Check(lockedPayload["candidate"]?["locked_teacher_ids"]?[0]?.ToString() == "T1" && lockedPayload["candidate"]?["origin_digest"]?.ToString() == "revision", "Activation preserves locks and origin checks");

var fromSaved = ScheduleActivation.ImprovementPayload(null, new[] { "T2" });
Check(fromSaved["auto_apply"]!.GetValue<bool>() && fromSaved["prompt"]!.ToString() == "" &&
      !fromSaved.ContainsKey("base_schedule") && !fromSaved.ContainsKey("candidate_data"),
    "Direct improvement requests automatic activation using the saved schedule when no proposal is displayed");
Check(fromSaved["locked_teacher_ids"]?[0]?.ToString() == "T2", "Direct improvement retains the current teacher locks");
var fromFlat = ScheduleActivation.ImprovementPayload(generated, Array.Empty<string>());
Check(fromFlat["base_schedule"]?["marker"]?.ToString() == "new" &&
      fromFlat["candidate_data"]?["school_name"]?.ToString() == "School",
    "Direct improvement targets the displayed flat proposal rather than silently falling back to the saved timetable");
fromFlat["base_schedule"]!["marker"] = "changed again";
fromFlat["candidate_data"]!["school_name"] = "changed school";
Check(generated["base_schedule"]?["marker"]?.ToString() == "new" &&
      generated["candidate_data"]?["school_name"]?.ToString() == "School",
    "Improvement payload is isolated from the retained proposal and school snapshot");
var nestedPending = new JsonObject { ["candidate"] = new JsonObject {
    ["base_schedule"] = new JsonObject { ["marker"] = "displayed" },
    ["candidate_data"] = new JsonObject { ["_improvement_proposal"] = new JsonObject { ["origin_digest"] = "original" } },
    ["locked_teacher_ids"] = new JsonArray("old-lock") } };
var fromNested = ScheduleActivation.ImprovementPayload(nestedPending, new[] { "current-lock" });
Check(fromNested["base_schedule"]?["marker"]?.ToString() == "displayed" &&
      fromNested["candidate_data"]?["_improvement_proposal"]?["origin_digest"]?.ToString() == "original" &&
      fromNested["locked_teacher_ids"]?[0]?.ToString() == "current-lock",
    "Nested proposals preserve origin metadata and use the locks currently selected by the user");
Check(!ScheduleActivation.WasActivated(generated), "A returned proposal alone must never trigger a second acceptance in automatic improvement");
foreach (var outcome in new[] { "unchanged", "failed", "save_failed", "stale" })
    Check(!ScheduleActivation.WasActivated(new JsonObject { ["improvement_status"] = outcome, ["improved"] = true,
        ["saved"] = false, ["schedule_activated"] = false }), outcome + " preserves the displayed pending proposal");
Check(!ScheduleActivation.WasActivated(new JsonObject { ["saved"] = true }) &&
      !ScheduleActivation.WasActivated(new JsonObject { ["schedule_activated"] = true }),
    "Both backend persistence and activation confirmation are required before clearing a proposal");
Check(ScheduleActivation.WasActivated(new JsonObject { ["improvement_status"] = "unchanged", ["improved"] = false,
    ["saved"] = true, ["schedule_activated"] = true }),
    "A displayed pending schedule can be activated even if the subsequent search finds no further improvement");
Check(!ScheduleActivation.WasActivated(new JsonObject { ["saved"] = "true", ["schedule_activated"] = "true" }),
    "Malformed string flags cannot discard a retained proposal");

Check(SchoolScheduleAI.Views.Pages.LastImprovementView.Create(new JsonObject {
    ["status"] = "ok", ["saved"] = false, ["improvement_result"] = null }) is null,
    "A missing or stale persisted receipt does not display an improvement card");
var receiptResponse = new JsonObject { ["status"] = "ok", ["saved"] = false,
    ["improvement_result"] = new JsonObject { ["saved"] = true, ["schedule_activated"] = true,
        ["improved"] = false, ["improvement_status"] = "unchanged", ["origin_digest"] = "INTERNAL_FINGERPRINT",
        ["message"] = "Το πρόγραμμα αποθηκεύτηκε. Ικανοποιημένες προτιμήσεις: 5 από 6." } };
var receiptBefore = receiptResponse.ToJsonString();
var receiptView = SchoolScheduleAI.Views.Pages.LastImprovementView.Create(receiptResponse)!;
var receiptText = string.Join("\n", receiptView.GetLogicalDescendants().OfType<TextBlock>().Select(x => x.Text));
Check(receiptText.Contains("Τελευταία βελτίωση") && receiptText.Contains("5 από 6") && !receiptText.Contains("INTERNAL_FINGERPRINT"),
    "A fingerprint-matched saved receipt shows a concise persistent Greek summary without internal metadata");
Check(receiptResponse.ToJsonString() == receiptBefore,
    "Rendering a persisted improvement receipt never changes the response or saved state");
receiptResponse["improvement_result"]!["schedule_activated"] = false;
Check(SchoolScheduleAI.Views.Pages.LastImprovementView.Create(receiptResponse) is null,
    "An unactivated result is not presented as the saved improvement after restart");
receiptResponse["improvement_result"]!["schedule_activated"] = true; receiptResponse["status"] = "error";
Check(SchoolScheduleAI.Views.Pages.LastImprovementView.Create(receiptResponse) is null,
    "A failed receipt lookup does not display a success card");

foreach (var command in new[] { "generate-schedule", "generate-schedule-candidate", "optimize-schedule-candidate",
             "improve-unlocked-teachers", "refine-schedule-candidate", "generate-emergency-schedule",
             "generate-emergency-schedule-candidate", "refine-emergency-schedule-candidate", "reoptimize-around-moves", "editor-optimize" })
{
    using var operation = Operation(command);
    Check(operation is not null && !operation.Snapshot().IsCompleted, command + " has its own progress operation");
}
foreach (var command in new[] { "status", "accept-schedule-candidate", "export-excel", "chat" })
    Check(SolverOperation.Create(command, 3600, default) is null, command + " does not open a solver dialog");

using (var first = Operation())
using (var second = Operation())
{
    first.Report(new() { ["activity"] = "Ελεγμένη πρόταση", ["budget_seconds"] = 60 });
    Check(first.Snapshot().Activity == "Ελεγμένη πρόταση" && first.Snapshot().BudgetSeconds == 60,
        "Validated activity and actual solver budget reach this operation");
    first.Report(new() { ["budget_seconds"] = -1 });
    Check(first.Snapshot().BudgetSeconds == 60 && second.Snapshot().BudgetSeconds == 3600,
        "Invalid progress and other concurrent operations cannot overwrite the budget");
    first.RequestCancellation(); first.RequestCancellation();
    Check(first.Token.IsCancellationRequested && !second.Token.IsCancellationRequested,
        "Cancellation is idempotent and affects only this operation");
    second.Complete(); var before = second.Snapshot();
    second.Report(new() { ["message"] = "Late update" }); second.RequestCancellation();
    Check(second.Snapshot().Activity == before.Activity && !second.Token.IsCancellationRequested,
        "Completed operations ignore late progress and cancellation");
}
using (var external = new CancellationTokenSource())
using (var operation = Operation(token: external.Token))
{
    external.Cancel();
    Check(operation.Snapshot().IsCancelling, "Caller cancellation is visible to the progress window");
}
var disposed = Operation(); disposed.Dispose();
Check(disposed.Snapshot().IsCompleted, "Queued completion can safely inspect an already disposed operation");

var folder = Path.Combine(Path.GetTempPath(), "solver-progress-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(folder);
try
{
    var path = Path.Combine(folder, "notification.json"); var start = DateTime.UtcNow.AddSeconds(-2);
    foreach (var command in new[] { "generate-schedule-candidate", "optimize-schedule-candidate", "refine-schedule-candidate", "improve-unlocked-teachers" })
        Check(WeeklySearchProgress.Supports(command), command + " supports isolated solver notifications");
    var reader = new WeeklySearchProgress(path, start, 3600, "optimize-schedule-candidate");
    var initial = Read(reader);
    Check(initial["activity"]!.ToString().Contains("μη ικανοποιημένες προτιμήσεις") && initial["has_new_solution"]!.ToString() == "false",
        "Direct improvement targets unmet preferences without claiming a newly found timetable");
    File.WriteAllText(path, """{"stage":"weekly_search","budget_seconds":3600,"has_incumbent":true,"has_new_solution":false,"entries":311}""");
    Check(!Read(reader)["activity"]!.ToString().Contains("Βρέθηκε"),
        "Existing seed is not reported as a newly found candidate");
    File.WriteAllText(path, """{"stage":"weekly_search","budget_seconds":3600,"has_incumbent":true,"has_new_solution":true,"entries":311}""");
    var valid = Read(reader);
    Check(valid["activity"]!.ToString().Contains("311"), "A newly validated candidate shows the real lesson count");
    File.WriteAllText(path, "{");
    Check(Read(reader)["activity"]!.ToString() == valid["activity"]!.ToString(),
        "Partial notification preserves the last valid status");
    var checkpoint = Path.Combine(folder, "weekly.json");
    for (var i = 0; i < 20; i++)
    {
        File.WriteAllText(checkpoint + ".tmp", "{}"); File.Move(checkpoint + ".tmp", checkpoint, true);
        Read(reader);
    }
    Check(File.ReadAllText(checkpoint) == "{}", "Progress polling never opens or locks the durable solver checkpoint");
}
finally { Directory.Delete(folder, true); }

// All windows below use Avalonia.Headless: no desktop window or computer control.
foreach (var theme in new[] { ThemeVariant.Light, ThemeVariant.Dark })
{
    using var operation = Operation("optimize-schedule-candidate");
    var owner = new Window { Width = 900, Height = 700, RequestedThemeVariant = theme }; owner.Show();
    var dialog = new SolverProgressDialog(operation, true, owner);
    var task = dialog.ShowFittedDialogAsync(owner);
    Dispatcher.UIThread.RunJobs();
    Check(dialog.IsVisible && !task.IsCompleted && owner.OwnedWindows.Contains(dialog), theme + " modal remains visible while solving");
    var cancel = dialog.GetLogicalDescendants().OfType<Button>().Single();
    cancel.RaiseEvent(new RoutedEventArgs(Button.ClickEvent)); Dispatcher.UIThread.RunJobs();
    Check(operation.Token.IsCancellationRequested && !cancel.IsEnabled && dialog.IsVisible,
        theme + " cancel stops this search and waits for process cleanup");
    operation.Complete();
    Check(!dialog.IsVisible && !owner.OwnedWindows.Contains(dialog),
        theme + " completion removes the modal before the caller opens a result or error dialog");
    Dispatcher.UIThread.RunJobs();
    Check(!dialog.IsVisible && task.IsCompleted, theme + " completion dismisses the dialog and returns to the proposal");
    owner.Close();
}
using (var operation = Operation())
{
    var owner = new Window(); owner.Show(); var dialog = new SolverProgressDialog(operation, false, owner);
    var task = dialog.ShowFittedDialogAsync(owner); Dispatcher.UIThread.RunJobs();
    using (var timerWindow = new CancellationTokenSource(TimeSpan.FromMilliseconds(1200)))
        Dispatcher.UIThread.MainLoop(timerWindow.Token);
    Check(dialog.GetLogicalDescendants().OfType<TextBlock>().Any(t => t.Text?.Contains("00:01") == true),
        "Elapsed time advances even before the first solver notification");
    dialog.Close(); Dispatcher.UIThread.RunJobs();
    Check(operation.Token.IsCancellationRequested && dialog.IsVisible, "Dismiss requests cancellation without hiding a running search");
    operation.Complete(); Dispatcher.UIThread.RunJobs(); owner.Close();
    Check(task.IsCompleted, "Transparent progress window also closes after cleanup");
}
using (var operation = Operation())
{
    var owner = new Window(); owner.Show(); var dialog = new SolverProgressDialog(operation, true, owner);
    var task = dialog.ShowFittedDialogAsync(owner); Dispatcher.UIThread.RunJobs();
    owner.Close(); Dispatcher.UIThread.RunJobs();
    Check(operation.Token.IsCancellationRequested && task.IsCompleted,
        "Closing the owner cancels the search and removes the modal");
}
{
    var school = JsonNode.Parse("""
        {"schedule_frame":{"days":["Thursday"],"periods_per_day":7},
         "external_schools":[{"id":"E","name":"3ο Γυμνάσιο","co_located":true,"travel_periods":0}],
         "external_teaching":[{"id":"H","teacher_id":"T","school_id":"E","day":"Thursday","periods":[1,2],"subject_name":"Μαθηματικά","section_name":"Γ2"}]}
        """)!.AsObject();
    var before = school.ToJsonString();
    var slots = SchoolScheduleAI.Views.Pages.ExternalSchoolDisplay.Slots(school, "T");
    Check(slots.Count == 2 && slots["Thursday:1"].Kind == "external", "External teaching appears at the exact declared periods");
    Check(new[] { "Άλλο σχολείο", "3ο Γυμνάσιο", "Μαθηματικά", "Γ2" }.All(slots["Thursday:1"].Label.Contains), "External slot preserves school, subject and section labels");
    Check(school.ToJsonString() == before, "External display leaves stored school data unchanged");
    var totals = SchoolScheduleAI.Views.Pages.ExternalSchoolDisplay.Totals(school, null, "T");
    Check(totals.Local == 0 && totals.External == 2, "External display never invents local teaching hours");
    var row = school["external_teaching"]![0]!.AsObject();
    row["all_day"] = true; row["excluded_periods"] = new JsonArray(7);
    slots = SchoolScheduleAI.Views.Pages.ExternalSchoolDisplay.Slots(school, "T");
    Check(!slots.ContainsKey("Thursday:7"), "Excluded external periods remain free");
    Check(slots["Thursday:5"].Label.Contains("Δέσμευση ημέρας") && !slots["Thursday:5"].Label.Contains("Μαθηματικά"), "Whole-day reservation does not invent subject details for untaught periods");
    row["teaching_hours_known"] = false; row["periods"] = new JsonArray();
    slots = SchoolScheduleAI.Views.Pages.ExternalSchoolDisplay.Slots(school, "T");
    Check(slots.Values.All(slot => slot.Label.Contains("Δέσμευση ημέρας")), "Unknown whole-day teaching stays a reservation");
    row["all_day"] = false; row["teaching_hours_known"] = true; row["periods"] = new JsonArray(2);
    row.Remove("subject_name"); row.Remove("section_name");
    Check(SchoolScheduleAI.Views.Pages.ExternalSchoolDisplay.Slots(school, "T")["Thursday:2"].Label.Contains("Άλλο σχολείο"), "Older data with no optional labels still displays external teaching");
}
Console.WriteLine($"Completed {checks} solver progress and external schedule checks.");
if (args is ["--engine-runtime", var runtime])
    Task.Run(() => EngineIntegrationChecks.RunAsync(runtime)).GetAwaiter().GetResult();
