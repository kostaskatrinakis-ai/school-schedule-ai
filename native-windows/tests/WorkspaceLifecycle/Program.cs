using System.Diagnostics;
using System.Reflection;
using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Threading;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Pages;

var temporary = Path.Combine(Path.GetTempPath(), "WorkspaceLifecycle-" + Guid.NewGuid().ToString("N"));
Environment.SetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR", temporary);
AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
var checks = 0;
void Check(bool condition, string message) { if (!condition) throw new Exception(message); checks++; }
T Field<T>(object target, string name) => (T)target.GetType().GetField(name, BindingFlags.NonPublic | BindingFlags.Instance)!.GetValue(target)!;
Task Reload(WorkspacePage page) => (Task)typeof(WorkspacePage).GetMethod("ReloadAsync", BindingFlags.NonPublic | BindingFlags.Instance)!.Invoke(page, null)!;
void Pump(Task task)
{
    var deadline = Stopwatch.StartNew();
    while (!task.IsCompleted)
    {
        if (deadline.Elapsed > TimeSpan.FromSeconds(5)) throw new TimeoutException("Headless load did not complete.");
        Dispatcher.UIThread.RunJobs();
        Thread.Sleep(1);
    }
    Dispatcher.UIThread.RunJobs();
    task.GetAwaiter().GetResult();
}

var window = new Window();
try
{
    Directory.CreateDirectory(AppPaths.RuntimeRoot);
    File.WriteAllText(AppPaths.SchoolDataPath, """
        {"school_name":"Lifecycle fixture","schedule_frame":{"days":["Monday"],"periods_per_day":7},"teachers":[],"base_schedule":{}}
        """);
    using var services = new AppServices();
    window.Show();

    // Delayed reads deliberately ignore cancellation, so the stale-result guard is tested too.
    var probe = new WorkspaceProbe(services);
    window.Content = probe;
    var initial = probe.Reads.Last();
    window.Content = null;
    Check(initial.Token.IsCancellationRequested, "Detaching must cancel the pending school read.");
    initial.Completion.SetResult(new JsonObject { ["school_name"] = "detached" });
    Pump(initial.Finished.Task);
    Check(probe.RenderCount == 0 && probe.CurrentSchool.Count == 0, "A detached read must not update School or render.");
    var detachedReadCount = probe.Reads.Count;
    Pump(probe.Reload());
    Check(probe.Reads.Count == detachedReadCount, "Reloading a detached page must perform no file read.");

    window.Content = probe;
    var reattached = probe.Reads.Last();
    reattached.Completion.SetResult(new JsonObject { ["school_name"] = "reattached" });
    Pump(reattached.Finished.Task);
    Check(probe.RenderCount == 1 && probe.CurrentSchool["school_name"]?.ToString() == "reattached", "Reattaching must permit a fresh load and render.");

    var olderTask = probe.Reload(); var older = probe.Reads.Last();
    var newerTask = probe.Reload(); var newer = probe.Reads.Last();
    Check(older.Token.IsCancellationRequested, "A replacement reload must cancel its predecessor.");
    newer.Completion.SetResult(new JsonObject { ["school_name"] = "newer" });
    Pump(newerTask);
    older.Completion.SetResult(new JsonObject { ["school_name"] = "older" });
    Pump(olderTask);
    Check(probe.RenderCount == 2 && probe.CurrentSchool["school_name"]?.ToString() == "newer", "An older completion must not overwrite the latest school or render again.");

    var failedTask = probe.Reload(); var failed = probe.Reads.Last();
    window.Content = null;
    failed.Completion.SetException(new IOException("Detached read error"));
    Pump(failedTask);
    Check(string.IsNullOrEmpty(probe.CurrentStatus), "A stale error must not update a detached page.");

    // Exercise the real Live page and SchoolStore against the disposable on-disk fixture.
    var live = new LivePage(services);
    var timer = Field<DispatcherTimer>(live, "_timer");
    var mode = Field<ComboBox>(live, "_mode");
    var autoRefresh = Field<CheckBox>(live, "_autoRefresh");
    var refreshSeconds = Field<NumericUpDown>(live, "_refreshSeconds");
    Check(!timer.IsEnabled, "An unattached Live page must have no running timer.");
    window.Content = live;
    var loading = Reload(live);
    window.Content = null;
    Pump(loading);
    Check(!timer.IsEnabled, "Finishing a read after navigation must not restart Live's timer.");
    refreshSeconds.Value = 60;
    Check(!timer.IsEnabled, "A detached control change must not start Live's timer.");

    window.Content = live;
    Pump(Reload(live));
    Check(timer.IsEnabled && timer.Interval == TimeSpan.FromSeconds(60), "Reattaching current-time mode must restore the selected refresh interval.");
    mode.SelectedIndex = 1;
    autoRefresh.IsChecked = false;
    Check(!timer.IsEnabled, "Manual mode with automatic refresh off must stop the timer.");
    window.Content = null;
    window.Content = live;
    Pump(Reload(live));
    Check(!timer.IsEnabled, "Reattachment must preserve manual mode's disabled automatic refresh.");
    autoRefresh.IsChecked = true;
    Check(timer.IsEnabled, "Enabling automatic refresh in manual mode must start the timer.");
    autoRefresh.IsChecked = false;
    mode.SelectedIndex = 0;
    Check(timer.IsEnabled && !autoRefresh.IsEnabled, "Current-time mode must refresh even if manual automatic refresh was off.");
    window.Content = null;
    Check(!timer.IsEnabled, "Final navigation away must stop the timer.");
    Console.WriteLine($"PASS: {checks} workspace lifecycle and Live timer checks.");
}
finally
{
    window.Content = null;
    window.Close();
    if (Directory.Exists(temporary)) Directory.Delete(temporary, true);
}

sealed class WorkspaceProbe(AppServices services) : WorkspacePage(services, "Lifecycle", "")
{
    public List<PendingRead> Reads { get; } = [];
    public int RenderCount { get; private set; }
    public JsonObject CurrentSchool => School;
    public string? CurrentStatus => Status.Text;
    public Task Reload() => ReloadAsync();
    protected override async Task<JsonObject> LoadSchoolAsync(CancellationToken token)
    {
        var pending = new PendingRead(token);
        Reads.Add(pending);
        try { return await pending.Completion.Task; }
        finally { pending.Finished.SetResult(); }
    }
    protected override Task RenderAsync() { RenderCount++; return Task.CompletedTask; }
}

sealed class PendingRead(CancellationToken token)
{
    public CancellationToken Token { get; } = token;
    public TaskCompletionSource<JsonObject> Completion { get; } = new();
    public TaskCompletionSource Finished { get; } = new();
}
