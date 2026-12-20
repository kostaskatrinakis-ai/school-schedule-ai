using System.Text.Json.Nodes;
using Avalonia.Threading;
using SchoolScheduleAI.Models;
using SchoolScheduleAI.Services.Assistant;

namespace SchoolScheduleAI.Views.Assistant;

public sealed partial class AssistantHost
{
    private async Task<TelegramAssistantResult> TelegramAssistantReply(TelegramInboundMessage inbound, CancellationToken token)
    {
        var request = RemoveGreekDiacritics(inbound.PromptText).ToLowerInvariant();
        if (inbound.Attachments.Any(a => a.Path.EndsWith(".fet", StringComparison.OrdinalIgnoreCase) || a.Path.EndsWith(".ssa.json", StringComparison.OrdinalIgnoreCase)) ||
            (request.Contains("fet") && (request.Contains("εισαγωγ") || request.Contains("import"))))
            return TelegramAssistantResult.TextOnly("Η εισαγωγή FET χρειάζεται τοπική προεπισκόπηση και επιβεβαίωση. Άνοιξε «Πρόγραμμα → Εισαγωγή FET» στην εφαρμογή.");
        var model = await Dispatcher.UIThread.InvokeAsync(CurrentModel);
        var effort = await Dispatcher.UIThread.InvokeAsync(CurrentEffort);
        var tier = await Dispatcher.UIThread.InvokeAsync(CurrentServiceTier);
        if (inbound.Attachments.Count == 0)
        {
            var export = await TryTelegramExport(inbound.PromptText, token);
            if (export is not null)
                return export;
        }
        var conversation = new JsonArray(_telegram.ConversationFor(inbound.ChatId)
            .Select(x => (JsonNode?)x)
            .ToArray());
        var attachments = new JsonArray(inbound.Attachments
            .Where(x => File.Exists(x.Path))
            .Select(x => (JsonNode?)new JsonObject { ["path"] = x.Path })
            .ToArray());
        var payload = new JsonObject
        {
            ["origin"] = "telegram",
            ["prompt"] = inbound.PromptText,
            ["conversation"] = conversation,
            ["attachments"] = attachments,
            ["model"] = model,
            ["reasoning_effort"] = effort,
            ["service_tier"] = tier,
        };
        var result = await _services.Engine.CodexAsync("chat", payload, token);
        if (string.Equals(result["saved"]?.ToString(), "true", StringComparison.OrdinalIgnoreCase))
            Dispatcher.UIThread.Post(_services.Refresh);
        return TelegramAssistantResult.TextOnly(MessageFromResult(result));
    }

    private async Task<TelegramAssistantResult?> TryTelegramExport(string prompt, CancellationToken token)
    {
        var normalized = RemoveGreekDiacritics(prompt).ToLowerInvariant();
        var asksAction = new[] { "εξαγωγ", "export", "στειλε", "στειλ", "send", "ληψη" }.Any(normalized.Contains);
        if (!asksAction)
            return null;
        var directory = Path.Combine(Path.GetTempPath(), "SchoolScheduleAITelegramExports", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(directory);
        if (normalized.Contains("pdf"))
        {
            var output = Path.Combine(directory, "school_schedule.pdf");
            var result = await _services.Engine.BridgeAsync("export-pdf", new JsonObject { ["scope"] = "section", ["output_path"] = output }, token);
            if (string.Equals(result["status"]?.ToString(), "ok", StringComparison.OrdinalIgnoreCase) && File.Exists(output))
                return new TelegramAssistantResult("Έστειλα το PDF του προγράμματος στο chat.", [new TelegramOutboundDocument(output, "Πρόγραμμα PDF")]);
            return TelegramAssistantResult.TextOnly(MessageFromResult(result));
        }
        if (normalized.Contains("ics") || normalized.Contains("ical") || normalized.Contains("calendar") || normalized.Contains("ημερολογ"))
        {
            var output = Path.Combine(directory, "school_schedule.ics");
            var school = await _services.Store.LoadAsync();
            var result = await _services.Engine.ControlAsync("export-ics", new JsonObject
            {
                ["path"] = output,
                ["scope"] = "all",
                ["include_duties"] = normalized.Contains("εφημερ") || normalized.Contains("dut"),
                ["schedule_kind"] = "base",
                ["expected_schedule"] = school["base_schedule"]?.DeepClone(),
                ["expected_teaching_requirements"] = school["teaching_requirements"]?.DeepClone(),
            }, token);
            if (string.Equals(result["status"]?.ToString(), "ok", StringComparison.OrdinalIgnoreCase) && File.Exists(output))
                return new TelegramAssistantResult("Έστειλα το ημερολόγιο ICS στο chat.", [new TelegramOutboundDocument(output, "Πρόγραμμα ICS")]);
            return TelegramAssistantResult.TextOnly(MessageFromResult(result));
        }
        if (normalized.Contains("fet"))
        {
            var output = Path.Combine(directory, "school_schedule.fet");
            var result = await _services.Engine.ControlAsync("export-fet", new JsonObject { ["path"] = output }, token);
            if (string.Equals(result["status"]?.ToString(), "ok", StringComparison.OrdinalIgnoreCase) && File.Exists(output))
                return new TelegramAssistantResult("Έστειλα μόνο το .fet. Περιέχει δεδομένα του σχολείου. Τα συνοδευτικά αρχεία παραμένουν ιδιωτικά.", [new TelegramOutboundDocument(output, "School Schedule FET")]);
            return TelegramAssistantResult.TextOnly("Η εξαγωγή FET δεν ολοκληρώθηκε. Έλεγξε τη συμβατότητα στην εφαρμογή.");
        }
        if (normalized.Contains("excel") || normalized.Contains("xlsx") || normalized.Contains("αρχειο") || normalized.Contains("file"))
        {
            var kind = ExcelKindForTelegramPrompt(normalized);
            if (!string.IsNullOrWhiteSpace(kind))
            {
                var output = Path.Combine(directory, kind + ".xlsx");
                var result = await _services.Engine.ControlAsync("export-excel", new JsonObject { ["kind"] = kind, ["output_path"] = output }, token);
                if (string.Equals(result["status"]?.ToString(), "ok", StringComparison.OrdinalIgnoreCase) && File.Exists(output))
                    return new TelegramAssistantResult("Έστειλα το Excel αρχείο στο chat.", [new TelegramOutboundDocument(output, "Excel export")]);
                return TelegramAssistantResult.TextOnly(MessageFromResult(result));
            }
        }
        return null;
    }

    private static string ExcelKindForTelegramPrompt(string normalized)
    {
        if (normalized.Contains("καθηγη") || normalized.Contains("teacher")) return "teachers";
        if (normalized.Contains("μαθημα") || normalized.Contains("subject")) return "subjects";
        if (normalized.Contains("τμημ") || normalized.Contains("section")) return "sections";
        if (normalized.Contains("αιθου") || normalized.Contains("room")) return "rooms";
        if (normalized.Contains("αναθεσ") || normalized.Contains("assign") || normalized.Contains("curriculum")) return "assignments";
        if (normalized.Contains("constraint") || normalized.Contains("περιορισ")) return "constraints";
        if (normalized.Contains("εφημερ") || normalized.Contains("dut")) return "duties";
        if (normalized.Contains("προγραμμα") || normalized.Contains("schedule")) return "schedule_full";
        return "schedule_full";
    }

    private static string RemoveGreekDiacritics(string text)
    {
        var normalized = text.Normalize(System.Text.NormalizationForm.FormD);
        var chars = normalized.Where(ch => System.Globalization.CharUnicodeInfo.GetUnicodeCategory(ch) != System.Globalization.UnicodeCategory.NonSpacingMark).ToArray();
        return new string(chars).Normalize(System.Text.NormalizationForm.FormC);
    }
}
