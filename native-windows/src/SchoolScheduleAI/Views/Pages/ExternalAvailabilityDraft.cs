using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Views.Pages;

/// <summary>Unsaved cell overrides; source records and local teaching totals remain untouched.</summary>
public sealed class ExternalAvailabilityDraft(JsonObject school, string teacherId, IReadOnlyDictionary<string, string> ordinary)
{
    private readonly Dictionary<string, string> _changes = [];
    private readonly Dictionary<string, ExternalSchoolDisplay.Slot> _original = ExternalSchoolDisplay.Slots(school, teacherId);
    public bool HasChange(string key) => _changes.ContainsKey(key);
    public void Set(string key, string value)
    {
        var baseline = _original.TryGetValue(key, out var slot) ? slot.Kind : ordinary.GetValueOrDefault(key, "allowed");
        if (value == baseline) _changes.Remove(key); else _changes[key] = value;
    }
    public string Ordinary(string key) => _changes.TryGetValue(key, out var value) && value is not ("external" or "travel") ? value : ordinary.GetValueOrDefault(key, "allowed");
    public JsonArray Changes() => new(_changes.Select(pair => {
        var key = pair.Key.Split(':');
        return (JsonNode?)new JsonObject { ["day"] = key[0], ["period"] = int.Parse(key[1]), ["status"] = pair.Value };
    }).ToArray());
    public Dictionary<string, ExternalSchoolDisplay.Slot> Slots()
    {
        var preview = school.DeepClone().AsObject();
        var external = new JsonArray();
        foreach (var row in ScheduleData.Objects(preview["external_teaching"]))
        {
            if (ScheduleData.S(row, "teacher_id") != teacherId) { external.Add(row.DeepClone()); continue; }
            var copy = row.DeepClone().AsObject(); var day = ScheduleData.S(row, "day");
            var removed = _changes.Where(p => p.Key.StartsWith(day + ":", StringComparison.Ordinal) && p.Value != "external").Select(p => int.Parse(p.Key.Split(':')[1])).ToHashSet();
            if (ScheduleData.B(row, "all_day"))
            {
                var excluded = ExternalSchoolDisplay.Periods(row["excluded_periods"]).Concat(removed).Distinct().Order().ToArray();
                copy["excluded_periods"] = Array(excluded);
                if (excluded.Length >= ScheduleData.Periods(school)) continue;
            }
            else
            {
                var periods = ExternalSchoolDisplay.TeachingPeriods(row).Except(removed).ToArray();
                if (periods.Length == 0) continue;
                copy["periods"] = Array(periods);
            }
            external.Add(copy);
        }
        var travel = new JsonArray();
        foreach (var row in ScheduleData.Objects(preview["teacher_travel"]))
        {
            var copy = row.DeepClone().AsObject();
            if (ScheduleData.S(row, "teacher_id") == teacherId)
            {
                var day = ScheduleData.S(row, "day");
                var periods = ExternalSchoolDisplay.Periods(row["periods"]).Where(p => !_changes.TryGetValue($"{day}:{p}", out var value) || value == "travel").ToArray();
                if (periods.Length == 0) continue;
                copy["periods"] = Array(periods);
            }
            travel.Add(copy);
        }
        foreach (var (key, value) in _changes)
        {
            var parts = key.Split(':'); var period = int.Parse(parts[1]);
            if (value == "external" && (!_original.TryGetValue(key, out var original) || original.Kind != "external"))
                external.Add(new JsonObject { ["id"] = "DRAFT_" + key, ["teacher_id"] = teacherId, ["school_id"] = "DRAFT_OTHER", ["day"] = parts[0], ["periods"] = Array([period]), ["all_day"] = false, ["teaching_hours_known"] = true });
            else if (value == "travel")
                travel.Add(new JsonObject { ["id"] = "DRAFT_" + key, ["teacher_id"] = teacherId, ["day"] = parts[0], ["periods"] = Array([period]) });
        }
        preview["external_teaching"] = external; preview["teacher_travel"] = travel;
        var slots = ExternalSchoolDisplay.Slots(preview, teacherId);
        foreach (var (key, value) in _changes)
            if (value is not ("external" or "travel")) slots.Remove(key);
        return slots;
    }
    private static JsonArray Array(IEnumerable<int> periods) => new(periods.Select(p => (JsonNode?)JsonValue.Create(p)).ToArray());
}
