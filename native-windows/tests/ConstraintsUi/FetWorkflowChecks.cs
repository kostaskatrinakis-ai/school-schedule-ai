using System.Text.Json.Nodes;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Threading;
using SchoolScheduleAI.Views.Pages;

internal static class FetWorkflowChecks
{
    private static IEnumerable<T> Children<T>(Window window) => window.GetLogicalDescendants().OfType<T>();
    private static Button Button(Window window, string text) =>
        Children<Button>(window).Single(b => Equals(b.Content, text));
    private static void Click(Window window, string text)
    {
        Button(window, text).RaiseEvent(new RoutedEventArgs(Avalonia.Controls.Button.ClickEvent));
        Dispatcher.UIThread.RunJobs();
    }
    private static string Text(Window window) => string.Join("\n", Children<TextBlock>(window).Select(t => t.Text));

    internal static void Run(Action<bool, string> check)
    {
        var owner = new Window();
        owner.Show();
        var requests = new List<(string Command, JsonObject Payload)>();
        var reply = new JsonObject();
        Task<JsonObject> Execute(string command, JsonObject payload, CancellationToken cancellation)
        {
            cancellation.ThrowIfCancellationRequested();
            requests.Add((command, payload));
            return Task.FromResult(reply);
        }
        const string preview = """
            {"status":"ok","saved":false,"summary":"2 τμήματα, 35 ώρες. Το σχολείο αντικαθίσταται.",
             "counts":{"sections":2,"hours":35},"can_import":true,"preview_token":"test-τ01",
             "warnings":["Απώλεια τοπικών ρυθμίσεων"],"blocking_issues":[]}
            """;
        var file = Path.Combine("test", "private", "δοκιμή.fet");
        const string apply = "Αντικατάσταση και εισαγωγή";
        foreach (var kind in new[] { "missing-token", "blocked", "error", "cancel", "backup-failed", "saved" })
        {
            requests.Clear();
            reply = JsonNode.Parse(preview)!.AsObject();
            if (kind == "missing-token") reply.Remove("preview_token");
            if (kind == "blocked") reply["blocking_issues"] = new JsonArray("Αμφίσημη υποομάδα");
            if (kind == "error") reply["status"] = "error";
            var dialog = new FetImportDialog(file, Execute);
            var result = dialog.ShowDialog<bool>(owner);
            Dispatcher.UIThread.RunJobs();
            check(requests.Count == 1 && requests[0].Command == "preview-fet" &&
                requests[0].Payload["path"]?.ToString() == file, "Only preview runs when opening.");
            check(Text(dialog).Contains("35 ώρες") && Text(dialog).Contains("Απώλεια") &&
                !Text(dialog).Contains("private"), "Show summary and warnings without disclosing directories.");
            if (kind == "blocked") check(Text(dialog).Contains("Αμφίσημη"), "Explain blocking issues.");
            var confirm = Children<CheckBox>(dialog).Single();
            var valid = kind is "cancel" or "backup-failed" or "saved";
            check(!Button(dialog, apply).IsEnabled && confirm.IsEnabled == valid, "No implicit confirmation.");
            Click(dialog, apply);
            check(requests.Count == 1, "A forced click before confirmation cannot submit.");
            if (kind is "backup-failed" or "saved")
            {
                confirm.IsChecked = true;
                check(Button(dialog, apply).IsEnabled, "Explicit confirmation enables submission.");
                reply = kind == "saved"
                    ? new JsonObject { ["status"] = "ok", ["saved"] = true, ["backup_path"] = "copy.json" }
                    : new JsonObject { ["status"] = "error", ["saved"] = false, ["errors"] = new JsonArray("Αποτυχία αντιγράφου") };
                Click(dialog, apply);
                check(requests.Count == 2 && requests[1].Command == "import-fet" &&
                    requests[1].Payload["path"]?.ToString() == file && requests[1].Payload["confirm"]?.GetValue<bool>() == true &&
                    requests[1].Payload["preview_token"]?.ToString() == "test-τ01", "Commit the reviewed token and file only.");
                if (kind == "backup-failed")
                {
                    check(!result.IsCompleted && Text(dialog).Contains("Αποτυχία αντιγράφου"), "A backup failure cannot signal success.");
                    Click(dialog, apply);
                    check(requests.Count == 2, "A failed token cannot be reused.");
                }
            }
            if (!result.IsCompleted) dialog.Close(false);
            check(result.IsCompletedSuccessfully && result.Result == (kind == "saved"), "Only saved=true may indicate success.");
        }

        requests.Clear();
        var comparison = new FetComparisonDialog("", Execute, () => Task.FromResult<string?>("manual.exe"));
        var accepted = comparison.ShowDialog<bool>(owner);
        Dispatcher.UIThread.RunJobs();
        const string compare = "Σύγκριση λύσεων";
        const string accept = "Αποδοχή και αποθήκευση";
        reply = new JsonObject { ["status"] = "ok", ["executable"] = "detected.exe", ["version"] = "7.11.0" };
        Click(comparison, "Εντοπισμός FET");
        check(requests.Count == 1 && requests[0].Command == "detect-fet" &&
            Children<TextBox>(comparison).Any(b => b.Text == "detected.exe"), "Populate detected path without saving it.");
        const string comparisonJson = """
            {"status":"ok","saved":false,"comparison_id":"test-π02","summary":"Το OR-Tools έχει ένα λιγότερο κενό.\nΚαι οι δύο λύσεις καλύπτουν τις αναθέσεις.","candidates":[
             {"engine":"fet","feasible":true,"covered":35,"total":35,"gaps":3,"seconds":1.25,"hard_errors":0,"preference_score":-4.5,"preference_percent":82.5,"details":"Πλήρες πρόγραμμα"},
             {"engine":"ortools","feasible":true,"covered":35,"total":35,"gaps":2,"seconds":0.9,"hard_errors":0,"preference_score":0,"preference_percent":null,"details":""}]}
            """;
        foreach (var reason in new[] { "feasible", "hard_errors", "covered", "missing-id", "path-change", "stale", "accepted" })
        {
            reply = JsonNode.Parse(comparisonJson)!.AsObject();
            var candidate = reply["candidates"]![1]!.AsObject();
            if (reason == "feasible") candidate["feasible"] = false;
            if (reason == "hard_errors") candidate["hard_errors"] = 1;
            if (reason == "covered") candidate["covered"] = 34;
            if (reason == "accepted") candidate["preference_percent"] = 0;
            if (reason == "stale") candidate["preference_percent"] = 100;
            if (reason == "missing-id") reply.Remove("comparison_id");
            Click(comparison, compare);
            check(requests[^1].Command == "compare-fet" && requests[^1].Payload["seconds"]?.GetValue<int>() == 15 &&
                requests[^1].Payload["executable"]?.ToString() == (reason is "accepted" or "stale" ? "manual.exe" : "detected.exe"),
                "Compare using the visible executable and per-engine time budget.");
            check(!Button(comparison, accept).IsEnabled, "No solution may be accepted by default.");
            if (reason == "missing-id")
            {
                check(!Children<RadioButton>(comparison).Any(), "An incomplete comparison cannot be accepted.");
                continue;
            }
            check(Text(comparison).Contains("35 / 35") && Text(comparison).Contains("-4,5") &&
                Text(comparison).Contains("1,25 δευτ."), "Show numeric coverage, score and time in Greek.");
            check(Text(comparison).Contains("Ικανοποίηση προτιμήσεων") && Text(comparison).Contains("82,5%") &&
                Children<TextBlock>(comparison).Any(t => t.Text == (reason == "accepted" ? "0%" : reason == "stale" ? "100%" : "—")),
                "Format percentages independently of raw preference points, with a dash only for missing values.");
            check(Text(comparison).Contains("Εξήγηση του τοπικού βοηθού") &&
                Text(comparison).Contains(reply["summary"]!.ToString()), "Show the full local explanation including line breaks.");
            var choices = Children<RadioButton>(comparison).ToArray();
            check(choices.Length == 2 && Equals(choices[0].Content, "OR-Tools") &&
                choices[0].IsEnabled == (reason is "path-change" or "stale" or "accepted"), "Only full and checked solutions are available.");
            choices[1].IsChecked = true;
            check(Button(comparison, accept).IsEnabled, "Selection enables explicit acceptance.");
            if (reason == "path-change")
            {
                Click(comparison, "Επιλογή .exe…");
                check(!Button(comparison, accept).IsEnabled && !Children<RadioButton>(comparison).Any(), "Changed inputs invalidate the comparison.");
            }
            if (reason is not ("stale" or "accepted")) continue;
            reply = reason == "accepted"
                ? new JsonObject { ["status"] = "ok", ["saved"] = true, ["backup_path"] = "copy.json" }
                : new JsonObject { ["status"] = "error", ["saved"] = false, ["errors"] = new JsonArray("Άλλαξαν τα δεδομένα.") };
            Click(comparison, accept);
            check(requests[^1].Command == "accept-fet-comparison" && requests[^1].Payload.Count == 2 &&
                requests[^1].Payload["comparison_id"]?.ToString() == "test-π02" && requests[^1].Payload["engine"]?.ToString() == "fet",
                "Accept exactly the selected engine from this comparison without changing solver settings.");
            if (reason == "stale") check(!accepted.IsCompleted && !Button(comparison, accept).IsEnabled, "Reject stale solutions.");
        }
        check(accepted.IsCompletedSuccessfully && accepted.Result, "Only a saved selection signals success.");
        owner.Close();
    }
}
