using System.Text.Json;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Services;

internal sealed class WeeklySearchProgress(string path, DateTime startedUtc, double configuredBudgetSeconds,
    string command = "generate-schedule-candidate")
{
    private JsonObject? _latest;

    internal static bool Supports(string command) => command is "generate-schedule" or
        "generate-schedule-candidate" or "optimize-schedule-candidate" or
        "refine-schedule-candidate" or "improve-unlocked-teachers";

    internal async Task<JsonObject> ReadAsync(CancellationToken token)
    {
        try
        {
            // An earlier request's incumbent must never look like a newly found solution.
            if (File.Exists(path) && File.GetLastWriteTimeUtc(path) >= startedUtc)
            {
                // This is a disposable notification, never the solver checkpoint.
                await using var stream = new FileStream(path, FileMode.Open, FileAccess.Read,
                    FileShare.ReadWrite | FileShare.Delete, 4096, FileOptions.Asynchronous);
                using var reader = new StreamReader(stream);
                if (JsonNode.Parse(await reader.ReadToEndAsync(token)) is JsonObject update &&
                    update["stage"]?.ToString() == "weekly_search") _latest = update;
            }
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        catch (JsonException) { }

        var elapsed = Math.Max(0, (DateTime.UtcNow - startedUtc).TotalSeconds);
        var budget = Number(_latest, "budget_seconds", configuredBudgetSeconds);
        var hasNewSolution = IsTrue(_latest, "has_new_solution");
        var hasIncumbent = IsTrue(_latest, "has_incumbent");
        var entries = (int)Math.Min(int.MaxValue, Number(_latest, "entries", 0));
        var activity = hasNewSolution
            ? $"Βρέθηκε έγκυρη πρόταση με {entries} καταχωρίσεις μαθημάτων. Συνεχίζεται η βελτίωσή της."
            : hasIncumbent ? "Υπάρχει έγκυρο πρόγραμμα ως βάση. Αναζητείται καλύτερη πρόταση."
            : command is "optimize-schedule-candidate" or "improve-unlocked-teachers"
                ? "Ελέγχονται οι μη ικανοποιημένες προτιμήσεις και αναζητείται καλύτερο πρόγραμμα."
            : command is "generate-schedule" or "generate-schedule-candidate"
                ? "Αναζητείται το πρώτο έγκυρο πρόγραμμα."
                : "Ελέγχονται οι οδηγίες και αναζητείται καλύτερο πρόγραμμα.";
        var message = $"{activity}\nΧρόνος: {Duration(elapsed)} · Όριο αναζήτησης: {Duration(budget)}. " +
                      "Το όριο αφορά τη συνολική αναζήτηση και βελτίωση. Η πρόταση εμφανίζεται όταν αυτή ολοκληρωθεί.";
        return new JsonObject { ["stage"] = "weekly_search", ["message"] = message, ["activity"] = activity,
            ["elapsed_seconds"] = elapsed, ["budget_seconds"] = budget,
            ["has_new_solution"] = hasNewSolution, ["entries"] = entries };
    }

    private static bool IsTrue(JsonObject? value, string field) =>
        string.Equals(value?[field]?.ToString(), "true", StringComparison.OrdinalIgnoreCase);

    private static string Duration(double seconds)
    {
        var value = TimeSpan.FromSeconds(Math.Max(0, seconds));
        return $"{(int)value.TotalMinutes:00}:{value.Seconds:00}";
    }

    private static double Number(JsonObject? value, string field, double fallback) =>
        double.TryParse(value?[field]?.ToString(), System.Globalization.NumberStyles.Float,
            System.Globalization.CultureInfo.InvariantCulture, out var number) && double.IsFinite(number) && number >= 0
            ? number : fallback;
}
