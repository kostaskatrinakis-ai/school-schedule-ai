using System.Text.Json.Nodes;
using static SchoolScheduleAI.ViewModels.Pages.ScheduleData;

namespace SchoolScheduleAI.ViewModels.Pages;

public static class GelAssignments
{
    /// <summary>Show both alternatives until the class chooses one. Keep invalid
    /// double assignments visible so either one can still be corrected.</summary>
    public static JsonObject[] VisibleRows(JsonObject[] rows)
    {
        var inUse = rows.Where(r => I(r, "assigned_hours") > 0).Select(r => S(r, "subject_id")).ToHashSet();
        return rows.Where(r => I(r, "assigned_hours") > 0 || !inUse.Contains(S(r, "subject_id") switch
        {
            "REL_GEL" => "ETH_GEL", "ETH_GEL" => "REL_GEL",
            "FR_GEL" => "DE_GEL", "DE_GEL" => "FR_GEL", _ => ""
        })).ToArray();
    }

    // "ANY" is a filter. Saving it as A/B would exclude teachers eligible only for C.
    public static string? Rank(JsonObject school, JsonObject? row, string filter, string? teacher, string? coTeacher = null)
    {
        if (!IsGel(school)) return filter == "ANY" ? "A/B" : filter;
        if (row == null || string.IsNullOrEmpty(teacher)) return null;
        var special = Objects(school["teachers"]).Any(t => S(t, "id") == coTeacher && B(t, "is_special_education"));
        bool Eligible(string rank, string id) =>
            row["eligible_teacher_ids_by_type"]?[rank] is JsonArray ids && ids.Any(x => x?.ToString() == id);
        bool Pair(string rank) => Eligible(rank, teacher) &&
            (string.IsNullOrEmpty(coTeacher) || special || Eligible(rank, coTeacher));
        if (filter != "ANY") return Pair(filter) ? filter : null;
        foreach (var rank in new[] { "A", "B", "C" }) if (Pair(rank)) return rank;
        if (!string.IsNullOrEmpty(coTeacher) && (Eligible("A", teacher) || Eligible("B", teacher)) &&
            (Eligible("A", coTeacher) || Eligible("B", coTeacher))) return "A/B";
        return null;
    }
}
