using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Views.Pages;

/// <summary>Presentation only: external lessons never become local teaching assignments.</summary>
public static class ExternalSchoolDisplay
{
    public sealed record Slot(string Kind, string Label, string CommitmentId, bool Manual = false);
    public static JsonObject[] Travel(JsonObject school, string teacherId) => ScheduleData.Objects(school["teacher_travel"])
        .Where(x => ScheduleData.S(x, "teacher_id") == teacherId).ToArray();
    public static JsonObject[] Commitments(JsonObject school, string teacherId) => ScheduleData.Objects(school["external_teaching"])
        .Where(x => ScheduleData.S(x, "teacher_id") == teacherId).ToArray();
    public static int[] Periods(JsonNode? value) => (value as JsonArray ?? []).Select(x => int.TryParse(x?.ToString(), out var p) ? p : 0).Where(p => p > 0).Distinct().Order().ToArray();
    public static int[] TeachingPeriods(JsonObject commitment) => Periods(commitment["periods"]).Except(Periods(commitment["excluded_periods"])).ToArray();
    public static string SchoolName(JsonObject school, string id) => ScheduleData.Objects(school["external_schools"])
        .Where(x => ScheduleData.S(x, "id") == id).Select(x => ScheduleData.S(x, "name")).FirstOrDefault() ?? "Άλλο σχολείο";
    public static Dictionary<string, Slot> Slots(JsonObject school, string teacherId)
    {
        var result = new Dictionary<string, Slot>();
        foreach (var commitment in Commitments(school, teacherId))
        {
            var day = ScheduleData.S(commitment, "day"); var id = ScheduleData.S(commitment, "id");
            var periods = TeachingPeriods(commitment); var allDay = ScheduleData.B(commitment, "all_day");
            var schoolId = ScheduleData.S(commitment, "school_id"); var name = SchoolName(school, schoolId);
            var known = !commitment.ContainsKey("teaching_hours_known") || ScheduleData.B(commitment, "teaching_hours_known");
            foreach (var period in (allDay ? Enumerable.Range(1, ScheduleData.Periods(school)) : periods).Except(Periods(commitment["excluded_periods"])))
            {
                var teaching = known && periods.Contains(period);
                var details = teaching ? string.Join(" · ", new[] { ScheduleData.S(commitment, "subject_name").Trim(), ScheduleData.S(commitment, "section_name").Trim() }.Where(s => s.Length > 0)) : "";
                var label = teaching ? $"Άλλο σχολείο\n{name}" : $"Δέσμευση ημέρας\n{name}\nΟι ώρες διδασκαλίας δεν έχουν δηλωθεί για αυτή την περίοδο.";
                if (details.Length > 0) label += "\n" + details;
                result[$"{day}:{period}"] = new("external", label, id);
            }
        }
        foreach (var commitment in Commitments(school, teacherId).Where(c => !c.ContainsKey("teaching_hours_known") || ScheduleData.B(c, "teaching_hours_known")))
        {
            var other = ScheduleData.Objects(school["external_schools"]).FirstOrDefault(s => ScheduleData.S(s, "id") == ScheduleData.S(commitment, "school_id"));
            if (other is null || ScheduleData.B(other, "co_located")) continue;
            var travel = ScheduleData.I(other, "travel_periods"); var day = ScheduleData.S(commitment, "day");
            foreach (var period in TeachingPeriods(commitment))
            for (var offset = 1; offset <= travel; offset++)
            foreach (var neighbor in new[] { period - offset, period + offset })
                if (neighbor >= 1 && neighbor <= ScheduleData.Periods(school))
                    result.TryAdd($"{day}:{neighbor}", new("travel", "Προστατευμένος χρόνος μετακίνησης\nΔεν προσμετράται στη διδασκαλία.", ScheduleData.S(commitment, "id")));
        }
        foreach (var travel in Travel(school, teacherId))
            foreach (var period in Periods(travel["periods"]))
            {
                var key = $"{ScheduleData.S(travel, "day")}:{period}";
                if (!result.TryGetValue(key, out var current) || current.Kind != "external")
                    result[key] = new("travel", "Δηλωμένη μετακίνηση\nΔεν προσμετράται στη διδασκαλία.", ScheduleData.S(travel, "id"), true);
            }
        return result;
    }
    public static (int Local, int External, bool Complete) Totals(JsonObject school, JsonNode? schedule, string teacherId)
    {
        var local = ScheduleData.Lessons(schedule).Where(l => l.TeacherId == teacherId || l.CoTeacherId == teacherId).Select(l => (l.Day, l.Period)).Distinct().Count();
        var commitments = Commitments(school, teacherId);
        var external = commitments.Where(c => !c.ContainsKey("teaching_hours_known") || ScheduleData.B(c, "teaching_hours_known"))
            .SelectMany(c => TeachingPeriods(c).Select(p => (ScheduleData.S(c, "day"), p))).Distinct().Count();
        return (local, external, commitments.All(c => !c.ContainsKey("teaching_hours_known") || ScheduleData.B(c, "teaching_hours_known")));
    }
}
