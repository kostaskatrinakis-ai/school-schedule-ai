using System.Collections.ObjectModel;
using System.Text.Json;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Models;

namespace SchoolScheduleAI.Services.Assistant;

public sealed class AssistantHistoryStore
{
    private readonly string _path;
    private static readonly JsonSerializerOptions JsonOptions = new() { WriteIndented = true };

    public AssistantHistoryStore(string path) => _path = path;

    public async Task<AssistantHistoryState> LoadStateAsync(CancellationToken token = default)
    {
        if (!File.Exists(_path))
            return AssistantHistoryState.Empty();

        try
        {
            var node = JsonNode.Parse(await File.ReadAllTextAsync(_path, token));
            if (node is JsonArray array)
            {
                // Native macOS exports conversation records; older Windows files
                // can instead contain a flat message list.
                if (array.OfType<JsonObject>().Any(item => item["messages"] is JsonArray))
                    node = new JsonObject { ["conversations"] = array.DeepClone() };
                else
                    return AssistantHistoryState.FromMessages(ReadMessages(array).ToList());
            }

            var root = node as JsonObject;
            if (root is null)
                return AssistantHistoryState.Empty();

            var state = new AssistantHistoryState
            {
                ActiveConversationId = root["active_conversation_id"]?.ToString() ?? root["activeConversationId"]?.ToString() ?? "",
                DraftText = root["draft"]?["text"]?.ToString() ?? root["draft_text"]?.ToString() ?? "",
                UpdatedAt = ReadDate(root["updated_at"]) ?? DateTimeOffset.Now,
                Panel = ReadPanelState(root["panel"]),
            };

            foreach (var attachment in ReadAttachmentPaths(root["draft"]?["attachments"]))
                state.DraftAttachments.Add(new AssistantAttachment { Path = attachment });

            var conversations = root["conversations"] as JsonArray;
            if (conversations is not null)
            {
                foreach (var item in conversations.OfType<JsonObject>())
                {
                    var conversation = new AssistantConversation
                    {
                        Id = ReadString(item, "id", "Id") ?? Guid.NewGuid().ToString("N"),
                        Title = ReadString(item, "title", "Title") ?? "Νέα συνομιλία",
                        CreatedAt = ReadDate(ReadNode(item, "created_at", "createdAt", "CreatedAt")) ?? DateTimeOffset.Now,
                        UpdatedAt = ReadDate(ReadNode(item, "updated_at", "updatedAt", "UpdatedAt")) ?? DateTimeOffset.Now,
                    };
                    foreach (var message in ReadMessages(item["messages"]))
                        conversation.Messages.Add(message);
                    if (conversation.Messages.Count > 0)
                        state.Conversations.Add(conversation);
                }
            }

            if (state.Conversations.Count == 0)
            {
                foreach (var message in ReadMessages(root["messages"]))
                    state.ActiveMessages.Add(message);
                if (state.ActiveMessages.Count > 0)
                    return AssistantHistoryState.FromMessages(state.ActiveMessages, state);
            }

            if (state.Conversations.Count > 0 && string.IsNullOrWhiteSpace(state.ActiveConversationId))
                state.ActiveConversationId = state.Conversations.OrderByDescending(x => x.UpdatedAt).First().Id;

            state.ActiveMessages = state.Conversations.FirstOrDefault(x => x.Id == state.ActiveConversationId)?.Messages.ToList() ?? [];
            return state;
        }
        catch
        {
            return AssistantHistoryState.Empty();
        }
    }

    public async Task<IReadOnlyList<AssistantMessage>> LoadAsync(CancellationToken token = default) =>
        (await LoadStateAsync(token)).ActiveMessages;

    public async Task SaveAsync(IEnumerable<AssistantMessage> messages, CancellationToken token = default) =>
        await SaveStateAsync(AssistantHistoryState.FromMessages(messages), token);

    public async Task SaveStateAsync(AssistantHistoryState state, CancellationToken token = default)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
        state.UpdatedAt = DateTimeOffset.Now;
        SyncActiveConversation(state);

        var conversations = new JsonArray();
        foreach (var conversation in state.Conversations.OrderByDescending(x => x.UpdatedAt))
        {
            conversations.Add(new JsonObject
            {
                ["id"] = conversation.Id,
                ["title"] = conversation.Title,
                ["messages"] = SerializeMessages(conversation.Messages),
                ["created_at"] = conversation.CreatedAt.ToString("O"),
                ["updated_at"] = conversation.UpdatedAt.ToString("O"),
            });
        }

        var payload = new JsonObject
        {
            ["active_conversation_id"] = state.ActiveConversationId,
            ["conversations"] = conversations,
            ["draft"] = new JsonObject
            {
                ["text"] = state.DraftText,
                ["attachments"] = new JsonArray(state.DraftAttachments.Select(x => (JsonNode?)JsonValue.Create(x.Path)).ToArray()),
            },
            ["panel"] = SerializePanel(state.Panel),
            ["updated_at"] = state.UpdatedAt.ToString("O"),
        };

        var temp = _path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        await File.WriteAllTextAsync(temp, payload.ToJsonString(JsonOptions), token);
        File.Move(temp, _path, true);
    }

    public static ObservableCollection<AssistantMessage> ToObservable(IEnumerable<AssistantMessage> messages) => new(messages);

    private static void SyncActiveConversation(AssistantHistoryState state)
    {
        if (!state.ActiveMessages.Any(m => string.Equals(m.Role, "user", StringComparison.OrdinalIgnoreCase)))
            return;

        if (string.IsNullOrWhiteSpace(state.ActiveConversationId))
            state.ActiveConversationId = Guid.NewGuid().ToString("N");

        var now = DateTimeOffset.Now;
        var existing = state.Conversations.FirstOrDefault(x => x.Id == state.ActiveConversationId);
        var isNew = existing is null;
        if (existing is null)
        {
            existing = new AssistantConversation { Id = state.ActiveConversationId, CreatedAt = now };
            state.Conversations.Add(existing);
        }

        var changed = !AssistantHistoryState.MessagesEqual(existing.Messages, state.ActiveMessages);
        existing.Messages.Clear();
        foreach (var message in state.ActiveMessages)
            existing.Messages.Add(message);
        if (isNew || string.IsNullOrWhiteSpace(existing.Title)) existing.Title = ConversationTitle(existing.Messages);
        if (isNew || changed) existing.UpdatedAt = now;
    }

    private static JsonArray SerializeMessages(IEnumerable<AssistantMessage> messages) => new(messages.Select(message =>
    {
        var item = new JsonObject
        {
            ["id"] = message.Id,
            ["role"] = message.Role,
            ["content"] = message.Content,
            ["created_at"] = message.CreatedAt.ToString("O"),
            ["font_scale"] = message.FontScale,
        };
        if (message.Attachments.Count > 0)
            item["attachments"] = new JsonArray(message.Attachments.Select(x => (JsonNode?)JsonValue.Create(x.Path)).ToArray());
        return (JsonNode?)item;
    }).ToArray());

    private static JsonObject SerializePanel(AssistantPanelState panel) => new()
    {
        ["left"] = panel.Left,
        ["top"] = panel.Top,
        ["width"] = panel.Width,
        ["height"] = panel.Height,
    };

    private static IEnumerable<AssistantMessage> ReadMessages(JsonNode? node)
    {
        if (node is not JsonArray messages)
            yield break;
        foreach (var item in messages.OfType<JsonObject>())
        {
            var role = ReadString(item, "role", "Role") ?? "assistant";
            var content = ReadString(item, "content", "Content", "text", "Text") ?? "";
            if (string.IsNullOrWhiteSpace(content) && role != "assistant" && !ReadAttachmentPaths(ReadNode(item, "attachments", "Attachments")).Any())
                continue;
            var message = new AssistantMessage
            {
                Id = ReadString(item, "id", "Id") ?? Guid.NewGuid().ToString("N"),
                Role = role,
                Content = content,
                CreatedAt = ReadDate(ReadNode(item, "created_at", "createdAt", "CreatedAt")) ?? DateTimeOffset.Now,
                FontScale = ReadDouble(ReadNode(item, "font_scale", "fontScale", "FontScale")) ?? 1.0,
            };
            foreach (var path in ReadAttachmentPaths(ReadNode(item, "attachments", "Attachments")))
                message.Attachments.Add(new AssistantAttachment { Path = path });
            yield return message;
        }
    }

    private static AssistantPanelState ReadPanelState(JsonNode? node)
    {
        if (node is not JsonObject panel)
            return new AssistantPanelState();
        return new AssistantPanelState
        {
            Left = ReadDouble(ReadNode(panel, "left", "Left")) ?? 620,
            Top = ReadDouble(ReadNode(panel, "top", "Top")) ?? 90,
            Width = ReadDouble(ReadNode(panel, "width", "Width")) ?? 700,
            Height = ReadDouble(ReadNode(panel, "height", "Height")) ?? 760,
        };
    }

    private static IEnumerable<string> ReadAttachmentPaths(JsonNode? node)
    {
        if (node is not JsonArray attachments)
            yield break;
        foreach (var item in attachments)
        {
            var path = item is JsonObject obj ? ReadString(obj, "path", "filePath", "file_path") : item?.ToString();
            if (!string.IsNullOrWhiteSpace(path))
                yield return path;
        }
    }

    private static string ConversationTitle(IEnumerable<AssistantMessage> messages)
    {
        var first = messages.FirstOrDefault(x => string.Equals(x.Role, "user", StringComparison.OrdinalIgnoreCase))?.Content ?? "";
        first = string.Join(" ", first.Split(default(string[]), StringSplitOptions.RemoveEmptyEntries));
        if (string.IsNullOrWhiteSpace(first))
            return "Νέα συνομιλία";
        return first.Length > 54 ? first[..54] + "..." : first;
    }

    private static JsonNode? ReadNode(JsonObject obj, params string[] names)
    {
        foreach (var name in names)
            if (obj.TryGetPropertyValue(name, out var node))
                return node;
        return null;
    }

    private static string? ReadString(JsonObject obj, params string[] names) => ReadNode(obj, names)?.ToString();

    private static DateTimeOffset? ReadDate(JsonNode? node) =>
        DateTimeOffset.TryParse(node?.ToString(), out var value) ? value : null;

    private static double? ReadDouble(JsonNode? node) =>
        double.TryParse(node?.ToString(), System.Globalization.NumberStyles.Float,
            System.Globalization.CultureInfo.InvariantCulture, out var value) ? value : null;
}

public sealed class AssistantHistoryState
{
    public string ActiveConversationId { get; set; } = "";
    public List<AssistantConversation> Conversations { get; } = [];
    public List<AssistantMessage> ActiveMessages { get; set; } = [];
    public string DraftText { get; set; } = "";
    public List<AssistantAttachment> DraftAttachments { get; } = [];
    public AssistantPanelState Panel { get; set; } = new();
    public DateTimeOffset UpdatedAt { get; set; } = DateTimeOffset.Now;

    public static AssistantHistoryState Empty() => new()
    {
        ActiveMessages = [new AssistantMessage { Role = "assistant", Content = "" }],
    };

    internal static bool MessagesEqual(IReadOnlyList<AssistantMessage> left, IReadOnlyList<AssistantMessage> right) =>
        left.Count == right.Count && left.Zip(right).All(pair => pair.First.Id == pair.Second.Id && pair.First.Role == pair.Second.Role && pair.First.Content == pair.Second.Content && pair.First.CreatedAt == pair.Second.CreatedAt && pair.First.FontScale == pair.Second.FontScale && pair.First.Attachments.Select(a => a.Path).SequenceEqual(pair.Second.Attachments.Select(a => a.Path)));

    public static AssistantHistoryState FromMessages(IEnumerable<AssistantMessage> messages, AssistantHistoryState? baseState = null)
    {
        var state = baseState ?? Empty();
        state.ActiveMessages = messages.ToList();
        if (!state.ActiveMessages.Any(m => string.Equals(m.Role, "user", StringComparison.OrdinalIgnoreCase)))
            return state;

        if (string.IsNullOrWhiteSpace(state.ActiveConversationId))
            state.ActiveConversationId = Guid.NewGuid().ToString("N");
        var now = DateTimeOffset.Now;
        var existing = state.Conversations.FirstOrDefault(x => x.Id == state.ActiveConversationId);
        var isNew = existing is null;
        if (existing is null)
        {
            existing = new AssistantConversation { Id = state.ActiveConversationId, CreatedAt = now };
            state.Conversations.Add(existing);
        }
        var changed = !MessagesEqual(existing.Messages, state.ActiveMessages);
        existing.Messages.Clear();
        existing.Messages.AddRange(state.ActiveMessages);
        var title = state.ActiveMessages.FirstOrDefault(x => string.Equals(x.Role, "user", StringComparison.OrdinalIgnoreCase))?.Content ?? "Νέα συνομιλία";
        title = string.Join(" ", title.Split(default(string[]), StringSplitOptions.RemoveEmptyEntries));
        if (isNew || string.IsNullOrWhiteSpace(existing.Title)) existing.Title = title.Length > 54 ? title[..54] + "..." : title;
        if (isNew || changed) existing.UpdatedAt = now;
        return state;
    }
}

public sealed class AssistantConversation
{
    public string Id { get; set; } = Guid.NewGuid().ToString("N");
    public string Title { get; set; } = "Νέα συνομιλία";
    public List<AssistantMessage> Messages { get; } = [];
    public DateTimeOffset CreatedAt { get; set; } = DateTimeOffset.Now;
    public DateTimeOffset UpdatedAt { get; set; } = DateTimeOffset.Now;
}

public sealed class AssistantPanelState
{
    public double Left { get; set; } = 620;
    public double Top { get; set; } = 90;
    public double Width { get; set; } = 700;
    public double Height { get; set; } = 760;
}
