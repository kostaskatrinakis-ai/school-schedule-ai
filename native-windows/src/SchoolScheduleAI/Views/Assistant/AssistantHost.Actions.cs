using Avalonia.Input;
using Avalonia.Threading;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Avalonia.Platform.Storage;
using SchoolScheduleAI.Models;
using SchoolScheduleAI.Services.Assistant;
using SchoolScheduleAI.Views.Pages;

namespace SchoolScheduleAI.Views.Assistant;

public sealed partial class AssistantHost
{
    private async Task<bool> TryHandleOwnedAssistantWorkflow(string prompt, CancellationToken token)
    {
        var normalized = AssistantAppControlRouter.Normalize(prompt);
        if (SourceImportCommand(prompt) is { } sourceCommand)
        {
            var message = await RunSourceImportCommand(sourceCommand, prompt, token);
            _messages.Add(new AssistantMessage { Role = "assistant", Content = message, CreatedAt = DateTimeOffset.Now });
            RenderMessages();
            RenderAttachments();
            PostStatus(message);
            return true;
        }

        if (_services.Session["source_import_preview"] is JsonObject activePreview && SourceClarificationId(activePreview) is not null && !LooksLikeCompetingAppControl(normalized))
        {
            var message = await RunSourceImportCommand("photo-refine", prompt, token);
            _messages.Add(new AssistantMessage { Role = "assistant", Content = message, CreatedAt = DateTimeOffset.Now });
            RenderMessages();
            RenderAttachments();
            PostStatus(message);
            return true;
        }

        var hasImages = _attachments.Any(a => IsAssistantImagePath(a.Path));
        var hasUrl = Regex.IsMatch(prompt, @"https?://\S+");
        if ((hasImages && _photoImport.IsChecked == true) || (!hasImages && hasUrl && _websiteImport.IsChecked == true))
        {
            PrepareSourceImportSession(prompt);
            var message = await RunSourceImportCommand(hasImages ? "photo-preview" : "website-preview", prompt, token);
            _messages.Add(new AssistantMessage { Role = "assistant", Content = message, CreatedAt = DateTimeOffset.Now });
            _attachments.Clear(); RenderMessages(); RenderAttachments(); PostStatus(message); return true;
        }

        var result = await _appControl.TryHandleAsync(prompt, _attachments.ToList(), token);
        if (result is null)
            return false;

        _messages.Add(new AssistantMessage { Role = "assistant", Content = result, CreatedAt = DateTimeOffset.Now });
        _attachments.Clear();
        RenderMessages();
        RenderAttachments();
        PostStatus("Η ενέργεια ολοκληρώθηκε.");
        return true;
    }

    private static string? SourceImportCommand(string prompt)
    {
        var value = AssistantAppControlRouter.Normalize(prompt).Trim();
        value = new string(value.Trim().Trim('.', ',', ';', ':', '!', '?', '…', '·', '«', '»', '\'', '"').ToCharArray());
        return value switch
        {
            "καταχωρισε τα ετοιμα" or "αποθηκευσε τα ετοιμα" or "καταχωρηση ετοιμων" or "save ready" => "photo-apply",
            "ακυρωση εισαγωγης" or "ακυρωσε την εισαγωγη" or "cancel import" => "photo-cancel",
            "αργοτερα" or "παραλειψε αυτο" or "skip this" => "photo-defer",
            "επανελεγχος" or "επανελεγξε" or "recheck" => "photo-recheck",
            _ => null,
        };
    }

    private static bool LooksLikeCompetingAppControl(string normalized) => ContainsAny(normalized,
        "προγραμμα", "schedule", "timetable", "εφημερ", "duties", "duty", "εκτακ", "emergency", "codex", "openai",
        "εξαγωγ", "export", "εισαγωγ excel", "import excel", "fet", "pdf", "html", "ics", "ημερολογ", "ρυθμ", "settings",
        "σελιδα", "καρτελα", "ανοιξ", "πηγαιν", "open", "go to", "theme", "θεμα", "πλοηγ", "sidebar");

    private async Task<string> RunSourceImportCommand(string command, string prompt, CancellationToken token)
    {
        var preview = _services.Session["source_import_preview"] as JsonObject;
        if (command is not ("photo-preview" or "website-preview" or "photo-resume") && preview is null)
            return "Δεν υπάρχει ενεργή προεπισκόπηση εισαγωγής. Άνοιξε πρώτα την Εισαγωγή ή στείλε φωτογραφίες/URL.";

        var payload = new JsonObject
        {
            ["origin"] = "app",
            ["prompt"] = string.IsNullOrWhiteSpace(prompt) ? _services.Session["source_import_prompt"]?.ToString() ?? "" : prompt,
            ["images"] = SourceImportImages(),
            ["urls"] = SourceImportUrls(prompt),
            ["model"] = CurrentModel(),
            ["reasoning_effort"] = CurrentEffort(),
            ["service_tier"] = CurrentServiceTier(),
        };
        if (preview is not null)
            payload["token"] = preview["token"]?.DeepClone();
        if (command is "photo-refine" or "photo-defer")
            payload["clarification_id"] = SourceClarificationId(preview);

        var result = await _services.Engine.CodexAsync(command, payload, token);
        var success = string.Equals(result["status"]?.ToString(), "ok", StringComparison.OrdinalIgnoreCase);
        if (result["preview"] is JsonObject resultPreview)
        {
            _services.Session["source_import_preview"] = resultPreview.DeepClone();
            _services.Session["source_import_stale"] = bool.TryParse(result["stale"]?.ToString(), out var stale) && stale;
        }
        else if (success && command is ("photo-apply" or "photo-cancel"))
        {
            _services.Session.Remove("source_import_preview");
            _services.Session["source_import_stale"] = false;
        }
        _services.Session["source_import_prompt"] = payload["prompt"]?.ToString() ?? "";
        _services.SaveSession();
        if (string.Equals(result["saved"]?.ToString(), "true", StringComparison.OrdinalIgnoreCase))
            _services.Refresh();
        return MessageFromResult(result);
    }

    private JsonArray SourceImportImages()
    {
        var values = (_services.Session["source_import_images"] as JsonArray ?? [])
            .Select(x => x?.ToString())
            .Concat(_attachments.Where(x => IsAssistantImagePath(x.Path)).Select(x => x.Path))
            .Where(x => !string.IsNullOrWhiteSpace(x))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .Select(x => (JsonNode?)JsonValue.Create(x))
            .ToArray();
        return new JsonArray(values);
    }

    private JsonArray SourceImportUrls(string prompt)
    {
        var text = _services.Session["source_import_urls"]?.ToString() ?? "";
        IEnumerable<string> sessionUrls;
        if (text.StartsWith("[", StringComparison.Ordinal))
        {
            try { sessionUrls = (JsonNode.Parse(text) as JsonArray ?? []).Select(x => x?.ToString() ?? ""); }
            catch { sessionUrls = []; }
        }
        else
        {
            sessionUrls = text.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        }
        var promptUrls = Regex.Matches(prompt, @"https?://[^\s\]\)\}""']+").Select(match => match.Value.TrimEnd('.', ',', ';', ':'));
        return new JsonArray(sessionUrls.Concat(promptUrls).Where(x => !string.IsNullOrWhiteSpace(x)).Distinct(StringComparer.OrdinalIgnoreCase).Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
    }

    private static string? SourceClarificationId(JsonObject? preview)
    {
        if (preview is null)
            return null;
        var deferred = (preview["deferred_ids"] as JsonArray ?? []).Select(x => x?.ToString()).ToHashSet();
        return (preview["clarifications"] as JsonArray ?? [])
            .OfType<JsonObject>()
            .Select(x => x["id"]?.ToString() ?? "")
            .FirstOrDefault(x => !string.IsNullOrWhiteSpace(x) && !deferred.Contains(x));
    }

    private static bool IsAssistantImagePath(string path) =>
        Path.GetExtension(path).ToLowerInvariant() is ".png" or ".jpg" or ".jpeg" or ".webp" or ".gif" or ".heic" or ".heif" or ".tif" or ".tiff";

    private static bool ContainsAny(string text, params string[] needles) => needles.Any(text.Contains);

    private async Task<bool> TryHandleAssistantPanelPromptBeforeSend(string prompt)
    {
        if (_attachments.Count > 0)
            return false;

        var normalized = AssistantAppControlRouter.Normalize(prompt);
        if (!AssistantAppControlRouter.LooksLikeAppControl(normalized))
            return false;
        if (!ContainsAny(normalized, "assistant", "ai", "chat", "codex", "ιστορ", "συνομιλ"))
            return false;
        if (ContainsAny(normalized, "μοντελ", "models", "status", "refresh", "login", "logout", "συνδεσ", "αποσυνδεσ", "ελεγχ"))
            return false;

        if (ContainsAny(normalized, "νεο chat", "νεα συνομιλ", "new chat", "καινουργια συνομιλ"))
        {
            if (AssistantBusy())
                return true;
            _composer.Text = "";
            Open();
            await NewChat();
            return true;
        }

        if (ContainsAny(normalized, "ιστορ", "history"))
            return await SwitchAssistantPanelMode("history", "Άνοιξα το ιστορικό του assistant.");
        if (ContainsAny(normalized, "codex", "openai"))
            return await SwitchAssistantPanelMode("codex", "Άνοιξα την καρτέλα Codex του assistant.");
        if (ContainsAny(normalized, "live", "ζωνταν"))
            return await SwitchAssistantPanelMode("live", "Άνοιξα το live chat του assistant.");
        if (ContainsAny(normalized, "κλεισ", "κρυψ", "close", "hide"))
        {
            _composer.Text = "";
            await SaveCurrentStateAsync();
            IsVisible = false;
            PostStatus("Έκλεισα το assistant panel.");
            return true;
        }
        if (ContainsAny(normalized, "ανοιξ", "εμφαν", "δειξ", "open", "show"))
        {
            _composer.Text = "";
            Open();
            PostStatus("Άνοιξα το assistant panel.");
            await SaveCurrentStateAsync();
            return true;
        }

        return false;
    }

    private async Task<bool> SwitchAssistantPanelMode(string mode, string status)
    {
        if (AssistantBusy())
            return true;
        _composer.Text = "";
        await SaveCurrentStateAsync();
        Open();
        SetAssistantMode(mode);
        PostStatus(status);
        await SaveCurrentStateAsync();
        return true;
    }

    private void PrepareSourceImportSession(string prompt)
    {
        var imagePaths = _attachments
            .Where(x => IsAssistantImagePath(x.Path))
            .Select(x => (JsonNode?)JsonValue.Create(x.Path))
            .ToArray();
        var urls = Regex.Matches(prompt, @"https?://[^\s\]\)\}""']+")
            .Select(match => match.Value.TrimEnd('.', ',', ';', ':'))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .Select(x => (JsonNode?)JsonValue.Create(x))
            .ToArray();

        _services.Session["source_import_images"] = new JsonArray(imagePaths);
        _services.Session["source_import_urls"] = string.Join("\n", urls.Select(x => x?.ToString()).Where(x => !string.IsNullOrWhiteSpace(x)));
        _services.Session["source_import_prompt"] = prompt;
        _services.Session["source_import_stale"] = true;
        _services.SaveSession();
    }

    private async Task HandleExternalAssistantActionAsync(string action)
    {
        if (Dispatcher.UIThread.CheckAccess())
        {
            await HandleExternalAssistantActionOnUiAsync(action);
            return;
        }

        var completion = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        Dispatcher.UIThread.Post(async () =>
        {
            try
            {
                await HandleExternalAssistantActionOnUiAsync(action);
                completion.SetResult();
            }
            catch (Exception ex)
            {
                completion.SetException(ex);
            }
        });
        await completion.Task;
    }

    private async Task HandleExternalAssistantActionOnUiAsync(string action)
    {
        switch (action.Trim().ToLowerInvariant())
        {
            case "open":
                Open();
                break;
            case "toggle":
                Toggle();
                break;
            case "close":
                SaveDraftSoon();
                IsVisible = false;
                break;
            case "models":
                Open();
                await LoadModels();
                break;
            case "status":
                Open();
                await CodexStatus();
                break;
            case "login":
                Open();
                await CodexCommand("login");
                break;
            case "logout":
                Open();
                await CodexCommand("logout");
                break;
            case "new-chat":
                Open();
                await NewChat();
                break;
            case "live":
                Open();
                SetAssistantMode("live");
                break;
            case "history":
                Open();
                SetAssistantMode("history");
                break;
            case "codex":
                Open();
                SetAssistantMode("codex");
                break;
            case "telegram":
                Open();
                SetAssistantMode("telegram");
                break;
            case "telegram-test":
                Open();
                await TestTelegramConnection();
                break;
            case "telegram-restart":
                Open();
                _telegram.Stop();
                await StartTelegramIfEnabled();
                break;
            case "telegram-reset":
                Open();
                _telegram.ResetOffset();
                break;
            default:
                throw new InvalidOperationException("Άγνωστη assistant ενέργεια: " + action);
        }
    }

    private async Task TestTelegramConnection()
    {
        var token = _services.SecureStorage.Get(TelegramTokenKey) ?? "";
        var chatId = _services.Preferences.Get("assistant.telegram_chat_id", "");
        if (string.IsNullOrWhiteSpace(token) || string.IsNullOrWhiteSpace(chatId))
        {
            PostStatus("Λείπει Telegram token ή chat id.");
            return;
        }
        var message = await _telegram.TestConnectionAsync(token, chatId);
        PostStatus(message);
    }

    private string UserVisiblePrompt(string prompt)
    {
        if (_attachments.Count == 0)
            return prompt;
        var names = string.Join(", ", _attachments.Select(x => x.Name));
        return string.IsNullOrWhiteSpace(prompt) || prompt == "Ανάλυσε τα συνημμένα αρχεία."
            ? "Συνημμένα: " + names
            : prompt + "\n\nΣυνημμένα: " + names;
    }

    private void PanelDragOver(object? sender, DragEventArgs e)
    {
        e.DragEffects = e.DataTransfer.Contains(DataFormat.File) ? DragDropEffects.Copy : DragDropEffects.None;
        e.Handled = true;
    }

    private void PanelDrop(object? sender, DragEventArgs e)
    {
        var files = e.DataTransfer.TryGetFiles()?.Select(x => x.TryGetLocalPath()).Where(x => !string.IsNullOrWhiteSpace(x)).Cast<string>().ToArray() ?? [];
        foreach (var file in files)
            if (_attachments.All(x => !string.Equals(x.Path, file, StringComparison.OrdinalIgnoreCase)))
                _attachments.Add(new AssistantAttachment { Path = file });
        RenderAttachments();
        SaveDraftSoon();
        e.Handled = true;
    }
}
