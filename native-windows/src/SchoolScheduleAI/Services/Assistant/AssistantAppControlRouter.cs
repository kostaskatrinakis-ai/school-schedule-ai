using System.Globalization;
using System.Text;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Models;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Pages;

namespace SchoolScheduleAI.Services.Assistant;

public sealed class AssistantAppControlRouter(AppServices services)
{
    public async Task<string?> TryHandleAsync(string prompt, IReadOnlyList<AssistantAttachment> attachments, CancellationToken token)
    {
        var normalized = Normalize(prompt);
        if (string.IsNullOrWhiteSpace(normalized))
            return null;

        if (attachments.Count == 0 && await EmergencyChatRequest.TryAsync(services, prompt, normalized, token) is { } emergency)
            return emergency;

        if (!LooksLikeAppControl(normalized))
            return null;

        if (await TryCodexControl(normalized, token) is { } codex)
            return codex;
        if (await TryScheduleEditorControl(normalized) is { } editor)
            return editor;
        if (TryPreferenceControl(normalized) is { } preference)
            return preference;
        if (await TryDiagnosticsControl(normalized) is { } diagnostics)
            return diagnostics;
        if (await TryExportImportControl(normalized, token) is { } export)
            return export;
        if (await TryNavigationControl(normalized) is { } navigation)
            return navigation;

        return null;
    }

    public static bool LooksLikeSourceImport(string normalized, IReadOnlyList<AssistantAttachment> attachments) =>
        ContainsAny(normalized, "καταχωρι", "εισαγωγ", "διαβασ", "αναγνωρισ", "preview", "import") &&
        (ContainsAny(normalized, "ιστοσελ", "website", "url", "http://", "https://") || attachments.Any(IsImage));

    private async Task<string?> TryCodexControl(string normalized, CancellationToken token)
    {
        if (!ContainsAny(normalized, "codex", "openai"))
            return null;
        if (ContainsAny(normalized, "αποσυνδεσ", "logout", "sign out"))
            return MessageFromResult(await services.Engine.CodexAsync("logout", new JsonObject(), token), "Ξεκίνησε αποσύνδεση OpenAI/Codex.");
        if (ContainsAny(normalized, "συνδεσ", "login", "sign in"))
            return MessageFromResult(await services.Engine.CodexAsync("login", new JsonObject(), token), "Άνοιξε η σύνδεση OpenAI/Codex.");
        if (ContainsAny(normalized, "ελεγχ", "status", "refresh"))
            return MessageFromResult(await services.Engine.CodexAsync("status", new JsonObject(), token), "Ο έλεγχος σύνδεσης OpenAI/Codex ολοκληρώθηκε.");
        if (ContainsAny(normalized, "μοντελ", "models"))
            return MessageFromResult(await services.Engine.CodexAsync("models", new JsonObject(), token), "Η λίστα μοντέλων ανανεώθηκε.");
        return null;
    }

    private async Task<string?> TryScheduleEditorControl(string normalized)
    {
        if (!ContainsAny(normalized, "επεξεργαστ", "editor") || !ContainsAny(normalized, "προγραμμα", "schedule", "timetable"))
            return null;
        var school = await services.Store.LoadAsync();
        await new ScheduleEditorDialog(services, school).ShowAsync();
        services.Refresh();
        return "Άνοιξα τον επεξεργαστή αποθηκευμένου προγράμματος.";
    }

    private string? TryPreferenceControl(string normalized)
    {
        if (ContainsAny(normalized, "θεμα", "εμφανιση", "theme", "appearance"))
        {
            if (ContainsAny(normalized, "σκουρο", "σκοτειν", "dark"))
            {
                services.Preferences.Set("theme", "dark");
                return "Άλλαξα το θέμα εμφάνισης σε σκούρο.";
            }
            if (ContainsAny(normalized, "φωτειν", "light"))
            {
                services.Preferences.Set("theme", "light");
                return "Άλλαξα το θέμα εμφάνισης σε φωτεινό.";
            }
            if (ContainsAny(normalized, "συστημα", "system", "auto"))
            {
                services.Preferences.Set("theme", "system");
                return "Άλλαξα το θέμα εμφάνισης σε σύστημα.";
            }
        }

        if (ContainsAny(normalized, "πλοηγ", "sidebar", "rail"))
        {
            if (ContainsAny(normalized, "κρυψ", "αποκρυψ", "hide"))
            {
                services.Preferences.Set("navigation_visible", false);
                return "Έκρυψα την πλοήγηση.";
            }
            if (ContainsAny(normalized, "εμφαν", "δειξ", "show", "open"))
            {
                services.Preferences.Set("navigation_visible", true);
                return "Εμφάνισα την πλοήγηση.";
            }
        }

        return null;
    }

    private async Task<string?> TryDiagnosticsControl(string normalized)
    {
        if (!ContainsAny(normalized, "diagnostic", "διαγνωσ", "support bundle", "bundle") || !ContainsAny(normalized, "εξαγωγ", "export"))
            return null;
        var path = await services.Dialogs.SaveFileAsync("Εξαγωγή diagnostics", "school-schedule-diagnostics.json", ["*.json"]);
        if (path is null)
            return "Ακυρώθηκε η εξαγωγή diagnostics.";
        await DiagnosticsBundle.ExportAsync(services, path);
        return "Εξήχθη το diagnostics bundle.";
    }

    private async Task<string?> TryExportImportControl(string normalized, CancellationToken token)
    {
        if (ContainsAny(normalized, "html", "ιστοσελ", "δημοσιευ") && ContainsAny(normalized, "εξαγωγ", "export", "δημοσιευ", "publish"))
            return await ExportControl("export-public-html", "Εξαγωγή HTML", "school_schedule.html", ["*.html"], new JsonObject(), token);
        if (ContainsAny(normalized, "ημερολογ", "ics", "ical", "calendar") && ContainsAny(normalized, "εξαγωγ", "export", "ληψη"))
            return await ExportIcsControl(normalized, token);
        if (normalized.Contains("fet") && ContainsAny(normalized, "εισαγωγ", "import"))
        {
            if (!await FetImportDialog.ShowAsync(services, token)) return "Δεν εφαρμόστηκε εισαγωγή FET.";
            await services.RequestNavigationAsync("schedule");
            return "Η εισαγωγή FET ολοκληρώθηκε με αντίγραφο ασφαλείας.";
        }
        if (normalized.Contains("fet") && ContainsAny(normalized, "εξαγωγ", "export", "αρχειο", "ληψη"))
        {
            var school = await services.Store.LoadAsync(token);
            await new ScheduleExportDialog(services, school, "all", null, "fet").ShowAsync();
            return "Άνοιξα την εξαγωγή FET. " + FetWorkflow.ExportNotice;
        }
        if (normalized.Contains("pdf") && ContainsAny(normalized, "εξαγωγ", "export", "ληψη"))
        {
            if (ContainsAny(normalized, "ομαδ", "group"))
            {
                var school = await services.Store.LoadAsync(token);
                if (ScheduleData.IsGel(school))
                {
                    var groups = ScheduleData.Objects(school["sections"]).Where(s => ScheduleData.IsGelGroup(school, s))
                        .Select(s => ScheduleData.S(s, "id")).ToHashSet();
                    var matches = MatchedIds(school, "sections", normalized).Where(groups.Contains).ToArray();
                    var target = matches.Length == 1 ? matches[0] : null;
                    await new ScheduleExportDialog(services, school, "section", target, "pdf", selectedOnly: target != null).ShowAsync();
                    return "Άνοιξα την εξαγωγή PDF για τμήματα και ομάδες ΓΕΛ.";
                }
            }
            var path = await services.Dialogs.SaveFileAsync("Εξαγωγή PDF", "school_schedule.pdf", ["*.pdf"]);
            if (path is null)
                return "Ακυρώθηκε η εξαγωγή PDF.";
            var result = await services.Engine.BridgeAsync("export-pdf", new JsonObject { ["scope"] = "section", ["output_path"] = path }, token);
            return MessageFromResult(result, "Δημιουργήθηκε το PDF.");
        }
        if (ContainsAny(normalized, "εισαγωγ", "import") && ExcelKind(normalized) is { } importKind)
            return await ImportControl("import-excel", "Εισαγωγή Excel", ["*.xlsx", "*.xls"], new JsonObject { ["kind"] = importKind.kind }, token, "input_path");
        if (ContainsAny(normalized, "εξαγωγ", "export") && ExcelKind(normalized) is { } exportKind)
            return await ExportControl("export-excel", "Εξαγωγή Excel", exportKind.fileName, ["*.xlsx"], new JsonObject { ["kind"] = exportKind.kind }, token);
        return null;
    }

    private async Task<string> ExportIcsControl(string normalized, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var school = await services.Store.LoadAsync();
        var matchedTeacherId = MatchedIds(school, "teachers", normalized).FirstOrDefault();
        var scope = matchedTeacherId is not null || ContainsAny(normalized, "εκπαιδευτικ", "teacher", "καθηγη") ? "teacher" : ContainsAny(normalized, "τμημα", "section") ? "section" : "all";
        var entityId = scope == "teacher"
            ? matchedTeacherId
            : scope == "section"
                ? MatchedIds(school, "sections", normalized).FirstOrDefault()
                : null;
        await new ScheduleExportDialog(services, school, scope, entityId, "ics").ShowAsync();
        return "Άνοιξα την εξαγωγή ημερολογίου με έλεγχο ημερομηνιών και στόχου.";
    }

    private async Task<string> ExportControl(string command, string title, string defaultName, string[] patterns, JsonObject payload, CancellationToken token, string pathKey = "output_path")
    {
        var path = await services.Dialogs.SaveFileAsync(title, defaultName, patterns);
        if (path is null)
            return "Ακυρώθηκε η εξαγωγή.";
        payload[pathKey] = path;
        var result = await services.Engine.ControlAsync(command, payload, token);
        services.Refresh();
        return MessageFromResult(result, "Η εξαγωγή ολοκληρώθηκε.");
    }

    private async Task<string> ImportControl(string command, string title, string[] patterns, JsonObject payload, CancellationToken token, string pathKey)
    {
        var path = await services.Dialogs.OpenFileAsync(title, patterns);
        if (path is null)
            return "Ακυρώθηκε η εισαγωγή.";
        payload[pathKey] = path;
        var result = await services.Engine.ControlAsync(command, payload, token);
        services.Refresh();
        return MessageFromResult(result, "Η εισαγωγή ολοκληρώθηκε.");
    }

    private async Task<string?> TryNavigationControl(string normalized)
    {
        if (!ContainsAny(normalized, "ανοιξ", "πηγαιν", "μεταφερ", "σελιδα", "καρτελα", "δειξ", "open", "show", "go to"))
            return null;
        if (ContainsAny(normalized, "γελ", "προσανατολισ", "τυπο σχολει", "gel group", "school type") &&
            ContainsAny(normalized, "δημιουργ", "βαλε", "φτιαξ", "αλλαξ", "φορτωσ", "διαγραφ", "create", "change", "load", "delete"))
            return null;
        var page = PageKey(normalized);
        if (page is null)
            return null;
        await services.RequestNavigationAsync(page);
        return "Άνοιξα τη σελίδα " + PageTitle(page) + ".";
    }

    private static (string kind, string fileName)? ExcelKind(string normalized)
    {
        if (ContainsAny(normalized, "ανα ημερα", "by day")) return ("schedule_by_day", "schedule_by_day.xlsx");
        if (ContainsAny(normalized, "ανα καθηγητ", "by teacher")) return ("schedule_by_teacher", "schedule_by_teacher.xlsx");
        if (ContainsAny(normalized, "ανα τμημα", "by section", "ανα ομαδα γελ", "ανα ομαδα προσανατολισ", "by gel group")) return ("schedule_by_section", "schedule_by_section.xlsx");
        if (ContainsAny(normalized, "εφημερ", "duties", "duty")) return ("duties", "duties.xlsx");
        if (ContainsAny(normalized, "εκτακ", "emergency")) return ("emergency", "emergency.xlsx");
        if (ContainsAny(normalized, "προγραμμα", "schedule", "timetable")) return ("schedule_full", "schedule_full.xlsx");
        if (ContainsAny(normalized, "αναθεσ", "curriculum", "assignments")) return ("assignments", "assignments.xlsx");
        if (ContainsAny(normalized, "περιορισμ", "constraints", "availability", "διαθεσιμοτητ")) return ("constraints", "constraints.xlsx");
        if (ContainsAny(normalized, "εκπαιδευτικ", "καθηγητ", "teachers")) return ("teachers", "teachers.xlsx");
        if (ContainsAny(normalized, "μαθημα", "subjects")) return ("subjects", "subjects.xlsx");
        if (ContainsAny(normalized, "αιθουσ", "rooms")) return ("rooms", "rooms.xlsx");
        if (ContainsAny(normalized, "τμημα", "sections")) return ("sections", "sections.xlsx");
        return null;
    }

    public static string Normalize(string text)
    {
        var normalized = text.Normalize(NormalizationForm.FormD);
        var builder = new StringBuilder(normalized.Length);
        foreach (var ch in normalized)
            if (CharUnicodeInfo.GetUnicodeCategory(ch) != UnicodeCategory.NonSpacingMark)
                builder.Append(char.ToLowerInvariant(ch));
        return builder.ToString().Normalize(NormalizationForm.FormC);
    }

    public static bool LooksLikeAppControl(string normalized) => ContainsAny(normalized,
        "ανοιξ", "πηγαιν", "δειξ", "κλεισ", "κρυψ", "εμφαν", "μεταφερ", "αλλαξ", "βαλε", "θεσε", "κανε", "τρεξ",
        "δημιουργ", "φτιαξ", "καθαρισ", "διαγραφ", "ελεγξ", "επανελεγχ", "ανανεωσ", "φορτωσ", "συνδεσ", "αποσυνδεσ",
        "δημοσιευ", "εξαγωγ", "εισαγωγ", "αποθηκευσ", "απορριψ", "αποδεξ", "δεξου", "ακυρωσ", "open", "show", "close",
        "hide", "go to", "set", "change", "run", "generate", "clear", "delete", "refresh", "reload", "login", "logout", "publish",
        "export", "import", "save", "accept", "reject", "νεο chat", "νεα συνομιλ", "new chat", "καινουργια συνομιλ");

    private static string? PageKey(string normalized)
    {
        if (ContainsAny(normalized, "ρυθμ", "settings", "preferences")) return "settings";
        if (ContainsAny(normalized, "αποθηκευμεν", "αρχει", "archive", "archives", "saved")) return "archives";
        if (ContainsAny(normalized, "εκτακ", "αναπληρωσ", "emergency")) return "emergency";
        if (ContainsAny(normalized, "εφημερ", "duties", "duty")) return "duties";
        if (ContainsAny(normalized, "ελεγχ", "validation", "diagnostic")) return "validation";
        if (ContainsAny(normalized, "περιορισ", "διαθεσιμοτητ", "constraint", "constraints", "availability")) return "constraints";
        if (ContainsAny(normalized, "αναθεσ", "curriculum", "assignments")) return "curriculum";
        if (ContainsAny(normalized, "εκπαιδευτικ", "καθηγητ", "teacher", "teachers")) return "teachers";
        if (ContainsAny(normalized, "μαθημα", "subject", "subjects")) return "subjects";
        if (ContainsAny(normalized, "τμημα", "τμηματα", "δομη", "αιθουσ", "section", "sections", "room", "rooms")) return "sections";
        if (ContainsAny(normalized, "live", "ζωνταν")) return "live";
        if (ContainsAny(normalized, "προγραμμα", "schedule", "timetable")) return "schedule";
        if (ContainsAny(normalized, "τυπο σχολει", "ομαδεσ γελ", "ομαδες γελ", "προσανατολισ", "school type", "gel group")) return "sections";
        return null;
    }

    private static string PageTitle(string page) => page switch
    {
        "sections" => "Τμήματα & Δομή",
        "teachers" => "Εκπαιδευτικοί",
        "subjects" => "Μαθήματα",
        "curriculum" => "Αναθέσεις",
        "constraints" => "Περιορισμοί",
        "live" => "Live",
        "schedule" => "Πρόγραμμα",
        "emergency" => "Έκτακτο Πρόγραμμα",
        "archives" => "Αποθηκευμένα",
        "duties" => "Εφημερίες",
        "validation" => "Έλεγχος",
        "settings" => "Ρυθμίσεις",
        _ => page,
    };

    private static IEnumerable<string> MatchedIds(JsonObject school, string collection, string normalized)
    {
        foreach (var item in ScheduleData.Objects(school[collection]))
        {
            var id = ScheduleData.S(item, "id");
            var name = ScheduleData.S(item, "name");
            if (string.IsNullOrWhiteSpace(id))
                continue;
            if (normalized.Contains(Normalize(id)) || (!string.IsNullOrWhiteSpace(name) && normalized.Contains(Normalize(name))))
                yield return id;
        }
    }

    private static bool ContainsAny(string text, params string[] needles) => needles.Any(text.Contains);

    private static bool IsImage(AssistantAttachment attachment) => Path.GetExtension(attachment.Path).ToLowerInvariant() is ".png" or ".jpg" or ".jpeg" or ".webp" or ".gif" or ".heic" or ".heif" or ".tif" or ".tiff";

    private static string MessageFromResult(JsonObject result, string fallback)
    {
        foreach (var key in new[] { "message", "response", "answer", "output" })
        {
            var value = result[key]?.ToString();
            if (!string.IsNullOrWhiteSpace(value))
                return value;
        }
        if (result["applied"] is JsonArray applied)
        {
            var text = string.Join("\n", applied.Select(x => x?.ToString()).Where(x => !string.IsNullOrWhiteSpace(x)));
            if (!string.IsNullOrWhiteSpace(text))
                return text;
        }
        if (result["errors"] is JsonArray errors)
        {
            var text = string.Join("\n", errors.Select(x => x?.ToString()).Where(x => !string.IsNullOrWhiteSpace(x)));
            if (!string.IsNullOrWhiteSpace(text))
                return text;
        }
        return fallback;
    }
}
