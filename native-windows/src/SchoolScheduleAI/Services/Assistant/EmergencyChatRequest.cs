using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Services.Assistant;

internal static class EmergencyChatRequest
{
    public static async Task<string?> TryAsync(AppServices services, string prompt, string normalized, CancellationToken token)
    {
        if (!normalized.Contains("εκτακ") || !(normalized.Contains("λειπ") || normalized.Contains("απουσ")) ||
            !new[] { "βγαλε", "φτιαξ", "δημιουργ", "προταση", "ετοιμασ" }.Any(normalized.Contains)) return null;
        var prepared = await services.Engine.ControlAsync("prepare-emergency-request", new JsonObject { ["text"] = prompt }, token);
        if (prepared["payload"] is not JsonObject payload) return ScheduleData.S(prepared, "message", "Χρειάζονται ακριβέστερα στοιχεία απουσίας.");
        var result = await services.Engine.ControlAsync("generate-emergency-schedule-candidate", payload, token);
        if (result["emergency_plan"] is not JsonObject plan)
            return ScheduleData.S(prepared, "message") + "\n" + string.Join("\n", (result["errors"] as JsonArray ?? []).Select(e => e?.ToString()));
        services.Session["emergency_candidate"] = result.DeepClone();
        services.SaveSession();
        await services.RequestNavigationAsync("emergency");
        services.Refresh();
        var gaps = ScheduleData.Objects(plan["supervision_gaps"]).Select(g => ScheduleData.S(g, "message"));
        return ScheduleData.S(prepared, "message") + "\nΔημιουργήθηκε ελεγμένη πρόταση έκτακτου. Δες τις μετακινήσεις και τις ώρες επίβλεψης στην οθόνη Έκτακτο. Η αποθήκευση γίνεται με Αποδοχή· το κανονικό πρόγραμμα παραμένει ίδιο.\n" + string.Join("\n", gaps);
    }
}
