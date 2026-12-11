using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Views.Pages;

public sealed record ProjectedAvailability(bool Hard, string[] Reasons, string[] RuleIds);

public static class AvailabilityProjection
{
    // Derived cells are display-only and never become editable availability payloads.
    public static Dictionary<string, ProjectedAvailability> Rules(JsonObject school, string teacher)
    {
        var result = new Dictionary<string, ProjectedAvailability>(); var days = ScheduleData.Days(school); var max = ScheduleData.Periods(school);
        foreach (var rule in ScheduleData.Objects(school["constraints"]).Where(r => ScheduleData.S(r, "teacher_id") == teacher && (!r.ContainsKey("is_enabled") || ScheduleData.B(r, "is_enabled"))))
        {
            var type = ScheduleData.S(rule, "constraint_type"); var day = ScheduleData.S(rule, "day");
            int[] periods; string[] selectedDays; string label;
            switch (type)
            {
                case "teacher_max_period":
                    if (rule["min_days"] is not null) continue;
                    var last = ScheduleData.I(rule, "max_period", ScheduleData.I(rule, "period", max)); if (last >= max) continue;
                    periods = Enumerable.Range(Math.Max(1, last + 1), max - Math.Max(1, last + 1) + 1).ToArray(); selectedDays = day.Length > 0 ? days.Where(d => d == day).ToArray() : days; label = $"Όριο έως {last}η ώρα"; break;
                case "teacher_day_off":
                    if (!days.Contains(day)) continue; selectedDays = [day]; periods = Enumerable.Range(1, max).ToArray(); label = "Ημέρα εκτός σχολείου"; break;
                case "teacher_avoid_first_period": case "avoid_first_period":
                    selectedDays = days; periods = [1]; label = "Αποφυγή 1ης ώρας"; break;
                case "avoid_last_period":
                    selectedDays = days; periods = [max]; label = "Αποφυγή τελευταίας ώρας"; break;
                default: continue;
            }
            var hard = !rule.ContainsKey("is_hard") || ScheduleData.B(rule, "is_hard"); var reason = label + (hard ? " — υποχρεωτικό" : " — προτίμηση");
            foreach (var d in selectedDays) foreach (var period in periods)
            {
                var key = $"{d}:{period}"; result.TryGetValue(key, out var previous);
                result[key] = new(hard || previous?.Hard == true, (previous?.Reasons ?? []).Append(reason).Distinct().ToArray(), (previous?.RuleIds ?? []).Append(ScheduleData.S(rule, "id")).Distinct().ToArray());
            }
        }
        return result;
    }
}
