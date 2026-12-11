using System.Reflection;
using System.Text.Json.Nodes;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.LogicalTree;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Pages;

internal static class TeacherDailyHoursChecks
{
    internal static void Run(Action<bool, string> check)
    {
        const string type = "teacher_daily_hours_target";
        const BindingFlags flags = BindingFlags.NonPublic | BindingFlags.Instance;
        var school = JsonNode.Parse("""
        {"schedule_frame":{"days":["Monday","Tuesday","Friday"],"periods_per_day":7},"teachers":[{"id":"T1","name":"Εκπαιδευτικός"}],"subjects":[],"sections":[],"rooms":[],"teaching_requirements":[]}
        """)!.AsObject();
        var page = new DataCollectionPage(null!, "Περιορισμοί", "constraints", "", []);
        typeof(DataCollectionPage).GetField("_school", flags)!.SetValue(page, school);
        var assembly = typeof(DataCollectionPage).Assembly;
        var catalog = assembly.GetType("SchoolScheduleAI.Views.Pages.ConstraintEntryCatalog")!;
        var entries = (Array)catalog.GetField("Entries", BindingFlags.NonPublic | BindingFlags.Static)!.GetValue(null)!;
        var entry = entries.Cast<object>().Single(e => e.GetType().GetProperty("Type")!.GetValue(e)?.ToString() == type);
        check(entry.GetType().GetProperty("Scope")!.GetValue(entry)?.ToString() == "teacher", "Daily-hours target is a teacher rule.");
        check(((string[])entry.GetType().GetProperty("Fields")!.GetValue(entry)!).SequenceEqual(new[] { "teacher_id", "day", "target_hours" }), "Only the teacher, day, and count are exposed.");
        var build = typeof(DataCollectionPage).GetMethod("BuildConstraintForm", flags)!;
        JsonObject Read() => ((Func<JsonObject>)typeof(DataCollectionPage).GetField("_constraintDraftRead", flags)!.GetValue(page)!)();
        string Describe(JsonObject rule) => (string)typeof(DataCollectionPage).GetMethod("ConstraintRuleDescription", flags)!.Invoke(page, [rule])!;
        var form = (Control)build.Invoke(page, [entry, null, "T1"])!;
        var draft = Read();
        check(draft["teacher_id"]?.ToString() == "T1" && draft["target_hours"]!.GetValue<int>() == 5 && !draft.ContainsKey("day"), "Default is five hours on any one day for the focused teacher.");
        var controls = form.GetLogicalDescendants().OfType<Control>().ToArray();
        var day = controls.OfType<ComboBox>().Single(c => c.Items.OfType<EntityChoice>().Any(x => x.Id == "Tuesday"));
        check(day.Items.OfType<EntityChoice>().First().Name.Contains("Οποιαδήποτε ημέρα"), "Any-day selector must never imply all days.");
        var hours = controls.OfType<NumericUpDown>().Single(c => AutomationProperties.GetName(c) == "Ακριβείς διδακτικές ώρες");
        check(hours.Minimum == 1 && hours.Maximum == 7, "Daily target is bounded to the school day.");
        check(Describe(draft).Contains("τουλάχιστον μία οποιαδήποτε ημέρα"), "Preview describes at least one chosen day.");
        check(controls.OfType<TextBlock>().Any(t => t.Text?.Contains("δηλωμένες ώρες διδασκαλίας σε άλλα σχολεία") == true), "Known external teaching is disclosed.");
        day.SelectedItem = day.Items.OfType<EntityChoice>().Single(c => c.Id == "Tuesday");
        hours.Value = 6;
        draft = Read();
        check(draft["day"]?.ToString() == "Tuesday" && draft["target_hours"]!.GetValue<int>() == 6, "Specific day/count change persists as exact values.");
        check(Describe(draft).Contains("Τρίτη") && Describe(draft).Contains("ακριβώς 6"), "Specific-day preview uses the chosen day and exact count.");
        hours.Value = 5.5m;
        var fractionalEditorDraft = Read();
        hours.Value = null;
        var emptyEditorDraft = Read();
        hours.Value = 6;
        day.SelectedItem = day.Items.OfType<EntityChoice>().First();
        check(!Read().ContainsKey("day"), "Returning to any day removes the specific-day requirement.");
        var soft = new JsonObject { ["id"] = "DAILY", ["scope"] = "teacher", ["constraint_type"] = type,
            ["teacher_id"] = "T1", ["target_hours"] = 6, ["day"] = "Friday", ["is_hard"] = false, ["weight"] = 82, ["is_enabled"] = false };
        var before = soft.ToJsonString();
        build.Invoke(page, [entry, soft, null]);
        check(JsonNode.DeepEquals(soft, Read()) && soft.ToJsonString() == before, "Editing preserves soft/disabled state, exact weight, day and count without mutating source.");
        check(Describe(Read()).Contains("Προτίμηση") && Describe(Read()).Contains("82") && Describe(Read()).Contains("Ανενεργός"), "Summary retains priority and disabled state.");
        var validate = assembly.GetType("SchoolScheduleAI.Views.Pages.ConstraintEntryValidation")!.GetMethod("Validate", BindingFlags.NonPublic | BindingFlags.Static)!;
        bool Rejected(JsonObject rule)
        {
            try { validate.Invoke(null, [school, rule]); return false; }
            catch (TargetInvocationException e) when (e.InnerException is InvalidOperationException) { return true; }
        }
        check(Rejected(fractionalEditorDraft) && Rejected(emptyEditorDraft), "Typed fractional or cleared hours are rejected instead of silently becoming a valid integer.");
        check(!Rejected(soft), "Valid specific-day soft rule passes validation.");
        var any = soft.DeepClone().AsObject(); any.Remove("day"); any["is_hard"] = true;
        check(!Rejected(any), "Valid any-day hard rule passes validation.");
        foreach (var invalid in new JsonNode?[] { null, JsonValue.Create(0), JsonValue.Create(8), JsonValue.Create(5.5), JsonValue.Create("5") })
        {
            var broken = any.DeepClone().AsObject(); broken["target_hours"] = invalid;
            check(Rejected(broken), "Missing, non-integer and out-of-range hours must be rejected.");
        }
        var wrongDay = any.DeepClone().AsObject(); wrongDay["day"] = "Wednesday";
        check(Rejected(wrongDay), "Day outside the school's selected frame is rejected.");
        var wrongTeacher = any.DeepClone().AsObject(); wrongTeacher["teacher_id"] = "DELETED";
        check(Rejected(wrongTeacher), "Deleted teacher is rejected.");
        school["schedule_frame"]!["periods_per_day"] = 4;
        build.Invoke(page, [entry, null, "T1"]);
        check(Read()["target_hours"]!.GetValue<int>() == 4, "Default caps to a shorter school day.");
        build.Invoke(page, [entry, soft, null]);
        check(JsonNode.DeepEquals(soft, Read()) && Rejected(Read()), "A saved value outside a reduced frame remains visible for correction instead of silently clamping.");

        // Construct only the wizard draft; no runtime, store, save or services run.
        school["schedule_frame"]!["periods_per_day"] = 7;
        var wizard = (ConstraintWizardDialog)Activator.CreateInstance(typeof(ConstraintWizardDialog), flags, null,
            [null!, (Func<JsonObject>)(() => school), (Func<Task>)(() => Task.CompletedTask), (Action<string>)(_ => { })], null)!;
        T Field<T>(string name) => (T)typeof(ConstraintWizardDialog).GetField(name, flags)!.GetValue(wizard)!;
        JsonObject WizardRule() => (JsonObject)typeof(ConstraintWizardDialog).GetMethod("BuildConstraint", flags)!.Invoke(wizard, null)!;
        var scenario = Field<ComboBox>("_scenario");
        scenario.SelectedItem = scenario.Items.OfType<EntityChoice>().Single(c => c.Id == "dailyHours");
        var wizardDay = Field<ComboBox>("_day");
        check(wizardDay.Items.OfType<EntityChoice>().First().Name.Contains("Οποιαδήποτε ημέρα"), "Wizard has the same explicit any-day semantics.");
        check(WizardRule()["target_hours"]!.GetValue<int>() == 5 && !WizardRule().ContainsKey("day"), "Wizard creates a five-hour any-day rule.");
        wizardDay.SelectedItem = wizardDay.Items.OfType<EntityChoice>().Single(c => c.Id == "Friday");
        Field<NumericUpDown>("_targetHours").Value = 6;
        Field<CheckBox>("_hard").IsChecked = false;
        Field<NumericUpDown>("_weight").Value = 65;
        check(WizardRule()["day"]?.ToString() == "Friday" && WizardRule()["target_hours"]!.GetValue<int>() == 6 && !WizardRule()["is_hard"]!.GetValue<bool>() && WizardRule()["weight"]!.GetValue<int>() == 65, "Wizard preserves six-hour Friday preference and explicit weight.");
        Field<NumericUpDown>("_targetHours").Value = 5.5m;
        var fractionalWizardDraft = WizardRule();
        Field<NumericUpDown>("_targetHours").Value = null;
        check(Rejected(fractionalWizardDraft) && Rejected(WizardRule()), "Wizard rejects typed fractional or cleared hours without truncation or restoring the default.");
    }
}
