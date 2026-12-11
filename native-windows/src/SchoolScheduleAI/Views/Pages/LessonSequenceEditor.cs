using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

internal sealed class LessonSequenceEditor : StackPanel
{
    private readonly JsonObject _school;
    private readonly JsonObject _original;
    private readonly ComboBox _section = new() { HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly ComboBox _day = new() { MinWidth = 190 };
    private readonly ComboBox _start = new() { MinWidth = 190 };
    private readonly StackPanel _rows = new() { Spacing = 10 };
    private readonly List<string> _ids = [];
    private readonly List<TextBlock> _rowLabels = [];
    private readonly Button _add;
    private readonly TextBlock _preview = Ui.Secondary("");
    private readonly TextBlock _guidance = Ui.Secondary("");
    private readonly CheckBox _hard = new() { Content = "Να τηρείται υποχρεωτικά" };
    private readonly CheckBox _enabled = new() { Content = "Ενεργός κανόνας" };
    private readonly NumericUpDown _weight = new() { Minimum = 1, Maximum = 100, Increment = 1, FormatString = "0", Width = 100 };
    private bool _refreshing;

    internal LessonSequenceEditor(JsonObject school, JsonObject? existing = null)
    {
        _school = school;
        _original = existing?.DeepClone().AsObject() ?? new JsonObject {
            ["id"] = "CTR_" + Guid.NewGuid().ToString("N")[..10].ToUpperInvariant(),
            ["scope"] = "section", ["constraint_type"] = LessonSequenceData.Type,
            ["is_hard"] = true, ["is_enabled"] = true, ["weight"] = 10
        };
        Spacing = 14;
        _hard.IsChecked = !_original.ContainsKey("is_hard") || ScheduleData.B(_original, "is_hard");
        _enabled.IsChecked = !_original.ContainsKey("is_enabled") || ScheduleData.B(_original, "is_enabled");
        _weight.Value = ScheduleData.I(_original, "weight", 10);
        var sections = new[] { new EntityChoice("", "Επίλεξε τμήμα") }.Concat(ScheduleData.Choices(school, "sections")).ToList();
        var sectionId = ScheduleData.S(_original, "section_id");
        if (!sections.Any(c => c.Id == sectionId)) sections.Add(new(sectionId, "Τμήμα που δεν υπάρχει πλέον"));
        _section.ItemsSource = sections;
        _section.SelectedItem = sections.First(c => c.Id == sectionId);
        var selectedDay = ScheduleData.S(_original, "day");
        var days = new[] { new EntityChoice("", "Οποιαδήποτε ημέρα") }.Concat(ScheduleData.Days(school)
            .Concat(selectedDay.Length > 0 ? [selectedDay] : []).Distinct().Select(d => new EntityChoice(d, ScheduleData.DayLabel(d)))).ToArray();
        _day.ItemsSource = days; _day.SelectedItem = days.First(c => c.Id == selectedDay);
        _ids.AddRange(existing is null ? ["", ""] : LessonSequenceData.Ids(_original));
        _add = Ui.Button("+ Προσθήκη μαθήματος", () => { _ids.Add(""); RenderRows(); RefreshStartChoices(); RefreshPreview(); return Task.CompletedTask; });
        SetIdentity(_section, "sequence-section", "Τμήμα για μαθήματα στη σειρά");
        SetIdentity(_day, "sequence-day", "Ημέρα της σειράς μαθημάτων");
        SetIdentity(_start, "sequence-start", "Ώρα έναρξης της σειράς μαθημάτων");
        SetIdentity(_add, "sequence-add", "Προσθήκη μαθήματος στη σειρά");
        SetIdentity(_preview, "sequence-preview", "Προεπισκόπηση σειράς μαθημάτων");
        Children.Add(Ui.Secondary("Διάλεξε τμήμα και βάλε τα μαθήματα με τη σειρά που θέλεις. Θα γίνουν μία φορά την εβδομάδα, το ένα αμέσως μετά το άλλο."));
        Children.Add(Field("1. Σε ποιο τμήμα;", _section));
        Children.Add(new TextBlock { Text = "2. Ποια μαθήματα, με ποια σειρά;", FontWeight = Avalonia.Media.FontWeight.SemiBold });
        Children.Add(_guidance); Children.Add(_rows); Children.Add(_add);
        Children.Add(new TextBlock { Text = "3. Πότε; (προαιρετικά)", FontWeight = Avalonia.Media.FontWeight.SemiBold });
        Children.Add(NativeLayout.Row(Field("Ημέρα", _day), Field("Πρώτη ώρα της σειράς", _start)));
        Children.Add(Ui.Secondary("Αν αφήσεις «Οποιαδήποτε», το πρόγραμμα επιλέγει μία ημέρα και ώρα όπου χωρά ολόκληρη η σειρά."));
        Children.Add(_hard);
        Children.Add(new Expander { Header = "Προτεραιότητα και ενεργοποίηση", IsExpanded = false, Content = NativeLayout.Row(Field("Βάρος προτίμησης (1–100)", _weight), _enabled) });
        Children.Add(Ui.Card("Η σειρά που θα αποθηκευτεί", _preview));
        RefreshStartChoices(ScheduleData.S(_original, "period")); RenderRows(); RefreshPreview();
        _section.SelectionChanged += (_, _) =>
        {
            _ids.Clear(); _ids.AddRange(["", ""]); RenderRows(); RefreshStartChoices(); RefreshPreview();
        };
        _day.SelectionChanged += (_, _) => RefreshPreview();
        _start.SelectionChanged += (_, _) => { if (!_refreshing) { RefreshRowLabels(); RefreshPreview(); } };
        _hard.IsCheckedChanged += (_, _) => RefreshPreview();
        _enabled.IsCheckedChanged += (_, _) => RefreshPreview();
        _weight.ValueChanged += (_, _) => RefreshPreview();
    }

    internal JsonObject Read()
    {
        var rule = _original.DeepClone().AsObject();
        rule["section_id"] = Selected(_section);
        rule["sequence_requirement_ids"] = new JsonArray(_ids.Select(id => (JsonNode?)JsonValue.Create(id)).ToArray());
        rule["is_hard"] = _hard.IsChecked == true; rule["is_enabled"] = _enabled.IsChecked == true;
        rule["weight"] = (int)(_weight.Value ?? 10);
        void Optional(string key, JsonNode? value)
        {
            if (value is not null || rule.ContainsKey(key)) rule[key] = value;
            else rule.Remove(key);
        }
        Optional("day", Selected(_day).Length > 0 ? JsonValue.Create(Selected(_day)) : null);
        Optional("period", int.TryParse(Selected(_start), out var start) ? JsonValue.Create(start) : null);
        return rule;
    }

    private void RenderRows()
    {
        _rows.Children.Clear(); _rowLabels.Clear();
        var choices = LessonSequenceData.Choices(_school, Selected(_section));
        _guidance.Text = Selected(_section).Length == 0 ? "Επίλεξε πρώτα τμήμα για να εμφανιστούν τα μαθήματά του." : choices.Length == 0
            ? "Το τμήμα δεν έχει αναθέσεις μαθημάτων. Πρόσθεσέ τες στην οθόνη Αναθέσεις και επέστρεψε εδώ."
            : "Εμφανίζονται τα μαθήματα των αναθέσεων του τμήματος και των ομάδων του. Μπορείς να επαναλάβεις ένα μάθημα έως τις ανατεθειμένες εβδομαδιαίες ώρες του.";
        for (var index = 0; index < _ids.Count; index++)
        {
            var position = index;
            var available = new[] { new EntityChoice("", "Επίλεξε μάθημα") }.Concat(choices).ToList();
            if (!available.Any(c => c.Id == _ids[index])) available.Add(new(_ids[index], "Μάθημα που δεν είναι πλέον διαθέσιμο — επίλεξε ξανά"));
            var picker = new ComboBox { ItemsSource = available, SelectedItem = available.First(c => c.Id == _ids[index]), HorizontalAlignment = HorizontalAlignment.Stretch, IsEnabled = Selected(_section).Length > 0 };
            SetIdentity(picker, $"sequence-subject-{index + 1}", $"Μάθημα στη θέση {index + 1}");
            picker.SelectionChanged += (_, _) => { _ids[position] = Selected(picker); RefreshPreview(); };
            var label = new TextBlock { FontWeight = Avalonia.Media.FontWeight.SemiBold }; _rowLabels.Add(label);
            var up = Ui.Button("↑", () => { Move(position, position - 1); return Task.CompletedTask; }); up.IsEnabled = position > 0;
            var down = Ui.Button("↓", () => { Move(position, position + 1); return Task.CompletedTask; }); down.IsEnabled = position < _ids.Count - 1;
            var remove = Ui.Button("Αφαίρεση", () => { _ids.RemoveAt(position); RenderRows(); RefreshStartChoices(); RefreshPreview(); return Task.CompletedTask; }); remove.IsEnabled = _ids.Count > 2;
            SetIdentity(up, $"sequence-up-{index + 1}", $"Μετακίνηση μαθήματος {index + 1} μία θέση πριν");
            SetIdentity(down, $"sequence-down-{index + 1}", $"Μετακίνηση μαθήματος {index + 1} μία θέση μετά");
            SetIdentity(remove, $"sequence-remove-{index + 1}", $"Αφαίρεση μαθήματος {index + 1}");
            ToolTip.SetTip(up, "Μία θέση πριν"); ToolTip.SetTip(down, "Μία θέση μετά");
            var row = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto"), ColumnSpacing = 12 };
            row.Children.Add(Field("", picker));
            var actions = NativeLayout.Row(up, down, remove); Grid.SetColumn(actions, 1); row.Children.Add(actions);
            _rows.Children.Add(new StackPanel { Spacing = 5, Children = { label, row } });
        }
        _add.IsEnabled = Selected(_section).Length > 0 && choices.Length > 0 && _ids.Count < ScheduleData.Periods(_school);
        RefreshRowLabels();
    }

    private void Move(int from, int to)
    {
        if (to < 0 || to >= _ids.Count) return;
        (_ids[from], _ids[to]) = (_ids[to], _ids[from]); RenderRows(); RefreshPreview();
    }

    private void RefreshStartChoices(string? initial = null)
    {
        _refreshing = true;
        var value = initial ?? Selected(_start);
        var maximum = Math.Max(0, ScheduleData.Periods(_school) - _ids.Count + 1);
        var choices = new[] { new EntityChoice("", "Οποιαδήποτε ώρα") }.Concat(Enumerable.Range(1, maximum).Select(p => new EntityChoice(p.ToString(), p + "η ώρα"))).ToList();
        if (value.Length > 0 && !choices.Any(c => c.Id == value)) choices.Add(new(value, value + "η ώρα — η σειρά δεν χωρά"));
        _start.ItemsSource = choices; _start.SelectedItem = choices.First(c => c.Id == value);
        _refreshing = false; RefreshRowLabels();
    }

    private void RefreshRowLabels()
    {
        var start = int.TryParse(Selected(_start), out var period) ? period : 0;
        for (var i = 0; i < _rowLabels.Count; i++) _rowLabels[i].Text = start > 0 ? $"{start + i}η ώρα" : $"{i + 1}ο μάθημα";
    }

    private void RefreshPreview()
    {
        _weight.IsEnabled = _hard.IsChecked != true;
        _preview.Text = LessonSequenceData.Describe(_school, Read()) + (_hard.IsChecked == true ? " · Υποχρεωτικός" : " · Προτίμηση");
    }

    private static string Selected(ComboBox control) => (control.SelectedItem as EntityChoice)?.Id ?? "";
    private static Control Field(string label, Control control) => label.Length == 0 ? control : new StackPanel { Spacing = 5, Children = { new TextBlock { Text = label }, control } };
    private static void SetIdentity(Control control, string id, string name) { AutomationProperties.SetAutomationId(control, id); AutomationProperties.SetName(control, name); }
}
