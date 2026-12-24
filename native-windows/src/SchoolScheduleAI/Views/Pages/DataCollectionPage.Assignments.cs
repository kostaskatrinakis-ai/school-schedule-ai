using System.Text.Json.Nodes;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private readonly ContentControl _assignmentsContent = new();
    private string _assignmentMode = "section";
    private string _workingSection = "";
    private int _coverageVersion;
    private Control BuildNativeAssignments() => Ui.Scroller(new StackPanel { Spacing = 22, Children = {
        NativeLayout.Intro("Αναθέσεις", "Ποιος διδάσκει τι, σε ποιο τμήμα και πόσες ώρες — η βάση για τη δημιουργία προγράμματος."),
        Ui.Card("Αναθέσεις Μαθημάτων",new StackPanel{Spacing=14,Children={RecordTransferBar("teaching_requirements","αναθέσεων"),new Separator(),_assignmentsContent}}, CollectionExcelMenu("teaching_requirements"), collapsible: true),_status } });

    private async Task RenderNativeAssignmentsAsync()
    {
        ++_coverageVersion;
        if (!ScheduleData.Choices(_school, "sections").Any()) { _assignmentsContent.Content = NativeLayout.Empty("Πρόσθεσε πρώτα τμήματα", "Οι αναθέσεις γίνονται ανά τμήμα. Δημιούργησε τμήματα στη σελίδα «Τμήματα & Δομή»."); return; }
        var gel = ScheduleData.IsGel(_school);
        if (!gel && _assignmentMode == "group") _assignmentMode = "section";
        (string, string)[] options = gel
            ? [("section", "Ανά τμήμα"), ("group", "Ανά ομάδα ΓΕΛ"), ("teacher", "Ανά καθηγητή")]
            : [("section", "Ανά τμήμα"), ("teacher", "Ανά καθηγητή")];
        var modes = NativeLayout.Segments(options, _assignmentMode, async mode => { _assignmentMode = mode; await RenderNativeAssignmentsAsync(); });
        var body = new StackPanel { Spacing = 14, Children = { NativeLayout.Row(Ui.Secondary("Προβολή:"), modes) } };
        _assignmentsContent.Content = body;
        if (_assignmentMode == "teacher") { body.Children.Add(CurriculumTeacherSummary.Build(_services, () => _school, LoadAsync, text => _status.Text = text)); return; }
        var choices = ScheduleData.Choices(_school, "sections");
        var byGroup = _assignmentMode == "group";
        if (gel)
        {
            var groups = ScheduleData.Objects(_school["sections"]).Where(s => ScheduleData.B(s, "is_teaching_group"))
                .Select(s => ScheduleData.S(s, "id")).ToHashSet();
            choices = choices.Where(c => groups.Contains(c.Id) == byGroup).ToArray();
            body.Children.Add(Ui.Secondary(byGroup
                ? "Ανάθεσε τα μαθήματα κάθε ομάδας χωριστά. Στη Γ΄ έλεγξε και τις ομάδες γενικής παιδείας και κοινής διδασκαλίας."
                : "Ο στόχος αφορά κάθε μαθητή μαζί με τις ομάδες του. Επίλεξε μία ξένη γλώσσα και ένα από τα Θρησκευτικά ή την Ηθική όπου προβλέπονται. Για διαφορετικές επιλογές στο ίδιο τμήμα όρισε ομάδες."));
            body.Children.Add(Ui.Button("Τμήματα και ομάδες ΓΕΛ", () => _services.RequestNavigationAsync("sections")));
            if (choices.Length == 0)
            {
                body.Children.Add(NativeLayout.Empty("Δεν υπάρχουν ακόμη ομάδες", "Άνοιξε «Τμήματα και ομάδες ΓΕΛ» και επίλεξε «Διαχείριση ομάδων ΓΕΛ»."));
                return;
            }
        }
        var section = new ComboBox { ItemsSource = choices, Width = byGroup ? 390 : 280 };
        SelectChoice(section, _workingSection); _workingSection = (section.SelectedItem as EntityChoice)?.Id ?? "";
        var statistics = new ContentControl(); var form = new ContentControl(); var table = new ContentControl(); var editing = new ContentControl();
        body.Children.Add(NativeLayout.Row(NativeField(byGroup ? "Ομάδα ΓΕΛ" : "Τμήμα", section), statistics)); body.Children.Add(form); body.Children.Add(editing); body.Children.Add(new Separator()); body.Children.Add(table);
        section.SelectionChanged += async (_, _) => { _workingSection = (section.SelectedItem as EntityChoice)?.Id ?? ""; await LoadCoverage(); };
        await LoadCoverage();
        async Task LoadCoverage()
        {
            var version = ++_coverageVersion;
            var sectionId = _workingSection;
            form.Content = table.Content = statistics.Content = editing.Content = null;
            var coverage = await _services.Engine.ControlAsync("curriculum-coverage", new() { ["section_id"] = sectionId });
            if (version != _coverageVersion) return;
            if (coverage["status"]?.ToString() == "error")
            {
                form.Content = Ui.Secondary(WorkspacePage.ResultMessage(coverage));
                return;
            }
            var rows = (coverage["rows"] as JsonArray ?? []).OfType<JsonObject>().ToArray();
            if (gel && !byGroup) rows = GelAssignments.VisibleRows(rows);
            statistics.Content = NativeLayout.Stats(("Στόχος", coverage["summary"]?["total_target_hours"]?.ToString() ?? rows.Sum(r => Int(r["target_hours"])).ToString()), ("Ανατεθειμένες", coverage["summary"]?["assigned_hours"]?.ToString() ?? rows.Sum(r => Int(r["assigned_hours"])).ToString()));
            var assignable = rows.Where(r => !gel || Int(r["remaining_hours"]) > 0).ToArray();
            var subject = new ComboBox { Width = gel ? 350 : 240, ItemsSource = new[] { new EntityChoice("", gel && assignable.Length == 0 ? "Δεν απομένουν ώρες εδώ" : "1. Διάλεξε μάθημα") }.Concat(assignable.Select(r => new EntityChoice(Text(r["subject_id"]), Text(r["subject_name"]) + $" · {Int(r["remaining_hours"])}ω υπόλοιπο"))).ToArray(), SelectedIndex = 0 };
            var type = new ComboBox { Width = 160, ItemsSource = new[] { new EntityChoice("A", "Α΄ ανάθεση"), new EntityChoice("B", "Β΄ ανάθεση"), new EntityChoice("C", "Γ΄ ανάθεση"), new EntityChoice("ANY", "Όλες") }, SelectedIndex = 0 };
            var teacher = new ComboBox { Width = 240 }; var coTeacher = new ComboBox { Width = 240 };
            var hours = new NumericUpDown { Minimum = 1, Maximum = 40, Value = 2, Width = 100 };
            Avalonia.Automation.AutomationProperties.SetAutomationId(subject, "assignment-subject");
            Avalonia.Automation.AutomationProperties.SetAutomationId(type, "assignment-type");
            Avalonia.Automation.AutomationProperties.SetAutomationId(teacher, "assignment-teacher");
            Avalonia.Automation.AutomationProperties.SetName(subject, "Μάθημα"); Avalonia.Automation.AutomationProperties.SetName(type, "Τύπος ανάθεσης"); Avalonia.Automation.AutomationProperties.SetName(teacher, "Εκπαιδευτικός");
            var co = new CheckBox { Content = "Συνδιδασκαλία" }; var hint = Ui.Secondary("");
            JsonObject? Row() => rows.FirstOrDefault(r => Text(r["subject_id"]) == (subject.SelectedItem as EntityChoice)?.Id);
            string? Rank(string? second = null) => GelAssignments.Rank(_school, Row(),
                (type.SelectedItem as EntityChoice)?.Id ?? "A", (teacher.SelectedItem as EntityChoice)?.Id, second);
            var add = Ui.Button("Προσθήκη", async () =>
            {
                var rank = Rank(co.IsChecked == true ? (coTeacher.SelectedItem as EntityChoice)?.Id : null);
                if (rank == null || version != _coverageVersion) return;
                var row = Row(); var groups = (row?["blocking_group_ids"] as JsonArray ?? []).Select(x => x!.ToString()).ToArray();
                var assignment = new JsonObject { ["section_id"] = groups.Length == 1 ? groups[0] : sectionId,
                    ["subject_id"] = (subject.SelectedItem as EntityChoice)?.Id, ["teacher_id"] = (teacher.SelectedItem as EntityChoice)?.Id,
                    ["hours_per_week"] = (int)(hours.Value ?? 1), ["assignment_type"] = rank,
                    ["is_co_teaching"] = co.IsChecked == true, ["co_teacher_id"] = co.IsChecked == true ? (coTeacher.SelectedItem as EntityChoice)?.Id : null };
                EnsureNativeSaved(await _services.Engine.ControlAsync("apply-intent", new() { ["assistant_text"] = "Προσθήκη ανάθεσης από φόρμα", ["needs_clarification"] = false, ["actions"] = new JsonArray(new JsonObject { ["action_type"] = "create_assignment", ["assignment"] = assignment }) }));
                _services.Refresh(); await LoadAsync();
            }); add.Classes.Add("primary");
            void CoTeachers()
            {
                var candidates = gel ? ScheduleData.Choices(_school, "teachers") : teacher.ItemsSource?.Cast<EntityChoice>() ?? [];
                coTeacher.ItemsSource = candidates.Where(c => c.Id.Length > 0 && c.Id != (teacher.SelectedItem as EntityChoice)?.Id && Rank(c.Id) != null).ToArray(); coTeacher.SelectedIndex = 0;
                coTeacher.IsVisible = co.IsChecked == true;
                var selected = Row(); var groups = selected?["blocking_group_ids"] as JsonArray;
                add.IsEnabled = selected is not null && (teacher.SelectedItem as EntityChoice)?.Id.Length > 0 && (groups?.Count ?? 0) <= 1 && (co.IsChecked != true || coTeacher.SelectedItem is EntityChoice) && Rank() != null;
                co.IsEnabled = selected is not null && (teacher.SelectedItem as EntityChoice)?.Id.Length > 0;
            }
            void Teachers()
            {
                var row = Row(); var eligibility = row?["eligible_teacher_ids_by_type"]?[(type.SelectedItem as EntityChoice)?.Id ?? "A"] as JsonArray;
                var allowed = eligibility?.Select(x => x!.ToString()).ToHashSet();
                if (gel) allowed ??= [];
                teacher.ItemsSource = new[] { new EntityChoice("", "3. Διάλεξε καθηγητή") }.Concat(ScheduleData.Choices(_school, "teachers").Where(t => allowed is null || allowed.Contains(t.Id))).ToArray(); teacher.SelectedIndex = 0;
                type.IsEnabled = row is not null; teacher.IsEnabled = row is not null; CoTeachers();
                hint.Text = row is null ? "Διάλεξε μάθημα για να δεις τους κατάλληλους καθηγητές." : $"Στόχος {Int(row["target_hours"])}ω · Ανατεθειμένες {Int(row["assigned_hours"])}ω · Υπόλοιπο {Int(row["remaining_hours"])}ω";
                if (row?["blocking_group_names"] is JsonArray { Count: > 0 } names) hint.Text += " · Ομάδα διδασκαλίας: " + string.Join(", ", names.Select(x => x!.ToString()));
                else if (allowed?.Count == 0) hint.Text += " · Κανένας καθηγητής δεν έχει αυτό το μάθημα στον επιλεγμένο τύπο ανάθεσης.";
            }
            subject.SelectionChanged += (_, _) =>
            {
                var remaining = Math.Max(1, Int(Row()?["remaining_hours"]));
                if (gel) hours.Maximum = remaining;
                hours.Value = remaining;
                Teachers();
            };
            type.SelectionChanged += (_, _) => Teachers(); teacher.SelectionChanged += (_, _) => CoTeachers(); co.IsCheckedChanged += (_, _) => CoTeachers(); Teachers();
            form.Content = new StackPanel { Spacing = 10, Children = { NativeLayout.Row(subject, type, teacher, NativeField("Ώρες", hours), add), NativeLayout.Row(co, coTeacher), hint } };
            var assignments = _items.OfType<JsonObject>().Where(r => Text(r["section_id"]) == _workingSection || rows.Any(c => (c["blocking_group_ids"] as JsonArray ?? []).Any(id => id?.ToString() == Text(r["section_id"])) && Text(c["subject_id"]) == Text(r["subject_id"]))).ToArray();
            Control AssignmentActions(JsonObject row)
            {
                var panel = new StackPanel { Spacing = 4 };
                foreach (var item in assignments.Where(a => Text(a["subject_id"]) == Text(row["subject_id"]))) panel.Children.Add(NativeLayout.Row(
                    Ui.Button("Διόρθωση", () => { editing.Content = InlineRecordEditor(item); return Task.CompletedTask; }),
                    Ui.Button("Αφαίρεση", async () => { if (!await _services.Dialogs.ConfirmAsync("Αφαίρεση ανάθεσης", "Να αφαιρεθεί η ανάθεση;")) return; _items.Remove(item); await SaveAsync(); })));
                return panel;
            }
            table.Content = rows.Length == 0 ? NativeLayout.Empty("Δεν υπάρχουν αναθέσεις ακόμη", "Διάλεξε μάθημα και καθηγητή παραπάνω ή εισήγαγε αναθέσεις από Excel.", "curriculum") : NativeLayout.Table(rows,
                ("Μάθημα", 2, r => NativeLayout.Cell(Text(r["subject_name"]))), ("Ώρες", 1, r => NativeLayout.Cell($"{Int(r["assigned_hours"])}/{Int(r["target_hours"])}ω")),
                ("Αναθέσεις", 3, r => NativeLayout.Cell(string.Join("\n", assignments.Where(a => Text(a["subject_id"]) == Text(r["subject_id"])).Select(a => $"{EntityName("teachers", Text(a["teacher_id"]))} · {Int(a["hours_per_week"])}ω · {EntityName("sections", Text(a["section_id"]))}")))),
                ("Κατάσταση", 1.5, r => NativeLayout.Cell(Text(r["status"]))), ("Ενέργειες", 2, AssignmentActions));
        }
    }

    private Func<bool>? _recordDraftDirty;
    private Control InlineRecordEditor(JsonObject original)
    {
        var panel = new StackPanel { Spacing = 10 }; var editors = new Dictionary<string, Control>();
        panel.Children.Add(new TextBlock { Text = "Διόρθωση εγγραφής", FontWeight = FontWeight.SemiBold });
        var fields = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var field in Fields.Where(f => f != "id")) { var editor = EditorFor(field, original[field]); editor.MinWidth = 180; editor.MaxWidth = 300; editors[field] = editor; fields.Children.Add(NativeField(Label(field), editor)); }
        panel.Children.Add(fields);
        if (_jsonKey == "constraints")
        {
            panel.Children.Add(Ui.Button("Επεξεργασία ρόλων διεύθυνσης", () => _services.RequestNavigationAsync("sections")));
            if (editors.GetValueOrDefault("time_slots") is TextBox slots)
                panel.Children.Add(Ui.Button("Καθαρισμός επιλογής ωρών", () => { slots.Text = ""; return Task.CompletedTask; }));
            if (editors.GetValueOrDefault("periods") is TextBox periods)
                panel.Children.Add(Ui.Button("Αφαίρεση ωρών εκτός ωραρίου", () =>
                {
                    var maximum = ScheduleData.I(_school["schedule_frame"] as JsonObject ?? new(), "periods_per_day", 7);
                    periods.Text = string.Join(", ", (periods.Text ?? "").Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries).Where(value => int.TryParse(value, out var period) && period >= 1 && period <= maximum));
                    if (editors.GetValueOrDefault("period") is NumericUpDown single && (single.Value < 1 || single.Value > maximum)) single.Value = null;
                    return Task.CompletedTask;
                }));
        }
        var originalSnapshot = ReadEditors(editors, original).ToJsonString();
        _recordDraftDirty = () => ReadEditors(editors, original).ToJsonString() != originalSnapshot;
        panel.Children.Add(NativeLayout.Row(Ui.Button("Αποθήκευση αλλαγών", async () => { EnsureNativeSaved(await _services.Engine.ControlAsync("edit-record", new() { ["kind"] = _jsonKey, ["original"] = original.DeepClone(), ["changes"] = ReadEditors(editors, original) })); _services.Refresh(); await LoadAsync(); }), Ui.Button("Ακύρωση", async () => await LoadAsync())));
        return Ui.Card("Επεξεργασία", panel);
    }
}
