using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Models;
using SchoolScheduleAI.Services;

namespace SchoolScheduleAI.Services.Assistant;

public sealed class TelegramBridge : IDisposable
{
    private const int TelegramChunkLimit = 3800;
    private readonly AppServices _services;
    private readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(90) };
    private readonly string _conversationPath;
    private CancellationTokenSource? _cts;
    private Task? _loop;
    private long _offset;
    private string _preparedWebhookToken = "";

    public TelegramBridge(AppServices services)
    {
        _services = services;
        _conversationPath = Path.Combine(services.RuntimeDirectory, "telegram_conversations.json");
    }

    public bool IsRunning => _cts is { IsCancellationRequested: false };
    public event EventHandler<string>? StatusChanged;

    public Task StartAsync(Func<TelegramInboundMessage, CancellationToken, Task<TelegramAssistantResult>> assistant, string token, string allowedChatId)
    {
        if (IsRunning)
            return Task.CompletedTask;
        if (string.IsNullOrWhiteSpace(token))
            throw new InvalidOperationException("Λείπει Telegram bot token.");
        if (string.IsNullOrWhiteSpace(allowedChatId))
            throw new InvalidOperationException("Το Telegram relay χρειάζεται συγκεκριμένο chat id. Δεν δέχεται μηνύματα από άγνωστους αποστολείς.");

        var normalizedToken = token.Trim();
        var normalizedChatId = allowedChatId.Trim();
        _offset = _services.Preferences.Get("assistant.telegram_offset", 0L);
        _preparedWebhookToken = "";
        var cts = new CancellationTokenSource();
        _cts = cts;
        _loop = Task.Run(() => PollAsync(assistant, normalizedToken, normalizedChatId, cts));
        StatusChanged?.Invoke(this, "Το Telegram relay ξεκίνησε για το επιτρεπόμενο chat.");
        return Task.CompletedTask;
    }

    public void Stop()
    {
        var cts = _cts;
        if (cts is null)
            return;
        cts.Cancel();
        StatusChanged?.Invoke(this, "Το Telegram relay σταμάτησε.");
    }

    public void ResetOffset()
    {
        _offset = 0;
        _services.Preferences.Set("assistant.telegram_offset", 0L);
        StatusChanged?.Invoke(this, "Το Telegram offset μηδενίστηκε.");
    }

    private async Task PollAsync(Func<TelegramInboundMessage, CancellationToken, Task<TelegramAssistantResult>> assistant, string token, string allowedChatId, CancellationTokenSource ownerCts)
    {
        var ct = ownerCts.Token;
        try
        {
            await PrepareInboundPolling(token, ct);
            while (!ct.IsCancellationRequested)
            {
                try
                {
                    var batch = await GetUpdates(token, _offset, ct);
                    foreach (var update in batch.Messages)
                    {
                        ct.ThrowIfCancellationRequested();
                        await ProcessUpdate(assistant, token, allowedChatId, update, ct);
                    }

                    if (batch.MaxUpdateId is { } maxUpdateId)
                    {
                        _offset = Math.Max(_offset, maxUpdateId + 1);
                        SaveOffset();
                    }
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    StatusChanged?.Invoke(this, "Telegram: " + SafeError(ex, token));
                    try { await Task.Delay(3000, ct); } catch (OperationCanceledException) { break; }
                }
            }
        }
        catch (OperationCanceledException)
        {
            StatusChanged?.Invoke(this, "Το Telegram relay σταμάτησε.");
        }
        catch (Exception ex)
        {
            StatusChanged?.Invoke(this, "Telegram: " + SafeError(ex, token));
        }
        finally
        {
            if (ReferenceEquals(_cts, ownerCts))
            {
                _cts = null;
                _loop = null;
            }
            ownerCts.Dispose();
        }
    }

    private async Task ProcessUpdate(Func<TelegramInboundMessage, CancellationToken, Task<TelegramAssistantResult>> assistant, string token, string allowedChatId, TelegramInboundMessage update, CancellationToken ct)
    {
        _offset = Math.Max(_offset, update.UpdateId + 1);
        SaveOffset();

        if (!string.Equals(update.ChatId, allowedChatId, StringComparison.Ordinal))
        {
            StatusChanged?.Invoke(this, $"Αγνοήθηκε Telegram update από μη επιτρεπόμενο chat {update.ChatId}.");
            return;
        }

        var temporary = new List<AssistantAttachment>();
        try
        {
            if (!string.IsNullOrWhiteSpace(update.CallbackQueryId))
                await AnswerCallbackQuery(update.CallbackQueryId, token, ct);

            if (!string.IsNullOrWhiteSpace(update.UnsupportedKind))
            {
                var unsupportedReply = $"Έλαβα {update.UnsupportedKind}, αλλά δεν υποστηρίζεται ακόμη από εδώ. Γράψε μου το αίτημα ως κείμενο.";
                await SendText(token, update.ChatId, unsupportedReply, ct);
                RecordConversation(update, update.PromptText, [], unsupportedReply);
                return;
            }

            var attachments = new List<AssistantAttachment>();
            foreach (var file in update.PendingFiles)
            {
                var downloaded = await DownloadPendingFile(token, file, ct);
                var attachment = new AssistantAttachment { Path = downloaded.Path };
                attachments.Add(attachment);
                temporary.Add(attachment);
            }

            var prompt = string.IsNullOrWhiteSpace(update.PromptText) && attachments.Count > 0
                ? "Ανάλυσε το συνημμένο αρχείο από το Telegram."
                : update.PromptText;
            var inbound = update with { PromptText = prompt, Attachments = attachments, TemporaryAttachments = temporary };

            StatusChanged?.Invoke(this, $"Telegram μήνυμα από {inbound.SenderName}.");
            var result = await assistant(inbound, ct);
            foreach (var document in result.Documents)
            {
                await SendDocument(token, inbound.ChatId, document.Path, document.Caption, ct);
                CleanupTemporaryDocument(document.Path);
            }
            await SendText(token, inbound.ChatId, result.Text, ct);
            RecordConversation(inbound, inbound.PromptText, inbound.Attachments, result.Text);
        }
        catch (OperationCanceledException)
        {
            throw;
        }
        catch (Exception ex)
        {
            var safe = "Δεν μπόρεσα να επεξεργαστώ αυτό το Telegram μήνυμα: " + SafeError(ex, token);
            try { await SendText(token, update.ChatId, safe, ct); } catch { }
            RecordConversation(update, update.PromptText, temporary, safe);
            StatusChanged?.Invoke(this, "Telegram: " + SafeError(ex, token));
        }
        finally
        {
            CleanupTemporary(temporary);
        }
    }


    public async Task<string> TestConnectionAsync(string token, string allowedChatId, CancellationToken ct = default)
    {
        if (string.IsNullOrWhiteSpace(token))
            throw new InvalidOperationException("Λείπει Telegram bot token.");
        if (string.IsNullOrWhiteSpace(allowedChatId))
            throw new InvalidOperationException("Λείπει Telegram chat id.");

        var normalizedToken = token.Trim();
        var normalizedChatId = allowedChatId.Trim();
        try
        {
            var meResponse = await _http.PostAsJsonAsync(Endpoint(normalizedToken, "getMe"), new { }, ct);
            var me = await ReadTelegramJson(meResponse, normalizedToken, ct);
            var bot = me["result"] as JsonObject;
            var username = bot?["username"]?.ToString();

            var chatResponse = await _http.PostAsJsonAsync(Endpoint(normalizedToken, "getChat"), new { chat_id = normalizedChatId }, ct);
            var chatRoot = await ReadTelegramJson(chatResponse, normalizedToken, ct);
            var chat = chatRoot["result"] as JsonObject;
            var chatName = DisplayName(null, chat);
            return $"Telegram OK · bot {(string.IsNullOrWhiteSpace(username) ? "χωρίς username" : "@" + username)} · chat {chatName} ({normalizedChatId}).";
        }
        catch (Exception ex)
        {
            throw new InvalidOperationException("Αποτυχία ελέγχου Telegram: " + SafeError(ex, normalizedToken), ex);
        }
    }

    private async Task PrepareInboundPolling(string token, CancellationToken ct)
    {
        if (string.Equals(_preparedWebhookToken, token, StringComparison.Ordinal))
            return;
        var response = await _http.PostAsJsonAsync(Endpoint(token, "deleteWebhook"), new { drop_pending_updates = false }, ct);
        await ValidateTelegramResponse(response, token, ct);
        _preparedWebhookToken = token;
    }

    private async Task<TelegramBatch> GetUpdates(string token, long offset, CancellationToken ct)
    {
        var response = await _http.PostAsJsonAsync(Endpoint(token, "getUpdates"), new
        {
            offset,
            timeout = 20,
            allowed_updates = new[] { "message", "callback_query" }
        }, ct);
        var root = await ReadTelegramJson(response, token, ct);
        var result = root["result"] as JsonArray ?? [];
        var messages = new List<TelegramInboundMessage>();
        long? maxUpdateId = null;

        foreach (var node in result.OfType<JsonObject>())
        {
            var updateId = node["update_id"]?.GetValue<long>() ?? 0;
            if (updateId > 0)
                maxUpdateId = Math.Max(maxUpdateId ?? updateId, updateId);

            if (node["callback_query"] is JsonObject callback)
            {
                var callbackMessage = callback["message"] as JsonObject;
                var callbackChat = callbackMessage?["chat"] as JsonObject;
                var callbackChatId = callbackChat?["id"]?.ToString() ?? "";
                var sender = DisplayName(callback["from"] as JsonObject, callbackChat);
                messages.Add(new TelegramInboundMessage(updateId, callbackChatId, sender, callback["data"]?.ToString() ?? "", [], [], [], null, callback["id"]?.ToString(), DateTimeOffset.Now));
                continue;
            }

            if (node["message"] is not JsonObject message)
                continue;

            var chat = message["chat"] as JsonObject;
            var chatId = chat?["id"]?.ToString() ?? "";
            var senderName = DisplayName(message["from"] as JsonObject, chat);
            var text = (message["text"]?.ToString() ?? message["caption"]?.ToString() ?? "").Trim();
            var pending = new List<TelegramPendingFile>();
            string? unsupported = null;

            if (message["document"] is JsonObject document)
                pending.Add(TelegramPendingFile.Document(document["file_id"]?.ToString() ?? "", document["file_name"]?.ToString() ?? "telegram-file"));
            else if (message["photo"] is JsonArray photos && photos.Count > 0)
                pending.Add(TelegramPendingFile.Photo(BestPhotoFileId(photos), BestPhotoExtension(photos)));
            else
                unsupported = UnsupportedKind(message);

            messages.Add(new TelegramInboundMessage(updateId, chatId, senderName, text, pending, [], [], unsupported, null, DateTimeOffset.FromUnixTimeSeconds(message["date"]?.GetValue<long>() ?? DateTimeOffset.Now.ToUnixTimeSeconds())));
        }

        return new TelegramBatch(messages, maxUpdateId);
    }

    private async Task<TelegramDownloadedFile> DownloadPendingFile(string token, TelegramPendingFile pending, CancellationToken ct)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(120));
        var filePath = await ResolveTelegramFilePath(token, pending.FileId, timeout.Token);
        var fileName = pending.Kind == "photo"
            ? "telegram-photo" + (Path.GetExtension(filePath) is { Length: > 0 } ext ? ext : pending.Extension)
            : pending.FileName;
        return await DownloadTelegramFile(token, filePath, fileName, timeout.Token);
    }

    private static string BestPhotoFileId(JsonArray photos) => photos.OfType<JsonObject>()
        .OrderByDescending(x => x["file_size"]?.GetValue<long>() ?? 0)
        .ThenByDescending(x => x["width"]?.GetValue<int>() ?? 0)
        .Select(x => x["file_id"]?.ToString() ?? "")
        .FirstOrDefault(x => !string.IsNullOrWhiteSpace(x))
        ?? throw new InvalidOperationException("Η φωτογραφία Telegram δεν έχει file_id.");

    private static string BestPhotoExtension(JsonArray photos) => ".jpg";

    private async Task<string> ResolveTelegramFilePath(string token, string fileId, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(fileId))
            throw new InvalidOperationException("Το Telegram αρχείο δεν έχει file_id.");
        var response = await _http.PostAsJsonAsync(Endpoint(token, "getFile"), new { file_id = fileId }, ct);
        var root = await ReadTelegramJson(response, token, ct);
        var filePath = root["result"]?["file_path"]?.ToString();
        if (string.IsNullOrWhiteSpace(filePath))
            throw new InvalidOperationException("Το Telegram file metadata δεν είναι διαθέσιμο.");
        return filePath;
    }

    private async Task<TelegramDownloadedFile> DownloadTelegramFile(string token, string filePath, string preferredFileName, CancellationToken ct)
    {
        var url = $"https://api.telegram.org/file/bot{Uri.EscapeDataString(token)}/{filePath}";
        await using var stream = await _http.GetStreamAsync(url, ct);
        var directory = Path.Combine(Path.GetTempPath(), "SchoolScheduleAITelegram-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(directory);
        var destination = UniquePath(directory, preferredFileName);
        await using var output = File.Create(destination);
        await stream.CopyToAsync(output, ct);
        return new TelegramDownloadedFile(destination);
    }

    private async Task SendText(string token, string chatId, string text, CancellationToken ct)
    {
        foreach (var chunk in TextChunks(string.IsNullOrWhiteSpace(text) ? "Δεν έχω απάντηση για αυτό." : text.Trim()))
        {
            var response = await _http.PostAsJsonAsync(Endpoint(token, "sendMessage"), new { chat_id = chatId, text = chunk }, ct);
            await ValidateTelegramResponse(response, token, ct);
        }
    }

    private async Task SendDocument(string token, string chatId, string path, string? caption, CancellationToken ct)
    {
        if (!File.Exists(path))
            return;
        using var form = new MultipartFormDataContent();
        form.Add(new StringContent(chatId), "chat_id");
        if (!string.IsNullOrWhiteSpace(caption))
            form.Add(new StringContent(caption), "caption");
        await using var file = File.OpenRead(path);
        var fileContent = new StreamContent(file);
        fileContent.Headers.ContentType = new System.Net.Http.Headers.MediaTypeHeaderValue(MimeType(path));
        form.Add(fileContent, "document", Path.GetFileName(path));
        var response = await _http.PostAsync(Endpoint(token, "sendDocument"), form, ct);
        await ValidateTelegramResponse(response, token, ct);
    }

    private async Task AnswerCallbackQuery(string callbackQueryId, string token, CancellationToken ct)
    {
        var response = await _http.PostAsJsonAsync(Endpoint(token, "answerCallbackQuery"), new { callback_query_id = callbackQueryId }, ct);
        await ValidateTelegramResponse(response, token, ct);
    }

    private async Task<JsonObject> ReadTelegramJson(HttpResponseMessage response, string token, CancellationToken ct)
    {
        var text = await response.Content.ReadAsStringAsync(ct);
        JsonObject root;
        try { root = JsonNode.Parse(text)?.AsObject() ?? []; }
        catch { throw new InvalidOperationException("Το Telegram API επέστρεψε μη έγκυρη απάντηση."); }
        if (!response.IsSuccessStatusCode || root["ok"]?.GetValue<bool>() == false)
            throw new InvalidOperationException(SafeError(root["description"]?.ToString() ?? "Το Telegram API επέστρεψε σφάλμα.", token));
        return root;
    }

    private async Task ValidateTelegramResponse(HttpResponseMessage response, string token, CancellationToken ct)
    {
        _ = await ReadTelegramJson(response, token, ct);
    }

    private void RecordConversation(TelegramInboundMessage inbound, string prompt, IReadOnlyList<AssistantAttachment> attachments, string reply)
    {
        var state = TelegramConversationState.Load(_conversationPath);
        var conversation = state.Conversations.FirstOrDefault(x => x.ChatId == inbound.ChatId);
        if (conversation is null)
        {
            conversation = new TelegramConversationRecord { ChatId = inbound.ChatId, CreatedAt = inbound.ReceivedAt };
            state.Conversations.Add(conversation);
        }
        conversation.Title = string.IsNullOrWhiteSpace(inbound.SenderName) ? "Telegram " + inbound.ChatId : "Telegram: " + inbound.SenderName;
        conversation.SenderName = inbound.SenderName;
        conversation.LastUpdateId = Math.Max(conversation.LastUpdateId, inbound.UpdateId);
        conversation.UpdatedAt = DateTimeOffset.Now;
        conversation.Messages.Add(new TelegramConversationMessage { Role = "user", Text = prompt, CreatedAt = inbound.ReceivedAt, Attachments = attachments.Select(x => x.Path).ToList() });
        conversation.Messages.Add(new TelegramConversationMessage { Role = "assistant", Text = reply, CreatedAt = DateTimeOffset.Now });
        state.Conversations.Sort((a, b) => b.UpdatedAt.CompareTo(a.UpdatedAt));
        state.Save(_conversationPath);
    }


    internal IReadOnlyList<TelegramConversationRecord> Conversations() =>
        TelegramConversationState.Load(_conversationPath).Conversations.ToArray();

    internal TelegramConversationRecord? Conversation(string id) =>
        TelegramConversationState.Load(_conversationPath).Conversations.FirstOrDefault(x => x.Id == id);

    internal void DeleteConversation(string id)
    {
        var state = TelegramConversationState.Load(_conversationPath);
        state.Conversations.RemoveAll(x => x.Id == id);
        state.Save(_conversationPath);
    }

    internal void ClearConversations()
    {
        var state = TelegramConversationState.Load(_conversationPath);
        state.Conversations.Clear();
        state.Save(_conversationPath);
    }

    public IReadOnlyList<JsonObject> ConversationFor(string chatId, int maxTurns = 14)
    {
        var conversation = TelegramConversationState.Load(_conversationPath).Conversations.FirstOrDefault(x => x.ChatId == chatId);
        if (conversation is null)
            return [];
        return conversation.Messages
            .Where(x => (x.Role == "user" || x.Role == "assistant") && !string.IsNullOrWhiteSpace(x.Text))
            .TakeLast(maxTurns)
            .Select(x => new JsonObject { ["role"] = x.Role, ["content"] = x.Text })
            .ToArray();
    }

    private void SaveOffset() => _services.Preferences.Set("assistant.telegram_offset", _offset);

    private static string Endpoint(string token, string method) => $"https://api.telegram.org/bot{Uri.EscapeDataString(token)}/{method}";

    private static string UnsupportedKind(JsonObject message)
    {
        if (message["voice"] is not null) return "φωνητικό μήνυμα";
        if (message["audio"] is not null) return "αρχείο ήχου";
        if (message["video"] is not null || message["video_note"] is not null) return "βίντεο";
        if (message["sticker"] is not null) return "sticker";
        return "";
    }

    private static string DisplayName(JsonObject? from, JsonObject? chat)
    {
        var person = string.Join(" ", new[] { from?["first_name"]?.ToString(), from?["last_name"]?.ToString() }.Where(x => !string.IsNullOrWhiteSpace(x))).Trim();
        if (!string.IsNullOrWhiteSpace(person)) return person;
        foreach (var value in new[] { chat?["title"]?.ToString(), chat?["username"]?.ToString(), from?["username"]?.ToString() })
            if (!string.IsNullOrWhiteSpace(value)) return value!;
        return "Telegram";
    }

    private static IEnumerable<string> TextChunks(string text)
    {
        if (text.Length <= TelegramChunkLimit)
        {
            yield return text;
            yield break;
        }

        var index = 0;
        while (index < text.Length)
        {
            var take = Math.Min(TelegramChunkLimit, text.Length - index);
            var end = index + take;
            if (end < text.Length)
            {
                var newline = text.LastIndexOf('\n', end - 1, take);
                if (newline > index)
                    end = newline;
            }

            var chunk = text[index..end].Trim();
            if (chunk.Length > 0)
                yield return chunk;

            index = end;
            while (index < text.Length && char.IsWhiteSpace(text[index]))
                index++;
        }
    }

    private static string SanitizedFileName(string name)
    {
        var invalid = Path.GetInvalidFileNameChars();
        var safe = new string((name ?? "telegram-file").Select(ch => invalid.Contains(ch) || ch is '\r' or '\n' or '"' ? ' ' : ch).ToArray()).Trim();
        while (safe.Contains(" .", StringComparison.Ordinal))
            safe = safe.Replace(" .", ".", StringComparison.Ordinal);
        return string.IsNullOrWhiteSpace(safe) ? "telegram-file" : safe;
    }

    private static string UniquePath(string directory, string fileName)
    {
        var safe = SanitizedFileName(fileName);
        var path = Path.Combine(directory, safe);
        if (!File.Exists(path))
            return path;
        var stem = Path.GetFileNameWithoutExtension(safe);
        var ext = Path.GetExtension(safe);
        for (var i = 2; ; i++)
        {
            path = Path.Combine(directory, $"{stem}-{i}{ext}");
            if (!File.Exists(path))
                return path;
        }
    }

    private static string MimeType(string path) => Path.GetExtension(path).ToLowerInvariant() switch
    {
        ".pdf" => "application/pdf",
        ".docx" => "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".doc" => "application/msword",
        ".rtf" => "application/rtf",
        ".odt" => "application/vnd.oasis.opendocument.text",
        ".pptx" => "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".ppt" => "application/vnd.ms-powerpoint",
        ".xlsx" => "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xls" => "application/vnd.ms-excel",
        ".csv" => "text/csv",
        ".tsv" => "text/tab-separated-values",
        ".txt" or ".text" => "text/plain",
        ".md" => "text/markdown",
        ".htm" or ".html" => "text/html",
        ".json" => "application/json",
        ".xml" => "application/xml",
        ".png" => "image/png",
        ".jpg" or ".jpeg" => "image/jpeg",
        ".webp" => "image/webp",
        ".gif" => "image/gif",
        ".heic" => "image/heic",
        ".heif" => "image/heif",
        ".tif" or ".tiff" => "image/tiff",
        ".ics" => "text/calendar",
        ".fet" => "application/xml",
        _ => "application/octet-stream"
    };

    private static string SafeError(Exception ex, string token) => SafeError(ex.Message, token);

    private static string SafeError(string message, string token) => string.IsNullOrWhiteSpace(token)
        ? message
        : message.Replace(token, "[bot-token]", StringComparison.Ordinal);

    private static void CleanupTemporary(IReadOnlyList<AssistantAttachment> attachments)
    {
        foreach (var attachment in attachments)
            CleanupTemporaryDocument(attachment.Path);
    }

    private static void CleanupTemporaryDocument(string path)
    {
        try
        {
            var directory = Path.GetDirectoryName(path);
            var name = string.IsNullOrWhiteSpace(directory) ? "" : Path.GetFileName(directory);
            var parentName = string.IsNullOrWhiteSpace(directory) ? "" : Path.GetFileName(Path.GetDirectoryName(directory) ?? "");
            if (!string.IsNullOrWhiteSpace(directory) && (name.StartsWith("SchoolScheduleAITelegram-", StringComparison.Ordinal) || parentName == "SchoolScheduleAITelegramExports"))
                Directory.Delete(directory, true);
        }
        catch { }
    }

    public void Dispose()
    {
        Stop();
        try { _loop?.Wait(TimeSpan.FromMilliseconds(500)); } catch { }
        _http.Dispose();
    }

    private sealed record TelegramBatch(IReadOnlyList<TelegramInboundMessage> Messages, long? MaxUpdateId);
    private sealed record TelegramDownloadedFile(string Path);
}

public sealed record TelegramInboundMessage(
    long UpdateId,
    string ChatId,
    string SenderName,
    string PromptText,
    IReadOnlyList<TelegramPendingFile> PendingFiles,
    IReadOnlyList<AssistantAttachment> Attachments,
    IReadOnlyList<AssistantAttachment> TemporaryAttachments,
    string? UnsupportedKind,
    string? CallbackQueryId,
    DateTimeOffset ReceivedAt);

public sealed record TelegramPendingFile(string Kind, string FileId, string FileName, string Extension)
{
    public static TelegramPendingFile Document(string fileId, string fileName) => new("document", fileId, fileName, Path.GetExtension(fileName));
    public static TelegramPendingFile Photo(string fileId, string extension) => new("photo", fileId, "telegram-photo" + extension, extension);
}

public sealed record TelegramOutboundDocument(string Path, string? Caption = null);

public sealed record TelegramAssistantResult(string Text, IReadOnlyList<TelegramOutboundDocument> Documents)
{
    public static TelegramAssistantResult TextOnly(string text) => new(text, []);
}

internal sealed class TelegramConversationState
{
    public List<TelegramConversationRecord> Conversations { get; set; } = [];

    public static TelegramConversationState Load(string path)
    {
        try
        {
            if (!File.Exists(path))
                return new TelegramConversationState();
            return JsonSerializer.Deserialize<TelegramConversationState>(File.ReadAllText(path)) ?? new TelegramConversationState();
        }
        catch
        {
            return new TelegramConversationState();
        }
    }

    public void Save(string path)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        File.WriteAllText(temp, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
        File.Move(temp, path, true);
    }
}

internal sealed class TelegramConversationRecord
{
    public string Id { get; set; } = Guid.NewGuid().ToString("N");
    public string Title { get; set; } = "Telegram";
    public string ChatId { get; set; } = "";
    public string SenderName { get; set; } = "";
    public List<TelegramConversationMessage> Messages { get; set; } = [];
    public DateTimeOffset CreatedAt { get; set; } = DateTimeOffset.Now;
    public DateTimeOffset UpdatedAt { get; set; } = DateTimeOffset.Now;
    public long LastUpdateId { get; set; }
}

internal sealed class TelegramConversationMessage
{
    public string Role { get; set; } = "assistant";
    public string Text { get; set; } = "";
    public List<string> Attachments { get; set; } = [];
    public DateTimeOffset CreatedAt { get; set; } = DateTimeOffset.Now;
}
