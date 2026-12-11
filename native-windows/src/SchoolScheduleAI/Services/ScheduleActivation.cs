using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Services;

public static class ScheduleActivation
{
    public static JsonObject ImprovementPayload(JsonObject? pending, IEnumerable<string> lockedTeacherIds)
    {
        var payload = new JsonObject
        {
            ["auto_apply"] = true,
            ["prompt"] = "",
            ["locked_teacher_ids"] = new JsonArray(lockedTeacherIds.Select(id => (JsonNode?)JsonValue.Create(id)).ToArray())
        };
        var candidate = pending?["candidate"] as JsonObject ?? pending;
        foreach (var key in new[] { "base_schedule", "candidate_data" })
            if (candidate?[key] is { } value) payload[key] = value.DeepClone();
        return payload;
    }

    public static bool WasActivated(JsonObject result) =>
        result["saved"] is JsonValue saved && saved.TryGetValue<bool>(out var wasSaved) && wasSaved &&
        result["schedule_activated"] is JsonValue activated && activated.TryGetValue<bool>(out var wasActivated) && wasActivated;

    public static JsonObject AcceptancePayload(JsonObject result) => result["candidate"] is { } candidate
        ? new JsonObject { ["candidate"] = candidate.DeepClone() }
        : new JsonObject
        {
            ["base_schedule"] = result["base_schedule"]?.DeepClone(),
            ["candidate_data"] = result["candidate_data"]?.DeepClone()
        };
}
