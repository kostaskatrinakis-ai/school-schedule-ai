using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public static class CurriculumTeacherSummary
{
    public static Control Build(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var teacherPicker = new ComboBox { MinWidth = 280 };
        var filterPicker = new ComboBox
        {
            MinWidth = 220,
            ItemsSource = new[] { new EntityChoice("all", "Όλοι"), new EntityChoice("remaining", "Με υπόλοιπο ωρών"), new EntityChoice("overloaded", "Με υπέρβαση ωρών") },
            SelectedIndex = 0
        };
        var list = new StackPanel { Spacing = 10 };
        var metrics = new WrapPanel { Orientation = Orientation.Horizontal };
        var summaryText = Ui.Secondary("");
        var rendering = false;

        IReadOnlyList<TeacherSummary> CurrentSummaries() => TeacherSummaries(school());
        string SelectedTeacherId() => teacherPicker.SelectedItem is EntityChoice choice ? choice.Id : "";
        string SelectedFilter() => filterPicker.SelectedItem is EntityChoice choice ? choice.Id : "all";

        async Task DeleteAssignment(JsonObject assignment)
        {
            var label = $"{Name(school(), "subjects", S(assignment, "subject_id"))} · {Name(school(), "sections", S(assignment, "section_id"))}";
            if (!await services.Dialogs.ConfirmAsync("Διαγραφή ανάθεσης", $"Να διαγραφεί η ανάθεση {label};")) return;
            var current = await services.Store.LoadAsync();
            var rows = new JsonArray();
            var id = S(assignment, "id");
            foreach (var row in Objects(current["teaching_requirements"])) if (S(row, "id") != id) rows.Add(row.DeepClone());
            var result = await services.Engine.ControlAsync("bulk-save-assignments", new JsonObject { ["assignments"] = rows, ["expected_revision"] = current["_native_expected_revision"]?.DeepClone() });
            status(ResultText(result));
            services.Refresh();
            await reload();
            Render();
        }

        async Task EditAssignment(JsonObject assignment)
        {
            var current = await services.Store.LoadAsync();
            var original = Objects(current["teaching_requirements"]).FirstOrDefault(x => S(x, "id") == S(assignment, "id"));
            if (original is null) { await services.Dialogs.ErrorAsync("Η ανάθεση δεν υπάρχει πλέον. Κάνε ανανέωση και δοκίμασε ξανά."); return; }
            var saved = await AssignmentEditorDialog.OpenAsync(services, current, original, status);
            if (!saved) return;
            services.Refresh();
            await reload();
            Render();
        }

        Button MetricButton(string title, string value, IBrush brush, Func<Task> action)
        {
            var button = new Button
            {
                Classes = { "glass" },
                Content = new StackPanel { Spacing = 2, Children = { new TextBlock { Text = value, FontWeight = FontWeight.SemiBold, Foreground = brush }, Ui.Secondary(title) } },
                MinWidth = 150
            };
            button.Click += async (_, _) => await action();
            button.Margin = new Thickness(0, 0, 10, 8);
            return button;
        }

        void Render()
        {
            if (rendering) return;
            rendering = true;
            try
            {
                var summaries = CurrentSummaries();
                var currentTeacher = SelectedTeacherId();
                var choices = new[] { new EntityChoice("", "Όλοι οι καθηγητές") }.Concat(summaries.Select(s => new EntityChoice(s.Id, s.DisplayName))).ToArray();
                teacherPicker.ItemsSource = choices;
                teacherPicker.SelectedItem = choices.FirstOrDefault(x => x.Id == currentTeacher) ?? choices[0];

                var totalAssignedHours = summaries.Sum(s => s.AssignedHours);
                var remainingTeacherCount = summaries.Count(s => s.RemainingHours > 0);
                var overloadedTeacherCount = summaries.Count(s => s.RemainingHours < 0);
                metrics.Children.Clear();
                metrics.Children.Add(MetricButton("Ώρες καθηγητών", totalAssignedHours + "ω", Brushes.DodgerBlue, () => { teacherPicker.SelectedIndex = 0; filterPicker.SelectedIndex = 0; Render(); return Task.CompletedTask; }));
                metrics.Children.Add(MetricButton("Με υπόλοιπο ωρών", remainingTeacherCount.ToString(), remainingTeacherCount == 0 ? Brushes.Green : Brushes.Orange, () => { teacherPicker.SelectedIndex = 0; Select(filterPicker, "remaining"); Render(); return Task.CompletedTask; }));
                metrics.Children.Add(MetricButton("Υπέρβαση ωρών", overloadedTeacherCount.ToString(), overloadedTeacherCount == 0 ? Brushes.Green : Brushes.Red, () => { teacherPicker.SelectedIndex = 0; Select(filterPicker, "overloaded"); Render(); return Task.CompletedTask; }));

                var visible = summaries.AsEnumerable();
                currentTeacher = SelectedTeacherId();
                if (!string.IsNullOrWhiteSpace(currentTeacher)) visible = visible.Where(s => s.Id == currentTeacher);
                else visible = SelectedFilter() switch
                {
                    "remaining" => visible.Where(s => s.RemainingHours > 0),
                    "overloaded" => visible.Where(s => s.RemainingHours < 0),
                    _ => visible
                };
                var rows = visible.ToArray();
                summaryText.Text = $"{rows.Length} από {summaries.Count} καθηγητές · {Objects(school()["teaching_requirements"]).Count()} αναθέσεις";

                list.Children.Clear();
                if (summaries.Count == 0) list.Children.Add(Ui.Secondary("Πρόσθεσε πρώτα καθηγητές."));
                else if (rows.Length == 0) list.Children.Add(Ui.Secondary(SelectedFilter() == "remaining" ? "Δεν υπάρχουν καθηγητές με υπόλοιπο ωρών." : SelectedFilter() == "overloaded" ? "Δεν υπάρχουν καθηγητές με υπέρβαση ωρών." : "Δεν βρέθηκαν καθηγητές."));
                else foreach (var row in rows) list.Children.Add(TeacherGroup(school(), row, EditAssignment, DeleteAssignment));
            }
            finally { rendering = false; }
        }

        teacherPicker.SelectionChanged += (_, _) => { if (!rendering) { Select(filterPicker, "all"); Render(); } };
        filterPicker.SelectionChanged += (_, _) => { if (!rendering) Render(); };
        Render();

        return Ui.Card("Αναθέσεις ανά καθηγητή", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Ελέγχει το σύνολο ανατεθειμένων ωρών ανά εκπαιδευτικό, με συνδιδασκαλία, ελλείποντες κωδικούς εκπαιδευτικών και φίλτρα για υπόλοιπο ή υπέρβαση ωρών."),
                Row(new TextBlock { Text = "Καθηγητής:", VerticalAlignment = VerticalAlignment.Center, FontWeight = FontWeight.SemiBold }, teacherPicker, new TextBlock { Text = "Φίλτρο:", VerticalAlignment = VerticalAlignment.Center, FontWeight = FontWeight.SemiBold }, filterPicker),
                metrics,
                summaryText,
                list
            }
        });
    }

    private static Control TeacherGroup(JsonObject school, TeacherSummary summary, Func<JsonObject, Task> edit, Func<JsonObject, Task> delete)
    {
        var color = summary.MaxWeeklyHours <= 0 || summary.RemainingHours > 0 ? Brushes.Orange : summary.RemainingHours < 0 ? Brushes.Red : Brushes.Green;
        var rows = new StackPanel { Spacing = 6, Margin = new Thickness(28, 0, 0, 0) };
        if (summary.Assignments.Count == 0) rows.Children.Add(Ui.Secondary("Δεν έχει αναθέσεις ακόμη."));
        else foreach (var assignment in summary.Assignments) rows.Children.Add(AssignmentRow(school, assignment, summary.Id, edit, delete));
        return Ui.Card(summary.DisplayName, new StackPanel
        {
            Spacing = 8,
            Children =
            {
                Row(Ui.Secondary(TeacherSubtitle(summary)), Badge($"{summary.Assignments.Count} αναθέσεις", Brushes.Gray), Badge($"{summary.AssignedHours}/{summary.MaxWeeklyHours}ω", color), Badge(RemainingText(summary), color)),
                rows
            }
        });
    }

    private static Control AssignmentRow(JsonObject school, JsonObject assignment, string focusedTeacherId, Func<JsonObject, Task> edit, Func<JsonObject, Task> delete)
    {
        var subject = Name(school, "subjects", S(assignment, "subject_id"));
        var detail = TeacherAssignmentDetail(school, assignment, focusedTeacherId);
        var hours = I(assignment, "hours_per_week");
        var type = S(assignment, "assignment_type", "A/B");
        var row = new DockPanel { LastChildFill = true, Margin = new Thickness(0, 0, 0, 6) };
        var actions = Row(Badge(type, Brushes.DodgerBlue), new TextBlock { Text = hours + " ώρες", VerticalAlignment = VerticalAlignment.Center }, Ui.Button("Επεξεργασία", () => edit(assignment)), Ui.Button("Διαγραφή", () => delete(assignment)));
        DockPanel.SetDock(actions, Dock.Right);
        row.Children.Add(actions);
        row.Children.Add(new StackPanel { Spacing = 2, Children = { new TextBlock { Text = subject, FontWeight = FontWeight.SemiBold }, Ui.Secondary(detail) } });
        return new Border { Classes = { "card" }, Padding = new Thickness(10, 8), Child = row };
    }

    private static IReadOnlyList<TeacherSummary> TeacherSummaries(JsonObject school)
    {
        var knownTeacherIds = Objects(school["teachers"]).Select(t => S(t, "id")).Where(x => x.Length > 0).ToHashSet(StringComparer.Ordinal);
        var missingIds = new HashSet<string>(StringComparer.Ordinal);
        foreach (var req in Objects(school["teaching_requirements"]))
        {
            foreach (var id in new[] { S(req, "teacher_id"), S(req, "co_teacher_id") }.Where(x => x.Length > 0 && !knownTeacherIds.Contains(x))) missingIds.Add(id);
        }
        var summaries = new List<TeacherSummary>();
        foreach (var teacher in Objects(school["teachers"])) summaries.Add(new TeacherSummary(S(teacher, "id"), ScheduleData.Name(school, "teachers", S(teacher, "id")), S(teacher, "specialty"), I(teacher, "max_weekly_hours"), AssignmentsForTeacher(school, S(teacher, "id"))));
        foreach (var id in missingIds.OrderBy(x => x, StringComparer.OrdinalIgnoreCase)) summaries.Add(new TeacherSummary(id, id, "Λείπει από τη λίστα εκπαιδευτικών", 0, AssignmentsForTeacher(school, id)));
        return summaries.OrderByDescending(s => s.Assignments.Count > 0).ThenBy(s => s.DisplayName, StringComparer.OrdinalIgnoreCase).ToArray();
    }

    private static List<JsonObject> AssignmentsForTeacher(JsonObject school, string teacherId) => Objects(school["teaching_requirements"])
        .Where(r => RequirementApplies(r, teacherId))
        .OrderBy(r => Name(school, "sections", S(r, "section_id")), StringComparer.OrdinalIgnoreCase)
        .ThenBy(r => Name(school, "subjects", S(r, "subject_id")), StringComparer.OrdinalIgnoreCase)
        .Select(r => r.DeepClone().AsObject())
        .ToList();

    private static bool RequirementApplies(JsonObject req, string teacherId) => S(req, "teacher_id") == teacherId || S(req, "co_teacher_id") == teacherId;
    private static string TeacherSubtitle(TeacherSummary summary) => string.IsNullOrWhiteSpace(summary.Specialty) ? $"Ωράριο {summary.MaxWeeklyHours}ω" : $"{summary.Specialty} · Ωράριο {summary.MaxWeeklyHours}ω";
    private static string RemainingText(TeacherSummary summary) => summary.RemainingHours > 0 ? $"Ακόμα {summary.RemainingHours}ω" : summary.RemainingHours < 0 ? $"Υπέρβαση {Math.Abs(summary.RemainingHours)}ω" : "Πλήρες";

    private static string TeacherAssignmentDetail(JsonObject school, JsonObject req, string focusedTeacherId)
    {
        var parts = new List<string> { "Τμήμα " + Name(school, "sections", S(req, "section_id")) };
        var coTeacher = S(req, "co_teacher_id");
        if (!string.IsNullOrWhiteSpace(coTeacher))
        {
            var other = S(req, "teacher_id") == focusedTeacherId ? coTeacher : S(req, "teacher_id");
            parts.Add("Συνδιδασκαλία με " + Name(school, "teachers", other));
        }
        return string.Join(" · ", parts);
    }

    private static Border Badge(string text, IBrush brush) => new() { Padding = new Thickness(8, 3), CornerRadius = new CornerRadius(12), BorderBrush = brush, BorderThickness = new Thickness(1), Child = new TextBlock { Text = text, Foreground = brush } };
    private static WrapPanel Row(params Control[] controls) { var row = new WrapPanel { Orientation = Orientation.Horizontal }; foreach (var c in controls) { Ui.Detach(c); c.Margin = new Thickness(0, 0, 8, 6); row.Children.Add(c); } return row; }
    private static void Select(ComboBox combo, string id) { foreach (var item in combo.ItemsSource?.Cast<object>() ?? []) if (item is EntityChoice c && c.Id == id) { combo.SelectedItem = item; return; } }
    private static IEnumerable<JsonObject> Objects(JsonNode? node) => node is JsonArray array ? array.OfType<JsonObject>() : [];
    private static string Name(JsonObject school, string collection, string id) => ScheduleData.Name(school, collection, id);
    private static string S(JsonNode? node, string key, string fallback = "") => ScheduleData.S(node, key, fallback);
    private static int I(JsonNode? node, string key, int fallback = 0) => ScheduleData.I(node, key, fallback);
    private static string ResultText(JsonObject result) => S(result, "status", "ok") == "ok" ? string.Join(" ", (result["applied"] as JsonArray ?? []).Select(x => x?.ToString())) : string.Join(" ", (result["errors"] as JsonArray ?? []).Select(x => x?.ToString()));

    private sealed record TeacherSummary(string Id, string DisplayName, string Specialty, int MaxWeeklyHours, List<JsonObject> Assignments)
    {
        public int AssignedHours => Assignments.Sum(x => I(x, "hours_per_week"));
        public int RemainingHours => MaxWeeklyHours - AssignedHours;
    }
}

internal sealed class AssignmentEditorDialog : Window
{
    private readonly AppServices _services;
    private readonly JsonObject _original;
    private readonly Action<string> _status;
    private readonly ComboBox _teacher = new() { MinWidth = 230 };
    private readonly ComboBox _subject = new() { MinWidth = 230 };
    private readonly ComboBox _section = new() { MinWidth = 230 };
    private readonly ComboBox _type = new() { ItemsSource = new[] { "A/B", "A", "B", "C" }, MinWidth = 120 };
    private readonly NumericUpDown _hours = new() { Minimum = 1, Maximum = 40, Width = 100 };
    private readonly CheckBox _coTeaching = new() { Content = "Συνδιδασκαλία" };
    private readonly ComboBox _coTeacher = new() { MinWidth = 230 };
    private readonly ComboBox _room = new() { MinWidth = 230 };
    private readonly TextBlock _message = Ui.Secondary("");
    private bool _savedSuccessfully;
    private bool _allowClose;
    private bool _saving;

    private AssignmentEditorDialog(AppServices services, JsonObject school, JsonObject original, Action<string> status)
    {
        _services = services;
        _original = original.DeepClone().AsObject();
        _status = status;
        Title = "Επεξεργασία ανάθεσης";
        Width = 760;
        Height = 500;
        MinWidth = 560;
        MinHeight = 420;
        CanResize = true;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        _teacher.ItemsSource = ChoicesWithCurrent(school, "teachers", S(original, "teacher_id")); Select(_teacher, S(original, "teacher_id"));
        _subject.ItemsSource = ChoicesWithCurrent(school, "subjects", S(original, "subject_id")); Select(_subject, S(original, "subject_id"));
        _section.ItemsSource = ChoicesWithCurrent(school, "sections", S(original, "section_id")); Select(_section, S(original, "section_id"));
        _coTeacher.ItemsSource = new[] { new EntityChoice("", "Χωρίς συνδιδάσκοντα") }.Concat(ChoicesWithCurrent(school, "teachers", S(original, "co_teacher_id"))).ToArray(); Select(_coTeacher, S(original, "co_teacher_id"));
        _room.ItemsSource = new[] { new EntityChoice("", "Χωρίς αίθουσα") }.Concat(ChoicesWithCurrent(school, "rooms", S(original, "room_id"))).ToArray(); Select(_room, S(original, "room_id"));
        _hours.Value = I(original, "hours_per_week", 1);
        _type.SelectedItem = new[] { "A/B", "A", "B", "C" }.Contains(S(original, "assignment_type", "A/B")) ? S(original, "assignment_type", "A/B") : "A/B";
        _coTeaching.IsChecked = S(original, "is_co_teaching") == "True" || S(original, "is_co_teaching") == "true";
        var save = Ui.Button("Αποθήκευση", SaveAsync);
        var cancel = Ui.Button("Ακύρωση", async () => { Close(); await Task.CompletedTask; });
        Closing += async (_, e) =>
        {
            if (_savedSuccessfully || _allowClose) return;
            if (_saving) { e.Cancel = true; return; }
            if (!HasChanges()) return;
            e.Cancel = true;
            if (await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να κλείσει η φόρμα χωρίς αποθήκευση;")) { _allowClose = true; Close(); }
        };
        Content = Ui.Scroller(new StackPanel
        {
            Margin = new Thickness(24), Spacing = 12,
            Children =
            {
                new TextBlock { Text = "Επεξεργασία ανάθεσης", Classes = { "heading" } },
                Row(Field("Εκπαιδευτικός", _teacher), Field("Μάθημα", _subject), Field("Τμήμα", _section)),
                Row(Field("Ώρες", _hours), Field("Τύπος", _type), _coTeaching),
                Row(Field("Συνδιδάσκων", _coTeacher), Field("Αίθουσα", _room)),
                _message,
                Row(save, cancel)
            }
        });
    }

    public static async Task<bool> OpenAsync(AppServices services, JsonObject school, JsonObject original, Action<string> status)
    {
        var dialog = new AssignmentEditorDialog(services, school, original, status);
        await dialog.ShowFittedDialogAsync(services.Dialogs.Owner!);
        return dialog._savedSuccessfully;
    }

    private async Task SaveAsync()
    {
        if (_saving) return;
        try
        {
            Validate();
            var changes = BuildChanges();
            if (changes.Count == 0) { _allowClose = true; Close(); return; }
            _saving = true;
            _message.Text = "Αποθήκευση αλλαγών…";
            var result = await _services.Engine.ControlAsync("edit-record", new JsonObject { ["kind"] = "teaching_requirements", ["original"] = _original.DeepClone(), ["changes"] = changes });
            if (S(result, "status") != "ok") { _message.Text = ResultText(result); return; }
            _status(ResultText(result));
            _savedSuccessfully = true;
            Close();
        }
        catch (Exception ex) { _message.Text = ex.Message; }
        finally { _saving = false; }
    }

    private void Validate()
    {
        if (string.IsNullOrWhiteSpace(SelectedId(_teacher))) throw new InvalidOperationException("Επίλεξε εκπαιδευτικό.");
        if (string.IsNullOrWhiteSpace(SelectedId(_subject))) throw new InvalidOperationException("Επίλεξε μάθημα.");
        if (string.IsNullOrWhiteSpace(SelectedId(_section))) throw new InvalidOperationException("Επίλεξε τμήμα.");
        if ((int)(_hours.Value ?? 0) < 1) throw new InvalidOperationException("Οι ώρες πρέπει να είναι τουλάχιστον 1.");
        var coTeacher = SelectedId(_coTeacher);
        if (_coTeaching.IsChecked == true && string.IsNullOrWhiteSpace(coTeacher)) throw new InvalidOperationException("Επίλεξε συνδιδάσκοντα ή απενεργοποίησε τη συνδιδασκαλία.");
        if (!string.IsNullOrWhiteSpace(coTeacher) && coTeacher == SelectedId(_teacher)) throw new InvalidOperationException("Ο συνδιδάσκων πρέπει να είναι διαφορετικός από τον κύριο εκπαιδευτικό.");
    }

    private bool HasChanges() => BuildChanges().Count > 0;

    private JsonObject BuildChanges()
    {
        var coTeacherId = SelectedId(_coTeacher);
        var roomId = SelectedId(_room);
        var next = new JsonObject
        {
            ["teacher_id"] = SelectedId(_teacher),
            ["subject_id"] = SelectedId(_subject),
            ["section_id"] = SelectedId(_section),
            ["hours_per_week"] = (int)(_hours.Value ?? 1),
            ["assignment_type"] = _type.SelectedItem?.ToString() ?? "A/B",
            ["is_co_teaching"] = _coTeaching.IsChecked == true
        };
        next["co_teacher_id"] = string.IsNullOrWhiteSpace(coTeacherId) ? null : JsonValue.Create(coTeacherId);
        next["room_id"] = string.IsNullOrWhiteSpace(roomId) ? null : JsonValue.Create(roomId);
        var changes = new JsonObject();
        foreach (var pair in next)
        {
            var current = _original[pair.Key];
            if (!JsonNode.DeepEquals(current, pair.Value)) changes[pair.Key] = pair.Value?.DeepClone();
        }
        return changes;
    }

    private static EntityChoice[] ChoicesWithCurrent(JsonObject school, string collection, string currentId)
    {
        var choices = ScheduleData.Choices(school, collection).ToList();
        if (!string.IsNullOrWhiteSpace(currentId) && choices.All(x => x.Id != currentId)) choices.Insert(0, new EntityChoice(currentId, SchoolDisplayNames.Missing(collection)));
        return choices.ToArray();
    }
    private static StackPanel Field(string label, Control input) { Ui.Detach(input); return new() { Spacing = 4, Children = { new TextBlock { Text = label }, input } }; }
    private static WrapPanel Row(params Control[] controls) { var row = new WrapPanel { Orientation = Orientation.Horizontal }; foreach (var c in controls) { Ui.Detach(c); c.Margin = new Thickness(0, 0, 10, 8); row.Children.Add(c); } return row; }
    private static void Select(ComboBox combo, string id) { foreach (var item in combo.ItemsSource?.Cast<object>() ?? []) if (item is EntityChoice choice && choice.Id == id) { combo.SelectedItem = item; return; } combo.SelectedIndex = 0; }
    private static string SelectedId(ComboBox combo) => combo.SelectedItem is EntityChoice choice ? choice.Id : combo.SelectedItem?.ToString() ?? "";
    private static string ResultText(JsonObject result) => S(result, "status", "ok") == "ok" ? string.Join(" ", (result["applied"] as JsonArray ?? []).Select(x => x?.ToString())) : string.Join(" ", (result["errors"] as JsonArray ?? []).Select(x => x?.ToString()));
    private static string S(JsonNode? node, string key, string fallback = "") => ScheduleData.S(node, key, fallback);
    private static int I(JsonNode? node, string key, int fallback = 0) => ScheduleData.I(node, key, fallback);
}
