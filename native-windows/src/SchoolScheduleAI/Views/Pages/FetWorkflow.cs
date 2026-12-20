using System.Text.Json.Nodes;
using SchoolScheduleAI.Services;

namespace SchoolScheduleAI.Views.Pages;

internal static class FetWorkflow
{
    internal const string ExportNotice =
        "Δίπλα στο .fet δημιουργούνται τα συνοδευτικά αρχεία .mapping.json και .ssa.json. Περιέχουν δεδομένα του σχολείου. Φύλαξε και τα τρία αρχεία μαζί σε ιδιωτικό φάκελο.";

    internal static string Text(JsonObject reply, string key) =>
        reply[key] is JsonValue value && value.TryGetValue<string>(out var text) ? text.Trim() : "";

    internal static bool Flag(JsonObject reply, string key) =>
        reply[key] is JsonValue value && value.TryGetValue<bool>(out var flag) && flag;

    internal static bool Success(JsonObject reply) =>
        Text(reply, "status") == "ok" && reply["errors"] is null or JsonArray { Count: 0 };

    internal static string[] Lines(JsonObject reply, string key) =>
        reply[key] is JsonArray items
            ? items.OfType<JsonValue>().Select(item => item.ToString().Trim()).Where(line => line.Length > 0).ToArray()
            : [];

    internal static string Failure(JsonObject reply, string fallback)
    {
        var errors = Lines(reply, "errors");
        if (errors.Length > 0) return string.Join("\n", errors);
        return Text(reply, "message") is { Length: > 0 } message ? message : fallback;
    }

    // Only the save receipt invalidates local drafts. A preview or comparison never does.
    internal static async Task SavedAsync(AppServices services, bool replacedSchool)
    {
        services.Session.Remove("schedule_candidate");
        services.Session.Remove("schedule_solver_diagnostics");
        services.Session.Remove("emergency_candidate");
        if (replacedSchool)
        {
            foreach (var key in new[] { "main_locked_teacher_ids", "live_plan", "edit_subject_id", "availability_target", "source_import_preview" })
                services.Session.Remove(key);
        }
        var message = replacedSchool
            ? "Η εισαγωγή FET ολοκληρώθηκε. Δημιουργήθηκε αυτόματο αντίγραφο ασφαλείας των προηγούμενων δεδομένων."
            : "Το ελεγμένο πρόγραμμα αποθηκεύτηκε. Δημιουργήθηκε αντίγραφο ασφαλείας και η προεπιλεγμένη μηχανή παρέμεινε ίδια.";
        try { services.SaveSession(); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            message += "\nΔεν αποθηκεύτηκε η εκκαθάριση των παλιών προτάσεων. Απόρριψέ τες αν εμφανιστούν ξανά.";
        }
        services.Refresh();
        await services.Dialogs.InfoAsync(replacedSchool ? "Εισαγωγή FET" : "Αποδοχή λύσης", message);
    }
}
