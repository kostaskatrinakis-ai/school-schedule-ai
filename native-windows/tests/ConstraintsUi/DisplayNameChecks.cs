using System.Reflection;
using System.Text.Json.Nodes;
using Avalonia.Controls;
using Avalonia.LogicalTree;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Pages;
using SchoolScheduleAI.Services;

internal static class DisplayNameChecks
{
    internal static void Run(Action<bool, string> check)
    {
        var school = JsonNode.Parse("""
        {"schedule_frame":{"days":["Monday"],"periods_per_day":2},"teachers":[{"id":"T_INTERNAL","name":"Άννα Παραδείγματος"}],"subjects":[{"id":"S_INTERNAL","name":"Γαλλικά"}],"sections":[{"id":"C_INTERNAL","name":"Α1"}],"rooms":[{"id":"R_INTERNAL","name":"Εργαστήριο"}],"teaching_requirements":[{"id":"Q_INTERNAL","teacher_id":"T_INTERNAL","subject_id":"S_INTERNAL","section_id":"C_INTERNAL","hours_per_week":1}],"base_schedule":{"scheduled_assignments":[{"requirement_id":"Q_INTERNAL","entries":[{"assignment_id":"Q_INTERNAL","teacher_id":"T_INTERNAL","subject_id":"S_INTERNAL","section_id":"C_INTERNAL","room_id":"R_INTERNAL","slot":{"day":"Monday","period":1}}]}]}}
        """)!.AsObject();
        var before = school.ToJsonString();
        foreach (var (collection, id, name) in new[] { ("teachers", "T_INTERNAL", "Άννα Παραδείγματος"), ("subjects", "S_INTERNAL", "Γαλλικά"), ("sections", "C_INTERNAL", "Α1"), ("rooms", "R_INTERNAL", "Εργαστήριο") })
        {
            var choice = ScheduleData.Choices(school, collection).Single();
            check(choice.Id == id && choice.Name == name && choice.ToString() == name, "Names-only choices must retain their identity.");
        }
        check(SchoolDisplayNames.Text(school, "T_INTERNAL / S_INTERNAL / C_INTERNAL / R_INTERNAL") == "Άννα Παραδείγματος / Γαλλικά / Α1 / Εργαστήριο", "Validation references must resolve to registered names.");
        check(SchoolDisplayNames.Text(school, "X_T_INTERNAL_SUFFIX") == "X_T_INTERNAL_SUFFIX", "Partial words must not be replaced.");
        var checklist = new ChoiceCheckList(ScheduleData.Choices(school, "subjects"), ["S_INTERNAL", "S_MISSING"]);
        check(checklist.SelectedIdValues().Order().SequenceEqual(new[] { "S_INTERNAL", "S_MISSING" }.Order()), "Opening a named checklist must retain missing references.");
        check(!Labels(checklist).Any(x => x.Contains("_INTERNAL") || x.Contains("S_MISSING")), "Checklist labels must not expose keys, including missing records.");
        var report = ReportView.Build(JsonNode.Parse("""{"id":"REPORT_INTERNAL","teacher_id":"T_INTERNAL","subject_name":"Γαλλικά","message":"R_INTERNAL","requirement_id":"Q_INTERNAL"}"""), school: school);
        var text = string.Join("\n", Labels(report));
        check(text.Contains("Άννα Παραδείγματος") && text.Contains("Γαλλικά") && text.Contains("Εργαστήριο") && !text.Contains("_INTERNAL"), "Report controls must show references by name and hide technical report IDs.");
        var grid = new TimetableGrid(school, school["base_schedule"], "section", "C_INTERNAL");
        text = string.Join("\n", Labels(grid));
        check(text.Contains("Γαλλικά") && text.Contains("Άννα Παραδείγματος") && text.Contains("Εργαστήριο") && !text.Contains("_INTERNAL"), "Real timetable controls must show registered names.");
        check(!text.Contains(SubjectPalette.Get("S_INTERNAL", "Γαλλικά", false).Cue), "Timetable color codes must remain internal.");
        var page = new DataCollectionPage(null!, "Μαθήματα", "subjects", "", []);
        var flags = BindingFlags.NonPublic | BindingFlags.Instance;
        typeof(DataCollectionPage).GetField("_school", flags)!.SetValue(page, school);
        var combo = (ComboBox)typeof(DataCollectionPage).GetMethod("Combo", flags)!.Invoke(page, ["teachers", JsonValue.Create("T_MISSING"), false])!;
        check(combo.SelectedItem is EntityChoice { Id: "T_MISSING", Name: "Εκπαιδευτικός που λείπει" }, "Editing a missing reference must never silently select another teacher.");
        check(school.ToJsonString() == before, "Rendering must not mutate school data.");
    }

    private static IEnumerable<string> Labels(Control root) => root.GetLogicalDescendants().OfType<Control>().Prepend(root)
        .Select(c => c switch { SelectableTextBlock text => text.Text ?? "", TextBlock text => text.Text ?? "", CheckBox check => check.Content?.ToString() ?? "", _ => "" });
}
