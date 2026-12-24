using System.Text.Json.Nodes;
namespace SchoolScheduleAI.ViewModels.Pages;
public sealed record EntityChoice(string Id, string Name) { public override string ToString() => Name; }
public sealed record Lesson(string AssignmentId, int Index, string TeacherId, string CoTeacherId, string SubjectId, string SectionId, string RoomId, string Day, int Period, JsonObject Source);
public static class ScheduleData
{
    public static bool IsGel(JsonObject school) => S(school,"school_type") == "gel";
    public static bool IsGelGroup(JsonObject school, JsonNode? section) =>
        IsGel(school) && B(section,"is_teaching_group") && S(section,"id").StartsWith("GEL_", StringComparison.Ordinal);
    public static string S(JsonNode? node, string key, string fallback = "") => node?[key]?.ToString() ?? fallback;
    public static int I(JsonNode? node, string key, int fallback = 0) => int.TryParse(S(node, key), out var n) ? n : fallback;
    public static bool B(JsonNode? node, string key) => bool.TryParse(S(node,key), out var b) && b;
    public static IEnumerable<JsonObject> Objects(JsonNode? node) => node is JsonArray array ? array.OfType<JsonObject>() : [];
    public static string Name(JsonObject school, string collection, string id) => SchoolDisplayNames.Name(school, collection, id);
    public static EntityChoice[] Choices(JsonObject school, string collection, bool all = false) => (all ? new[]{new EntityChoice("", "Όλα")} : []).Concat(Objects(school[collection]).Select(x=>new EntityChoice(S(x,"id"),Name(school, collection, S(x,"id"))))).ToArray();
    public static string[] Days(JsonObject school) => school["schedule_frame"]?["days"] is JsonArray days ? days.Select(x=>x!.ToString()).ToArray() : ["Monday","Tuesday","Wednesday","Thursday","Friday"];
    public static int Periods(JsonObject school) => Math.Clamp(I(school["schedule_frame"],"periods_per_day",7),1,12);
    public static string DayLabel(string day) => day switch { "Monday"=>"Δευτέρα", "Tuesday"=>"Τρίτη", "Wednesday"=>"Τετάρτη", "Thursday"=>"Πέμπτη", "Friday"=>"Παρασκευή", "Saturday"=>"Σάββατο", "Sunday"=>"Κυριακή", _=>day };
    public static IReadOnlyList<Lesson> Lessons(JsonNode? schedule)
    {
        var output=new List<Lesson>();
        foreach(var assignment in Objects(schedule?["scheduled_assignments"]))
        {
            var index=0;
            foreach(var entry in Objects(assignment["entries"]))
                output.Add(new(S(entry,"assignment_id",S(assignment,"requirement_id")),index++,S(entry,"teacher_id"),S(entry,"co_teacher_id"),S(entry,"subject_id"),S(entry,"section_id"),S(entry,"room_id"),S(entry["slot"],"day"),I(entry["slot"],"period"),entry));
        }
        return output;
    }
    public static bool SectionContains(JsonObject school,string sectionId,string visibleId)
    {
        if(sectionId==visibleId)return true;
        var group=Objects(school["sections"]).FirstOrDefault(x=>S(x,"id")==sectionId);
        if (IsGel(school))
        {
            if (I(group?["member_student_counts"], visibleId, -1) == 0 ||
                group?["member_student_numbers"]?[visibleId] is JsonArray { Count: 0 }) return false;
            // A shared core or general lesson belongs to a track only if all of
            // its pupils participate, using numbers local to each base section.
            var band = S(group, "parallel_group_id");
            if (band.StartsWith("GEL_orientation_", StringComparison.Ordinal) &&
                (band.EndsWith("_core", StringComparison.Ordinal) || band.EndsWith("_general", StringComparison.Ordinal)))
            {
                var main = Objects(school["sections"]).FirstOrDefault(s => S(s,"id") == visibleId);
                if (S(main, "parallel_group_id") == band[..band.LastIndexOf('_')] + "_main")
                {
                    var selected = Pupils(main!);
                    var shared = Pupils(group!);
                    return selected.Count > 0 && selected.Count == I(main, "count") &&
                        shared.Count == I(group, "count") && selected.IsSubsetOf(shared);
                }
            }
        }
        return group?["member_section_ids"] is JsonArray members && members.Any(x=>x?.ToString()==visibleId);
    }
    private static HashSet<(string Section, int Number)> Pupils(JsonObject group)
    {
        var result = new HashSet<(string, int)>();
        foreach (var id in group["member_section_ids"] as JsonArray ?? [])
        {
            if (id is null) continue;
            foreach (var number in group["member_student_numbers"]?[id.ToString()] as JsonArray ?? [])
                if (int.TryParse(number?.ToString(), out var n) && n > 0) result.Add((id.ToString(), n));
        }
        return result;
    }
    public static (TimeSpan Start, TimeSpan End) PeriodTime(int period)
    {
        string[] starts=["08:15","09:05","10:00","10:55","11:50","12:40","13:30"];
        string[] ends=["09:00","09:50","10:45","11:40","12:35","13:25","14:10"];
        if(period<=7) return(TimeSpan.Parse(starts[Math.Max(period,1)-1]),TimeSpan.Parse(ends[Math.Max(period,1)-1]));
        var start=TimeSpan.FromMinutes(850+5+(period-8)*50); return(start,start+TimeSpan.FromMinutes(45));
    }
    public static string PeriodLabel(int period) { var t=PeriodTime(period);return $"{period}η\n{t.Start:hh\\:mm}–{t.End:hh\\:mm}"; }
}
