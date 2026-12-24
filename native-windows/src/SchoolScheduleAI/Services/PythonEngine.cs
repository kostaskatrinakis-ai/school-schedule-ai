using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Services;
public sealed class PythonEngine : IDisposable
{
    private readonly ConcurrentDictionary<int, Process> _running = new();
    public string RuntimeDirectory => AppPaths.RuntimeRoot;
    public event EventHandler<JsonObject>? Progress;
    public event EventHandler<SolverOperation>? SolverOperationStarted;
    public Task<JsonObject> ControlAsync(string command, JsonObject? payload = null, CancellationToken token = default) => ExecuteControlAsync(command, payload, token);
    public Task<JsonObject> CodexAsync(string command, JsonObject? payload = null, CancellationToken token = default) => ExecuteAsync("timetable_codex_cli.py", command, payload, token);
    public Task<JsonObject> BridgeAsync(string command, JsonObject? payload = null, CancellationToken token = default) => ExecuteAsync("windows_bridge.py", command, payload, token);
    private async Task<JsonObject> ExecuteControlAsync(string command, JsonObject? payload, CancellationToken token)
    {
        var budget = SolverBudgetSeconds(payload);
        if (double.TryParse(payload?["time_budget_seconds"]?.ToString(),
                System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture,
                out var requested) && double.IsFinite(requested) && requested > 0) budget = requested;
        using var operation = SolverOperation.Create(command, budget, token);
        try
        {
            if (operation is not null) SolverOperationStarted?.Invoke(this, operation);
            return await ExecuteAsync("timetable_agent_control.py", command, payload, operation?.Token ?? token, operation);
        }
        finally { operation?.Complete(); }
    }
    public async Task InitializeAsync(CancellationToken token = default)
    {
        await Task.Run(AppPaths.EnsureRuntime, token);
        var initialized = await BridgeAsync("initialize", null, token);
        await SchoolProfiles.InitializeNewAsync(this, initialized, token);
    }
    private string PythonPath()
    {
        foreach (var relative in new[] { ".python/python.exe", ".venv/Scripts/python.exe" })
        {
            var path = Path.Combine(RuntimeDirectory, relative);
            if (File.Exists(path)) return path;
        }
        throw new FileNotFoundException("Λείπει Python. Εκτελέστε το scripts/Prepare-Runtime.ps1 στα Windows πριν δημιουργήσετε το πακέτο.");
    }
    private async Task<JsonObject> ExecuteAsync(string script, string command, JsonObject? payload, CancellationToken cancellationToken, SolverOperation? operation = null)
    {
        var scriptPath = Path.Combine(RuntimeDirectory, "scripts", script);
        if (!File.Exists(scriptPath)) throw new FileNotFoundException("Λείπει απαραίτητο αρχείο.", scriptPath);
        var progressPath = Path.Combine(RuntimeDirectory, ".progress-" + Guid.NewGuid().ToString("N") + ".json");
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromSeconds(TimeoutSeconds(command,payload)));
        var start = new ProcessStartInfo(PythonPath())
        {
            WorkingDirectory = RuntimeDirectory, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        start.ArgumentList.Add("-X"); start.ArgumentList.Add("utf8"); start.ArgumentList.Add("-B");
        start.ArgumentList.Add(scriptPath); start.ArgumentList.Add(command);
        start.Environment["PYTHONUTF8"] = "1";
        start.Environment["PYTHONDONTWRITEBYTECODE"] = "1";
        start.Environment["PYTHONNOUSERSITE"] = "1";
        start.Environment["PYTHONPATH"] = RuntimeDirectory;
        start.Environment["SCHOOL_SCHEDULE_DESKTOP_BRIDGE_DIR"] = AppPaths.DataRoot;
        start.Environment["SCHOOL_SCHEDULE_NATIVE_EXECUTABLE"] = Environment.ProcessPath;
        start.Environment["SCHOOL_SCHEDULE_EMERGENCY_PROGRESS_PATH"] = progressPath;
        if (WeeklySearchProgress.Supports(command))
            start.Environment["SCHOOL_SCHEDULE_WEEKLY_PROGRESS_PATH"] = progressPath;
        using var process = new Process { StartInfo = start };
        var startedUtc = DateTime.UtcNow;
        if (!process.Start()) throw new InvalidOperationException("Δεν ξεκίνησε η υπηρεσία Python.");
        var pid = process.Id; _running[pid] = process;
        using var registration = timeout.Token.Register(() => Terminate(process));
        using var monitorCancellation = CancellationTokenSource.CreateLinkedTokenSource(timeout.Token);
        var weeklyProgress = WeeklySearchProgress.Supports(command)
            ? new WeeklySearchProgress(progressPath, startedUtc, SolverBudgetSeconds(payload), command) : null;
        var monitor = MonitorAsync(progressPath, monitorCancellation.Token, weeklyProgress, operation);
        try
        {
            var stdout = process.StandardOutput.ReadToEndAsync(timeout.Token);
            var stderr = process.StandardError.ReadToEndAsync(timeout.Token);
            await process.StandardInput.WriteAsync((payload?.ToJsonString() ?? "{}").AsMemory(), timeout.Token);
            process.StandardInput.Close();
            await process.WaitForExitAsync(timeout.Token);
            var output = await stdout; var error = await stderr;
            if (process.ExitCode != 0) Diagnostics.Write("Engine failure", $"{script} · {command} · exit {process.ExitCode}\n{error}");
            return EngineResponse.Parse(output, process.ExitCode);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        { throw new TimeoutException("Η εργασία ξεπέρασε το χρονικό όριο. Τα αποθηκευμένα δεδομένα διατηρούνται."); }
        finally
        {
            monitorCancellation.Cancel();
            try { await monitor; } catch (OperationCanceledException) { }
            _running.TryRemove(pid, out _);
            try { File.Delete(progressPath); } catch (IOException) { }
        }
    }
    private async Task MonitorAsync(string path, CancellationToken token, WeeklySearchProgress? weeklyProgress, SolverOperation? operation)
    {
        string previous = "";
        while (!token.IsCancellationRequested)
        {
            await Task.Delay(weeklyProgress is null ? 250 : 1000, token);
            try
            {
                if (weeklyProgress is not null)
                {
                    var update = await weeklyProgress.ReadAsync(token);
                    operation?.Report(update);
                    Progress?.Invoke(this, update);
                    continue;
                }
                if (!File.Exists(path))
                {
                    continue;
                }
                var text = await File.ReadAllTextAsync(path, token);
                if (text == previous) continue;
                previous = text;
                if (JsonNode.Parse(text) is JsonObject progress)
                {
                    operation?.Report(progress);
                    Progress?.Invoke(this, progress);
                }
            }
            catch (IOException) { }
            catch (JsonException) { }
        }
    }
    private double TimeoutSeconds(string command,JsonObject? payload)
    {
        if(command is "chat" or "login" or "website-preview" or "photo-preview" or "photo-refine")return 1200;
        if (command.Contains("generate") || command.Contains("optimiz") || command.Contains("refine") || command.Contains("recommend") || command is "improve-unlocked-teachers" or "apply-intent")
        {
            return Math.Max(180, SolverBudgetSeconds(payload)) + 180;
        }
        return 180;
    }
    private double SolverBudgetSeconds(JsonObject? payload)
    {
        double budget = 180;
        try { budget = JsonNode.Parse(File.ReadAllText(Path.Combine(RuntimeDirectory, "school_data.json")))?["solver_rules"]?["solver_time_budget_seconds"]?.GetValue<double>() ?? budget; }
        catch (Exception ex) when (ex is IOException or JsonException or InvalidOperationException) { }
        if(double.TryParse(payload?["time_budget_seconds"]?.ToString(),System.Globalization.NumberStyles.Float,System.Globalization.CultureInfo.InvariantCulture,out var requested))budget=Math.Max(budget,requested);
        return budget;
    }
    private static void Terminate(Process process)
    { try { if (!process.HasExited) process.Kill(entireProcessTree: true); } catch (InvalidOperationException) { } catch (System.ComponentModel.Win32Exception) { } }
    public void Dispose() { foreach (var process in _running.Values) Terminate(process); }
}
