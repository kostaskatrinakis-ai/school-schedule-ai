using System.Reflection;
using System.Text.Json.Nodes;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Threading;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Pages;

internal static class GelChecks
{
    private static IEnumerable<T> Children<T>(Control root) => root.GetLogicalDescendants().OfType<T>();
    private static Button Find(Control root, string name) => Children<Button>(root).Single(b => Equals(b.Content, name));
    private static void Click(Control root, string name)
    {
        Find(root, name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Dispatcher.UIThread.RunJobs();
    }
    private static JsonObject Read(string json) => JsonNode.Parse(json)!.AsObject();

    internal static void Run(Action<bool, string> check)
    {
        var school = Read("""
            {"school_type":"gel","_native_expected_revision":"original",
             "sections":[{"id":"C1","grade":"3","count":4,"name":"Γ1"},
                         {"id":"C2","grade":"Γ΄","count":4,"name":"Γ2"}],
             "teachers":[{"id":"special","is_special_education":true}]}
            """);
        var original = school.ToJsonString();
        var owner = new Window();
        owner.Show();
        Profiles(check, owner);
        Groups(check, owner, school);
        Assignments(check, school);
        check(school.ToJsonString() == original, "The forms must not mutate their input snapshot.");
        Projections(check);
        owner.Close();
    }

    private static void Profiles(Action<bool, string> check, Window owner)
    {
        var assembly = typeof(GelGroupsDialog).Assembly;
        var build = assembly.GetType("SchoolScheduleAI.Views.Pages.SchoolTypeCard")!
            .GetMethod("Build", BindingFlags.NonPublic | BindingFlags.Static)!;
        var directory = assembly.GetType("SchoolScheduleAI.Services.SchoolProfiles")!
            .GetMethod("DirectoryFor", BindingFlags.NonPublic | BindingFlags.Static)!;
        string PathFor(string id) => (string)directory.Invoke(null, ["root", id])!;
        check(PathFor("main") == "root" && PathFor("gel") == Path.Combine("root", "SchoolProfiles", "gel")
            && PathFor("gel") != PathFor("gymnasium"), "Retain main storage and isolate the two optional profiles.");
        var requests = new List<JsonObject>();
        var opened = new List<string>();
        Func<JsonObject, Task> apply = payload => { requests.Add(payload); return Task.CompletedTask; };
        var consent = true;
        Func<string, string, Task<bool>> confirm = (_, _) => Task.FromResult(consent);
        var school = Read("""{"_native_expected_revision":"r1","school_type":"gymnasium"}""");
        void Render(string profile = "main")
        {
            owner.Content = (Control)build.Invoke(null, [school, profile, apply, (Func<Task<bool>>)(() => Task.FromResult(true)),
                confirm, (Action<string>)opened.Add])!;
            Dispatcher.UIThread.RunJobs();
        }
        ToggleButton Segment(string id) => Children<ToggleButton>(owner).Single(x => Equals(x.Tag, id));
        Render();
        check(Segment("gymnasium").IsChecked == true && requests.Count == 0, "Opening the switch does not change an old school.");
        Segment("gel").IsChecked = true;
        check(requests.Count == 1 && requests[0]["school_type"]?.ToString() == "gel" &&
            requests[0]["expected_revision"]?.ToString() == "r1", "Changing the type loads GEL with revision checking.");
        school["teaching_requirements"] = new JsonArray(new JsonObject { ["id"] = "existing" });
        Render();
        consent = false;
        Segment("gel").IsChecked = true;
        check(opened.Count == 0 && requests.Count == 1 && Segment("gymnasium").IsChecked == true,
            "Declining a separate profile preserves selections and the school.");
        consent = true;
        Segment("gel").IsChecked = true;
        check(opened.SequenceEqual(["gel"]) && requests.Count == 1, "Never convert a populated Gymnasium.");
        school.Remove("teaching_requirements");
        foreach (var key in new[] { "teachers", "sections", "rooms", "external_teaching" })
        {
            school[key] = new JsonArray(new JsonObject { ["id"] = "existing" });
            Render();
            Segment("gel").IsChecked = true;
            check(opened.Count == 2 && opened[1] == "gel" && requests.Count == 1, "Protect existing " + key);
            opened.RemoveAt(1);
            school.Remove(key);
        }
        school["school_type"] = "gel";
        Render("gel");
        Click(owner, "Βασικό προφίλ");
        check(opened.SequenceEqual(["gel", "main"]), "Return to main without writing over another school.");
        owner.Content = null;
    }

    private static void Groups(Action<bool, string> check, Window owner, JsonObject school)
    {
        var plans = Read("""{"plans":[],"expected_revision":"original"}""");
        var requests = new List<JsonObject>();
        var reply = Read("""{"status":"ok","saved":false,"group_names":["Κοινή Φυσική","Κοινή Ιστορία ΓΠ"]}""");
        Task<JsonObject> Execute(JsonObject payload) { requests.Add(payload); return Task.FromResult(reply); }
        static Task<bool> Yes(string _, string __) => Task.FromResult(true);
        const string preview = "Έλεγχος και προεπισκόπηση", save = "Αποθήκευση ομάδων";
        var dialog = new GelGroupsDialog(school, plans, Execute, Yes);
        var result = dialog.ShowDialog<bool>(owner);
        Dispatcher.UIThread.RunJobs();
        var plan = Children<ComboBox>(dialog).Single(x => AutomationProperties.GetAutomationId(x) == "gel-plan");
        check(plan.ItemCount == 2 && plan.SelectedItem!.ToString()!.Contains("Προσανατολισμός"),
            "Grade C offers orientation and religion only.");
        check(requests.Count == 0 && !Find(dialog, save).IsEnabled, "No implicit preview or save.");
        Click(dialog, save);
        check(requests.Count == 0, "Do not submit an unreviewed draft.");
        TextBox[] Inputs(string name) => Children<TextBox>(dialog).Where(x => AutomationProperties.GetName(x) == name).ToArray();
        var first = Inputs("Γ1"); var second = Inputs("Γ2");
        check(first.Length == 4 && second.Length == 4, "Four grade C paths for each section.");
        for (var n = 0; n < 4; n++) first[n].Text = second[n].Text = (n + 1).ToString();
        var shared = Inputs("Κοινή διδασκαλία");
        shared[1].Text = shared[2].Text = "Κ1";
        Dispatcher.UIThread.RunJobs();
        check(!plan.IsEnabled, "Editing prevents switching to a different plan by accident.");
        Click(dialog, preview);
        var request = requests.Single();
        check(request["preview"]?.GetValue<bool>() == true && request["expected_revision"]?.ToString() == "original" &&
            request["grade"]?.ToString() == "3" && request["kind"]?.ToString() == "orientation" &&
            request["section_ids"]?.AsArray().Count == 2, "Submit the exact sections and revision.");
        check(request["groups"]?[1]?["shared"]?.ToString() == "Κ1" && request["groups"]?[2]?["shared"]?.ToString() == "Κ1"
            && request["groups"]?[2]?["track"]?.ToString() == "health" && request["groups"]?[3]?["members"]?["C2"]?.ToString() == "4",
            "Keep the joint science/health block and anonymous numbers.");
        check(Find(dialog, save).IsEnabled && Children<TextBlock>(dialog).Any(t => t.Text?.Contains("Κοινή Ιστορία ΓΠ") == true),
            "The preview includes derived groups.");
        Inputs("Όνομα ομάδας")[0].Text = "Γ΄ Ανθρωπιστικών";
        Dispatcher.UIThread.RunJobs();
        Click(dialog, save);
        check(!Find(dialog, save).IsEnabled && requests.Count == 1, "Changing the draft invalidates the preview.");
        Click(dialog, preview);
        reply = Read("""{"status":"ok","saved":true}""");
        Click(dialog, save);
        check(result.IsCompletedSuccessfully && result.Result && requests.Count == 3 && !requests[2].ContainsKey("preview"),
            "Only a verified and saved partition closes as successful.");
        var saved = requests[^1].DeepClone().AsObject();
        saved["section_ids"] = new JsonArray("C1");
        plans["plans"] = new JsonArray(saved);
        dialog = new GelGroupsDialog(school, plans, Execute, Yes,
            Read("""{"id":"GEL_orientation_id_joint_1_2","member_section_ids":["C1"]}"""));
        result = dialog.ShowDialog<bool>(owner);
        Dispatcher.UIThread.RunJobs();
        check(Inputs("Γ1").Length == 4 && Inputs("Γ2").Length == 0 && Inputs("Κοινή διδασκαλία")[1].Text == "Κ1",
            "Editing a generated group restores its source plan.");
        plan = Children<ComboBox>(dialog).Single(x => AutomationProperties.GetAutomationId(x) == "gel-plan");
        plan.SelectedIndex = 1;
        check(Inputs("Γ1").Length == 0 && Inputs("Γ2").Length == 4, "A second plan excludes occupied sections.");
        plan.SelectedIndex = 0;
        Click(dialog, "Διαγραφή κατανομής");
        check(result.IsCompletedSuccessfully && result.Result && requests[^1]["remove"]?.GetValue<bool>() == true,
            "The confirmed removal goes through the engine.");
    }

    private static void Assignments(Action<bool, string> check, JsonObject school)
    {
        var row = Read("""{"eligible_teacher_ids_by_type":{"A":["t1"],"B":["t2"],"C":["t3"],"ANY":["t1","t2","t3"]}}""");
        check(GelAssignments.Rank(school, row, "ANY", "t3") == "C", "Save C when only eligible for C.");
        check(GelAssignments.Rank(school, row, "A", "t3") == null, "Respect explicit assignment filters.");
        check(GelAssignments.Rank(school, row, "ANY", "t3", "special") == "C", "Special education co-teachers are permitted.");
        check(GelAssignments.Rank(school, row, "ANY", "t1", "t2") == "A/B" &&
            GelAssignments.Rank(school, row, "ANY", "t1", "t3") == null, "Co-teachers need compatible ranks.");
        check(GelAssignments.Rank(new JsonObject(), row, "ANY", "t3") == "A/B", "Gymnasium retains its existing assignment behavior.");
        var rows = new[] { "FR_GEL", "DE_GEL", "REL_GEL", "ETH_GEL" }.Select(id => new JsonObject { ["subject_id"] = id }).ToArray();
        check(GelAssignments.VisibleRows(rows).Length == 4, "Allow either language and either religion course.");
        rows[1]["assigned_hours"] = 1; rows[2]["assigned_hours"] = 2;
        check(GelAssignments.VisibleRows(rows).SequenceEqual([rows[1], rows[2]]), "Alternatives count once.");
        rows[0]["assigned_hours"] = 1;
        check(GelAssignments.VisibleRows(rows).Length == 3, "Do not hide existing conflicts.");
    }

    private static void Projections(Action<bool, string> check)
    {
        var data = Read("""
            {"school_type":"gel","sections":[
                {"id":"science","count":1,"parallel_group_id":"GEL_orientation_id_main","member_section_ids":["C1","C2"],"member_student_numbers":{"C1":[1],"C2":[]}},
                {"id":"econ","count":1,"parallel_group_id":"GEL_orientation_id_main","member_section_ids":["C1","C2"],"member_student_numbers":{"C1":[],"C2":[1]}},
                {"id":"joint","count":2,"parallel_group_id":"GEL_orientation_id_core","member_section_ids":["C1","C2"],"member_student_numbers":{"C1":[1,2],"C2":[]}},
                {"id":"history","count":2,"parallel_group_id":"GEL_orientation_id_general","member_section_ids":["C1","C2"],"member_student_numbers":{"C1":[1,2],"C2":[]}}]}
            """);
        check(ScheduleData.SectionContains(data, "joint", "science") && ScheduleData.SectionContains(data, "history", "science"),
            "Shared core and general education are visible in the participating track.");
        check(!ScheduleData.SectionContains(data, "joint", "econ") && !ScheduleData.SectionContains(data, "joint", "C2"),
            "Do not project by pupil number alone or include sections with zero members.");
        data["sections"]![2]!["member_student_numbers"] = new JsonObject();
        check(!ScheduleData.SectionContains(data, "joint", "science"), "Do not guess missing links.");
        data["school_type"] = "gymnasium";
        check(ScheduleData.SectionContains(data, "history", "C2") && !ScheduleData.SectionContains(data, "history", "science"),
            "Existing Gymnasium projections remain unchanged.");
    }
}
