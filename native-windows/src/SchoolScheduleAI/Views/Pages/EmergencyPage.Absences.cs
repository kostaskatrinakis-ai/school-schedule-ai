using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class EmergencyPage
{
    private readonly Dictionary<string, HashSet<int>> _teacherPeriods = [];
    private bool _allowDayExtension = true;

    private Control TeacherAbsences()
    {
        var teachers = ScheduleData.Choices(School, "teachers");
        var valid = teachers.Select(t => t.Id).ToHashSet();
        _teachers.IntersectWith(valid);
        foreach (var stale in _teacherPeriods.Keys.Where(id => !valid.Contains(id)).ToArray()) _teacherPeriods.Remove(stale);
        var rows = new StackPanel { Spacing = 4 };
        var add = new ComboBox { PlaceholderText = "Προσθήκη εκπαιδευτικού…", Width = 300,
            HorizontalAlignment = HorizontalAlignment.Left };
        AutomationProperties.SetAutomationId(add, "emergency-add-teacher");
        AutomationProperties.SetName(add, "Προσθήκη εκπαιδευτικού");
        bool refreshing = false;
        bool IsAbsent(string id) => _teachers.Contains(id) || _teacherPeriods.ContainsKey(id);
        void RefreshRows()
        {
            refreshing = true;
            add.SelectedItem = null;
            add.ItemsSource = teachers.Where(t => !IsAbsent(t.Id)).ToArray();
            add.IsEnabled = teachers.Any(t => !IsAbsent(t.Id));
            rows.Children.Clear();
            foreach (var teacher in teachers.Where(t => IsAbsent(t.Id)))
                rows.Children.Add(TeacherAbsenceRow(teacher, RefreshRows));
            if (rows.Children.Count == 0)
                rows.Children.Add(Ui.Secondary("Πρόσθεσε μόνο τους εκπαιδευτικούς που θα απουσιάζουν."));
            refreshing = false;
            UpdateGenerate();
        }
        add.SelectionChanged += (_, _) => {
            if (refreshing || add.SelectedItem is not EntityChoice teacher) return;
            _teachers.Add(teacher.Id);
            RefreshRows();
        };
        RefreshRows();
        var extension = new CheckBox { Content = "Χρήση και μεταγενέστερων ωρών, μέχρι τη λήξη του σχολικού ωραρίου", IsChecked = _allowDayExtension };
        extension.IsCheckedChanged += (_, _) => _allowDayExtension = extension.IsChecked == true;
        AutomationProperties.SetAutomationId(extension, "emergency-allow-day-extension");
        return new StackPanel { Spacing = 10, Children = { add, rows, extension,
            Ui.Secondary("Τα μαθήματα των ωριαία απόντων μεταφέρονται σε διαθέσιμες ώρες. Η χρήση μεταγενέστερων ωρών μπορεί να αλλάξει την αποχώρηση των μαθητών.") } };
    }

    private Control TeacherAbsenceRow(EntityChoice teacher, Action refresh)
    {
        var mode = new ComboBox { ItemsSource = new[] { "Όλη την ημέρα", "Συγκεκριμένες ώρες" },
            SelectedIndex = _teacherPeriods.ContainsKey(teacher.Id) ? 1 : 0, Width = 205 };
        AutomationProperties.SetAutomationId(mode, "emergency-absence-" + teacher.Id);
        AutomationProperties.SetName(mode, "Απουσία " + teacher.Name);
        var hours = TeacherHoursMenu(teacher);
        hours.IsVisible = mode.SelectedIndex == 1;
        mode.SelectionChanged += (_, _) => {
            _teachers.Remove(teacher.Id); _teacherPeriods.Remove(teacher.Id);
            if (mode.SelectedIndex == 0) _teachers.Add(teacher.Id);
            else _teacherPeriods[teacher.Id] = [];
            refresh();
        };
        var remove = new Button { Content = "×", MinWidth = 32 };
        AutomationProperties.SetAutomationId(remove, "emergency-remove-" + teacher.Id);
        AutomationProperties.SetName(remove, "Αφαίρεση απουσίας " + teacher.Name);
        ToolTip.SetTip(remove, "Αφαίρεση απουσίας " + teacher.Name);
        remove.Click += (_, _) => { _teachers.Remove(teacher.Id); _teacherPeriods.Remove(teacher.Id); refresh(); };
        return NativeLayout.Row(new TextBlock { Text = teacher.Name, Width = 230,
            VerticalAlignment = VerticalAlignment.Center, TextWrapping = TextWrapping.Wrap }, mode, hours, remove);
    }

    private Button TeacherHoursMenu(EntityChoice teacher)
    {
        string Summary() => _teacherPeriods.TryGetValue(teacher.Id, out var selected) && selected.Count > 0
            ? string.Join(", ", selected.Order().Select(p => $"{p}η")) + " ▾" : "Επιλογή ωρών… ▾";
        var button = new Button { Content = Summary(), Width = 190 };
        AutomationProperties.SetAutomationId(button, "emergency-hours-" + teacher.Id);
        AutomationProperties.SetName(button, "Ώρες απουσίας " + teacher.Name);
        var choices = new StackPanel { Spacing = 4 };
        int count = Math.Max(1, ScheduleData.I(School["schedule_frame"] as JsonObject, "periods_per_day", 7));
        for (int p = 1; p <= count; p++)
        {
            int period = p;
            var check = new CheckBox { Content = $"{p}η ώρα",
                IsChecked = _teacherPeriods.TryGetValue(teacher.Id, out var selected) && selected.Contains(p) };
            AutomationProperties.SetAutomationId(check, $"emergency-absence-{teacher.Id}-{p}");
            AutomationProperties.SetName(check, $"{teacher.Name}, απουσία {p}η ώρα");
            check.IsCheckedChanged += (_, _) => {
                if (!_teacherPeriods.TryGetValue(teacher.Id, out var chosen)) return;
                if (check.IsChecked == true) chosen.Add(period); else chosen.Remove(period);
                button.Content = Summary(); UpdateGenerate();
            };
            choices.Children.Add(check);
        }
        button.Flyout = new Flyout { Content = choices };
        ToolTip.SetTip(button, "Επίλεξε τουλάχιστον μία ώρα απουσίας.");
        return button;
    }

    private JsonObject PeriodAbsencePayload() => new(_teacherPeriods.Select(pair =>
        new KeyValuePair<string, JsonNode?>(pair.Key, new JsonArray(pair.Value.Order().Select(p => (JsonNode?)JsonValue.Create(p)).ToArray()))));
}
