using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Views.Pages;

internal static class ConstraintEntryValidation
{
    internal static bool IsAllWeek(string type) => type is "teacher_avoid_first_period" or "avoid_first_period" or "avoid_last_period";

    // Mirror editable_schedule_rules.pre_solve_errors for the relation references that
    // are not checked by the persisted Pydantic field types themselves.
    internal static void Validate(JsonObject school, JsonObject rule)
    {
        var type = ScheduleData.S(rule, "constraint_type");
        if (type == "teacher_daily_hours_target")
        {
            var teacher = ScheduleData.S(rule, "teacher_id");
            if (!ScheduleData.Objects(school["teachers"]).Any(t => ScheduleData.S(t, "id") == teacher))
                throw new InvalidOperationException("Επίλεξε υπάρχοντα εκπαιδευτικό για τον ημερήσιο στόχο ωρών.");
            if (rule["target_hours"] is not JsonValue value || !value.TryGetValue<int>(out var hours) || hours < 1 || hours > ScheduleData.Periods(school))
                throw new InvalidOperationException($"Οι ώρες διδασκαλίας πρέπει να είναι ακέραιος αριθμός από 1 έως {ScheduleData.Periods(school)}.");
            var day = ScheduleData.S(rule, "day");
            if (day.Length > 0 && !ScheduleData.Days(school).Contains(day))
                throw new InvalidOperationException("Επίλεξε ημέρα από το σχολικό πλαίσιο ή οποιαδήποτε ημέρα.");
        }
        if (type == LessonSequenceData.Type) LessonSequenceData.Validate(school, rule);
        if (type == "staff_no_overlap")
        {
            var leadership = !rule.ContainsKey("use_school_leadership") || ScheduleData.B(rule, "use_school_leadership");
            var ids = leadership
                ? new[] { ScheduleData.S(school, "director_teacher_id"), ScheduleData.S(school, "deputy_teacher_id") }.Where(id => id.Length > 0).ToArray()
                : (rule["teacher_ids"] as JsonArray ?? new JsonArray()).Select(id => id?.ToString() ?? "").ToArray();
            var teachers = ScheduleData.Objects(school["teachers"]).Select(t => ScheduleData.S(t, "id")).ToHashSet();
            if (ids.Length < 2 || ids.Distinct().Count() != ids.Length || ids.Any(id => !teachers.Contains(id)))
                throw new InvalidOperationException(leadership
                    ? "Όρισε δύο διαφορετικούς, υπαρκτούς εκπαιδευτικούς στους ρόλους διεύθυνσης ή απενεργοποίησε τη χρήση ρόλων και επίλεξε εκπαιδευτικούς."
                    : "Επίλεξε τουλάχιστον δύο διαφορετικούς, υπαρκτούς εκπαιδευτικούς.");
        }
        if (type == "lesson_adjacency")
        {
            var requirements = ScheduleData.Objects(school["teaching_requirements"]).ToDictionary(r => ScheduleData.S(r, "id"));
            var anchorId = ScheduleData.S(rule, "anchor_requirement_id");
            var links = ScheduleData.Objects(rule["adjacency_links"]).ToArray();
            if (!requirements.TryGetValue(anchorId, out var anchor) || links.Length == 0 ||
                links.Any(link => ScheduleData.S(link, "requirement_id") == anchorId || !requirements.ContainsKey(ScheduleData.S(link, "requirement_id"))))
                throw new InvalidOperationException("Επίλεξε υπάρχουσα βασική ανάθεση και τουλάχιστον μία διαφορετική, υπαρκτή συνδεδεμένη ανάθεση.");
            if ((!rule.ContainsKey("is_hard") || ScheduleData.B(rule, "is_hard")) && links.Length > ScheduleData.I(anchor, "hours_per_week"))
                throw new InvalidOperationException("Κάθε υποχρεωτική διαδοχή χρειάζεται διαφορετική εβδομαδιαία εμφάνιση της βασικής ανάθεσης. Μείωσε τα ζεύγη ή αύξησε τις ώρες της ανάθεσης στην πηγή τους.");
        }
    }
}
