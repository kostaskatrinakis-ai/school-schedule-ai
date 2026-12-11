using System.Reflection;
using System.Text.Json.Nodes;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Pages;

internal static class LessonSequenceChecks
{
    internal static void Run(Action<bool, string> check)
    {
        const BindingFlags instance = BindingFlags.NonPublic | BindingFlags.Instance;
        const BindingFlags statics = BindingFlags.NonPublic | BindingFlags.Static;
        var school = JsonNode.Parse("""
        {"schedule_frame":{"days":["Monday","Tuesday","Wednesday","Thursday","Friday"],"periods_per_day":7},
         "teachers":[{"id":"T1","name":"Άννα"},{"id":"T2","name":"Μαρία"}],
         "subjects":[{"id":"F","name":"Γαλλικά"},{"id":"T","name":"Τεχνολογία"},{"id":"H","name":"Οικιακή Οικονομία"}],
         "sections":[{"id":"C1","name":"Α1"},{"id":"C2","name":"Α2"},{"id":"G1","name":"Α1+Α2 Γαλλικά","is_teaching_group":true,"member_section_ids":["C1","C2"]},{"id":"C3","name":"Α3"}],
         "teaching_requirements":[{"id":"A1","teacher_id":"T1","subject_id":"F","section_id":"C1","hours_per_week":2},
         {"id":"A2","teacher_id":"T2","subject_id":"T","section_id":"C1","hours_per_week":1},
         {"id":"A3","teacher_id":"T1","subject_id":"H","section_id":"C1","hours_per_week":1},
         {"id":"GROUP","teacher_id":"T2","subject_id":"F","section_id":"G1","hours_per_week":2},
         {"id":"OTHER","teacher_id":"T1","subject_id":"H","section_id":"C3","hours_per_week":1}]}
        """)!.AsObject();
        var page = new DataCollectionPage(null!, "Περιορισμοί", "constraints", "", []);
        typeof(DataCollectionPage).GetField("_school", instance)!.SetValue(page, school);
        var helper = typeof(DataCollectionPage).Assembly.GetType("SchoolScheduleAI.Views.Pages.LessonSequenceData")!;
        var validation = helper.GetMethod("Validate", statics)!;
        JsonObject Rule(params string[] ids) => new() { ["id"] = "SEQ1", ["scope"] = "section", ["constraint_type"] = "section_subject_sequence", ["section_id"] = "C1", ["sequence_requirement_ids"] = new JsonArray(ids.Select(id => (JsonNode?)JsonValue.Create(id)).ToArray()), ["is_hard"] = true, ["is_enabled"] = true, ["weight"] = 10 };
        string? Error(JsonObject rule)
        {
            try { validation.Invoke(null, [school, rule]); return null; }
            catch (TargetInvocationException ex) when (ex.InnerException is InvalidOperationException) { return ex.InnerException.Message; }
        }
        Control Form(JsonObject? rule = null) => (Control)typeof(DataCollectionPage).GetMethod("BuildLessonSequenceForm", instance)!.Invoke(page, [rule])!;
        JsonObject Read() => ((Func<JsonObject>)typeof(DataCollectionPage).GetField("_constraintDraftRead", instance)!.GetValue(page)!)();
        bool Dirty() => ((Func<bool>)typeof(DataCollectionPage).GetField("_recordDraftDirty", instance)!.GetValue(page)!)();
        static T Control<T>(Control form, string id) where T : Control => form.GetLogicalDescendants().OfType<T>().Single(c => AutomationProperties.GetAutomationId(c) == id);
        static void Select(Control form, string id, string value)
        {
            var combo = Control<ComboBox>(form, id); combo.SelectedItem = combo.Items.OfType<EntityChoice>().Single(c => c.Id == value);
        }
        static void Click(Control form, string id) => Control<Button>(form, id).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));

        check(page.GetLogicalDescendants().OfType<Button>().Any(b => AutomationProperties.GetAutomationId(b) == "new-lesson-sequence" && b.IsVisible), "A visible teacher-independent sequence entry must be present on Constraints.");
        var form = Form();
        check(!Dirty(), "New editor starts clean.");
        check(Read()["sequence_requirement_ids"]!.AsArray().Count == 2, "New sequence starts with two rows.");
        check(!Read().ContainsKey("day") && !Read().ContainsKey("period"), "Any day/time defaults must remain optional.");
        check(!Control<ComboBox>(form, "sequence-subject-1").IsEnabled, "Subjects wait for explicit section selection.");
        Click(form, "sequence-save");
        check(Control<TextBlock>(form, "sequence-save-status").Text!.Contains("Επίλεξε το τμήμα"), "Invalid save gives inline Greek feedback without touching services.");
        Select(form, "sequence-section", "C1");
        check(Dirty(), "Section selection marks the draft changed.");
        var choices = Control<ComboBox>(form, "sequence-subject-1").Items.OfType<EntityChoice>().ToArray();
        check(choices.Any(c => c.Id == "GROUP") && !choices.Any(c => c.Id == "OTHER"), "Subject choices include overlapping teaching groups and exclude unrelated sections.");
        check(choices.Single(c => c.Id == "A1").Name.Contains("Άννα") && choices.Single(c => c.Id == "GROUP").Name.Contains("Μαρία"), "Ambiguous subject names identify their teachers.");
        check(choices.Single(c => c.Id == "A2").Name == "Τεχνολογία", "Unambiguous subject choices remain simple.");
        Select(form, "sequence-subject-1", "A1"); Select(form, "sequence-subject-2", "A2");
        check(Error(Read()) is null, "Two ordered subjects are valid.");
        Click(form, "sequence-add"); Select(form, "sequence-subject-3", "A3");
        check(Read()["sequence_requirement_ids"]!.ToJsonString() == "[\"A1\",\"A2\",\"A3\"]", "Adding a third subject preserves exact order.");
        Select(form, "sequence-day", "Tuesday"); Select(form, "sequence-start", "1");
        var preview = Control<TextBlock>(form, "sequence-preview").Text!;
        check(preview.Contains("Τρίτη") && preview.Contains("1η ώρα: Γαλλικά") && preview.Contains("2η ώρα: Τεχνολογία") && preview.Contains("3η ώρα: Οικιακή Οικονομία"), "Preview explains concrete day and every numbered hour.");
        check(preview.Contains("Μία φορά την εβδομάδα") && preview.Contains("Χωρίς ενδιάμεσο κενό"), "Preview makes once-weekly contiguous meaning explicit.");
        check(Control<ComboBox>(form, "sequence-start").Items.OfType<EntityChoice>().Count() == 6, "Three subjects in a seven-period day offer start times one through five plus any.");
        Click(form, "sequence-up-3");
        check(Read()["sequence_requirement_ids"]!.ToJsonString() == "[\"A1\",\"A3\",\"A2\"]", "Move up changes stored sequence, not just labels.");
        Click(form, "sequence-down-2");
        check(Read()["sequence_requirement_ids"]!.ToJsonString() == "[\"A1\",\"A2\",\"A3\"]", "Move down restores expected ordering.");
        Click(form, "sequence-remove-2");
        check(Read()["sequence_requirement_ids"]!.ToJsonString() == "[\"A1\",\"A3\"]", "Removing a middle subject closes the gap.");
        check(!Control<Button>(form, "sequence-remove-1").IsEnabled, "The editor retains the minimum two rows.");
        Select(form, "sequence-day", ""); Select(form, "sequence-start", "");
        check(Read()["day"] is null && Read()["period"] is null, "Clearing day/time restores free scheduling.");
        Select(form, "sequence-section", "C3");
        check(Read()["sequence_requirement_ids"]!.AsArray().All(id => id!.ToString() == ""), "Changing section clears incompatible subject selections.");
        check(Control<ComboBox>(form, "sequence-subject-1").Items.OfType<EntityChoice>().Any(c => c.Id == "OTHER"), "New section's subjects refresh immediately.");

        var existing = Rule("A1", "A2", "A3"); existing["day"] = "Friday"; existing["period"] = 3; existing["is_hard"] = false; existing["weight"] = 73; existing["is_enabled"] = false;
        var untouched = existing.ToJsonString(); form = Form(existing);
        check(JsonNode.DeepEquals(existing, Read()) && !Dirty(), "Existing sequence roundtrips order, day, hour, enabled, priority and strictness.");
        Select(form, "sequence-subject-2", "A1");
        check(Dirty() && existing.ToJsonString() == untouched, "Edits remain in the draft and preserve the source object.");
        check(Error(Read()) is null, "Repeated assignment is valid within its weekly hours.");
        Select(form, "sequence-subject-3", "A1");
        check(Error(Read())!.Contains("εβδομαδιαίες ώρες"), "Too many occurrences of one assignment are rejected.");
        var late = Rule("A1", "A2", "A3"); late["period"] = 6; form = Form(late);
        check(Read()["period"]!.GetValue<int>() == 6, "An invalid saved start is not silently changed.");
        check(Error(Read())!.Contains("δεν χωρά"), "Overflowing day end is explained before save.");
        check(Control<ComboBox>(form, "sequence-start").Items.OfType<EntityChoice>().Single(c => c.Id == "6").Name.Contains("δεν χωρά"), "Invalid preserved start is visibly marked.");
        var deleted = Rule("A1", "DELETED"); form = Form(deleted);
        check(Read()["sequence_requirement_ids"]![1]!.ToString() == "DELETED", "Deleted assignment reference is preserved for explicit correction.");
        check(Error(Read())!.Contains("δεν ανήκει"), "Deleted assignments prevent invalid save.");
        check(Error(Rule("A1")) is not null, "One subject cannot be a sequence.");
        check(Error(Rule("A1", "OTHER")) is not null, "Unrelated section assignments cannot be stored.");
        check(Error(Rule("A1", "GROUP")) is null, "A teaching-group assignment is valid for its member section.");
        var wrongDay = Rule("A1", "A2"); wrongDay["day"] = "Sunday";
        check(Error(wrongDay) is not null, "Non-working days cannot be stored.");
        var fractional = Rule("A1", "A2"); fractional["period"] = 1.5;
        check(Error(fractional) is not null, "Fractional start periods cannot be stored.");
        form = Form(); Select(form, "sequence-section", "C1");
        for (var i = 2; i < 7; i++) Click(form, "sequence-add");
        check(Read()["sequence_requirement_ids"]!.AsArray().Count == 7 && !Control<Button>(form, "sequence-add").IsEnabled, "Add cannot exceed the current school day length.");

        var sameRule = helper.GetMethod("SameRule", statics)!;
        var first = Rule("A1", "A2"); var duplicate = first.DeepClone().AsObject(); duplicate["id"] = "OTHER_ID"; duplicate["day"] = null; duplicate["period"] = null;
        check((bool)sameRule.Invoke(null, [first, duplicate])!, "Duplicate guard ignores record IDs and normalizes omitted optional values.");
        duplicate["sequence_requirement_ids"] = new JsonArray("A2", "A1");
        check(!(bool)sameRule.Invoke(null, [first, duplicate])!, "Reversing the order is a genuinely different rule.");
        duplicate = first.DeepClone().AsObject(); duplicate["day"] = "Tuesday";
        check(!(bool)sameRule.Invoke(null, [first, duplicate])!, "Different selected days stay distinct.");
        duplicate = first.DeepClone().AsObject(); duplicate["is_hard"] = false;
        check(!(bool)sameRule.Invoke(null, [first, duplicate])!, "Mandatory rule and preference stay distinct.");
        var description = (string)typeof(DataCollectionPage).GetMethod("ConstraintRuleDescription", instance)!.Invoke(page, [existing])!;
        check(description.Contains("Γαλλικά") && description.Contains("Τεχνολογία") && !description.Contains("sequence_requirement_ids"), "Saved rows and exports describe subjects rather than internal schema.");
        var sectionFilter = (ComboBox)typeof(DataCollectionPage).GetField("_constraintEntityFilter", instance)!.GetValue(page)!;
        sectionFilter.ItemsSource = new[] { new EntityChoice("teacher:T2", "Μαρία") }; sectionFilter.SelectedIndex = 0;
        check((bool)typeof(DataCollectionPage).GetMethod("ConstraintFilterMatches", instance)!.Invoke(page, [existing])!, "An involved teacher filter includes the section's sequence.");

        var changes = (JsonObject)helper.GetMethod("EditableChanges", statics)!.Invoke(null, [existing])!;
        check(!changes.ContainsKey("id") && !changes.ContainsKey("scope") && !changes.ContainsKey("constraint_type"), "Actual edit-record changes exclude identity and immutable metadata.");
        check(JsonNode.DeepEquals(changes["sequence_requirement_ids"], existing["sequence_requirement_ids"]) && changes["day"]!.ToString() == "Friday" && changes["period"]!.GetValue<int>() == 3,
            "Edit payload retains exactly the ordered subjects and placement the user selected.");
        var clearedChanges = (JsonObject)helper.GetMethod("EditableChanges", statics)!.Invoke(null, [Rule("A1", "A2")])!;
        check(clearedChanges.ContainsKey("day") && clearedChanges["day"] is null && clearedChanges.ContainsKey("period") && clearedChanges["period"] is null,
            "Clearing optional placement sends explicit nulls to update an existing rule.");
        school["sections"]!.AsArray().Add(new JsonObject { ["id"] = "C1_FR", ["name"] = "Α1 Γαλλικά", ["is_teaching_group"] = false });
        school["teaching_requirements"]!.AsArray().Add(new JsonObject { ["id"] = "SHADOW", ["teacher_id"] = "T1", ["subject_id"] = "2LANG_GYM", ["section_id"] = "C1", ["hours_per_week"] = 2 });
        school["teaching_requirements"]!.AsArray().Add(new JsonObject { ["id"] = "LANG", ["teacher_id"] = "T1", ["subject_id"] = "FR_GYM", ["section_id"] = "C1_FR", ["hours_per_week"] = 2 });
        var languageChoices = (EntityChoice[])helper.GetMethod("Choices", statics)!.Invoke(null, [school, "C1"])!;
        check(!languageChoices.Any(c => c.Id == "SHADOW"), "Base language shadow assignments are excluded from the picker when actual group assignments exist.");
        check(languageChoices.Any(c => c.Id == "LANG"), "Legacy C1_FR group is included for C1 even without explicit member sections.");
        check(Error(Rule("SHADOW", "A2")) is not null, "An existing shadow assignment is rejected before save instead of requesting an impossible rule.");
        check(Error(Rule("LANG", "A2")) is null, "The actual legacy language-group assignment can be sequenced with the section's other lesson.");
        school["sections"]!.AsArray().Add(new JsonObject { ["id"] = "C2_FR", ["name"] = "Α2 Γαλλικά", ["is_teaching_group"] = true, ["member_section_ids"] = new JsonArray() });
        school["teaching_requirements"]!.AsArray().Add(new JsonObject { ["id"] = "EMPTY_GROUP", ["teacher_id"] = "T1", ["subject_id"] = "FR_GYM", ["section_id"] = "C2_FR", ["hours_per_week"] = 2 });
        var emptyGroupChoices = (EntityChoice[])helper.GetMethod("Choices", statics)!.Invoke(null, [school, "C2"])!;
        check(!emptyGroupChoices.Any(c => c.Id == "EMPTY_GROUP"), "An explicit teaching group with no members does not silently inherit a legacy base section.");
        var directGroupChoices = (EntityChoice[])helper.GetMethod("Choices", statics)!.Invoke(null, [school, "C2_FR"])!;
        check(directGroupChoices.Any(c => c.Id == "EMPTY_GROUP"), "An explicit empty-member group's own direct assignment remains selectable for that group.");
    }
}
