using System.Text.Json.Nodes;
using SchoolScheduleAI.Services.Assistant;

var input = args[0];
var original = JsonNode.Parse(await File.ReadAllTextAsync(input))!;
var conversations = (original as JsonArray ?? original["conversations"]!.AsArray()).OfType<JsonObject>().ToArray();
var state = await new AssistantHistoryStore(input).LoadStateAsync();
if (state.Conversations.Count != conversations.Length) throw new Exception("Conversation loss on load");
foreach (var source in conversations)
{
    var loaded = state.Conversations.Single(c => c.Id == source["id"]!.ToString());
    var messages = source["messages"]!.AsArray().OfType<JsonObject>().ToArray();
    if (messages.Length != loaded.Messages.Count) throw new Exception("Message loss on load");
    foreach (var message in messages)
    {
        var actual = loaded.Messages.Single(m => m.Id == message["id"]!.ToString());
        if (actual.Content != (message["text"] ?? message["content"])?.ToString()) throw new Exception("Message text changed");
        if (actual.Attachments.Count != ((message["attachments"] as JsonArray)?.Count ?? 0)) throw new Exception("Attachment loss");
    }
}
var before = state.Conversations.ToDictionary(c => c.Id, c => (c.Title, c.UpdatedAt, Text: string.Join("|", c.Messages.Select(m => m.Content)), Count: c.Messages.Count));
var temporary = Path.Combine(Path.GetTempPath(), "school-history-regression-" + Guid.NewGuid().ToString("N") + ".json");
try
{
    // Matches the actual UI save route, including FromMessages before SaveStateAsync.
    state = AssistantHistoryState.FromMessages(state.ActiveMessages.ToArray(), state);
    var store = new AssistantHistoryStore(temporary);
    await store.SaveStateAsync(state);
    var reloaded = await store.LoadStateAsync();
    foreach (var chat in reloaded.Conversations)
    {
        var expected = before[chat.Id];
        if (chat.Title != expected.Title || chat.UpdatedAt != expected.UpdatedAt || chat.Messages.Count != expected.Count || string.Join("|", chat.Messages.Select(m => m.Content)) != expected.Text)
            throw new Exception("Round-trip changed an unedited conversation");
    }
    Console.WriteLine($"PASS: {reloaded.Conversations.Count} conversations, {reloaded.Conversations.Sum(c => c.Messages.Count)} messages, {reloaded.Conversations.Sum(c => c.Messages.Sum(m => m.Attachments.Count))} attachment references; text, titles and dates preserved");
}
finally { File.Delete(temporary); }
