using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace SchoolScheduleAI.ViewModels.Pages;

public static class SchoolDisplayNames
{
    public static string Missing(string collection) => collection switch
    {
        "teachers" => "Εκπαιδευτικός που λείπει", "subjects" => "Μάθημα που λείπει",
        "sections" => "Τμήμα που λείπει", "rooms" => "Αίθουσα που λείπει", _ => "Στοιχείο που λείπει"
    };

    public static string Name(JsonObject school, string collection, string id)
    {
        if (string.IsNullOrWhiteSpace(id)) return "";
        var item = ScheduleData.Objects(school[collection]).FirstOrDefault(x => ScheduleData.S(x, "id") == id);
        var name = ScheduleData.S(item, "name");
        return string.IsNullOrWhiteSpace(name) ? Missing(collection) : name;
    }

    public static string Resolve(JsonObject school, string id)
    {
        foreach (var collection in new[] { "teachers", "subjects", "sections", "rooms", "external_schools", "duty_posts" })
            if (ScheduleData.Objects(school[collection]).Any(x => ScheduleData.S(x, "id") == id)) return Name(school, collection, id);
        if (ScheduleData.Objects(school["teaching_requirements"]).FirstOrDefault(x => ScheduleData.S(x, "id") == id) is { } assignment)
            return string.Join(" · ", new[] { Name(school, "subjects", ScheduleData.S(assignment, "subject_id")), Name(school, "sections", ScheduleData.S(assignment, "section_id")), Name(school, "teachers", ScheduleData.S(assignment, "teacher_id")) });
        return "Στοιχείο που λείπει";
    }

    public static string Text(JsonObject school, string text, IEnumerable<string>? relatedIds = null)
    {
        var ids = new[] { "teachers", "subjects", "sections", "rooms", "external_schools", "duty_posts", "teaching_requirements", "constraints" }
            .SelectMany(collection => ScheduleData.Objects(school[collection]).Select(x => ScheduleData.S(x, "id")))
            .Concat(relatedIds ?? []).Where(x => x.Length > 0).Distinct().OrderByDescending(x => x.Length);
        var alternatives = ids.Select(Regex.Escape).ToArray();
        return alternatives.Length == 0 ? text : Regex.Replace(text,
            @"(?<![\p{L}\p{N}_-])(?:" + string.Join("|", alternatives) + @")(?![\p{L}\p{N}_-])",
            match => Resolve(school, match.Value));
    }
}
