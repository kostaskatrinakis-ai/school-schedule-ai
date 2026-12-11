using System.Diagnostics;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Services;

internal static class EngineIntegrationChecks
{
    internal static async Task RunAsync(string installedRuntime)
    {
        if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException("Windows process-tree cancellation test");
        var root = Path.Combine(Path.GetTempPath(), "school-solver-engine-" + Guid.NewGuid().ToString("N"));
        var previous = Environment.GetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR");
        try
        {
            var runtime = Path.Combine(root, "runtime");
            Directory.CreateDirectory(Path.Combine(runtime, "scripts"));
            // The fixture never imports or changes school data. Use the release's embedded Python.
            var python = Path.Combine(runtime, ".python"); Directory.CreateDirectory(python);
            foreach (var file in Directory.EnumerateFiles(Path.Combine(installedRuntime, ".python")))
                File.Copy(file, Path.Combine(python, Path.GetFileName(file)));
            Environment.SetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR", root);
            await File.WriteAllTextAsync(Path.Combine(runtime, "scripts", "timetable_agent_control.py"), """
                import json, os, subprocess, sys, time
                payload = json.load(sys.stdin)
                if payload.get('mode') == 'error':
                    print(json.dumps({'status': 'error', 'message': 'Ελεγχόμενο σφάλμα δοκιμής'}))
                    sys.exit(2)
                if payload.get('mode') == 'cancel':
                    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'])
                    with open(payload['child_pid_path'], 'w') as stream:
                        stream.write(str(child.pid))
                    time.sleep(90)
                path = os.environ['SCHOOL_SCHEDULE_WEEKLY_PROGRESS_PATH']
                with open(path, 'w', encoding='utf-8') as stream:
                    json.dump({'stage': 'weekly_search', 'budget_seconds': 60, 'has_incumbent': True,
                               'has_new_solution': True, 'entries': 311}, stream)
                time.sleep(1.5)
                print(json.dumps({'status': 'ok', 'saved': False, 'message': 'Δοκιμή ολοκληρώθηκε'}))
                """);
            using var engine = new PythonEngine();
            SolverOperation? active = null; var notifications = 0;
            engine.SolverOperationStarted += (_, operation) => active = operation;
            engine.Progress += (_, progress) => { if (progress["entries"]?.ToString() == "311") notifications++; };
            var result = await engine.ControlAsync("generate-schedule-candidate", new() { ["time_budget_seconds"] = 60 });
            Ensure(result["status"]?.ToString() == "ok" && active!.Snapshot().IsCompleted && notifications > 0,
                "Successful engine process publishes real feedback and completes the modal operation");
            try
            {
                await engine.ControlAsync("optimize-schedule-candidate", new() { ["mode"] = "error" });
                throw new Exception("Expected controlled engine error");
            }
            catch (InvalidOperationException ex) when (ex.Message.Contains("Ελεγχόμενο")) { }
            Ensure(active!.Snapshot().IsCompleted, "Engine failure completes the modal operation before surfacing the error");

            var childPidPath = Path.Combine(root, "child.pid");
            var pending = engine.ControlAsync("generate-schedule-candidate", new() { ["mode"] = "cancel", ["child_pid_path"] = childPidPath });
            for (var i = 0; !File.Exists(childPidPath) && i < 200; i++) await Task.Delay(50);
            Ensure(File.Exists(childPidPath), "Cancellation fixture actually starts a descendant solver process");
            var childPid = int.Parse(await File.ReadAllTextAsync(childPidPath));
            active!.RequestCancellation();
            try { await pending; throw new Exception("Expected cancellation"); }
            catch (OperationCanceledException) { }
            var running = true;
            for (var i = 0; running && i < 100; i++)
            {
                try { using var child = Process.GetProcessById(childPid); running = !child.HasExited; }
                catch (ArgumentException) { running = false; }
                if (running) await Task.Delay(50);
            }
            Ensure(!running && active.Snapshot().IsCompleted, "Cancel terminates the engine and its descendant before modal completion");
            Ensure(!Directory.EnumerateFiles(runtime, ".progress-*.json").Any(), "All success, error and cancellation notifications are cleaned up");
        }
        finally
        {
            Environment.SetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR", previous);
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
    }

    private static void Ensure(bool condition, string name)
    { if (!condition) throw new Exception(name); Console.WriteLine("PASS " + name); }
}
