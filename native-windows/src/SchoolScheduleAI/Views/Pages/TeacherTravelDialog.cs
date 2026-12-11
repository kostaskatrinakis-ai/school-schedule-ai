using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed class TeacherTravelDialog
{
    private readonly AppServices _services;
    private readonly string _teacherId;
    private readonly Window _window = new() { Title = "Μετακίνηση εκπαιδευτικού", Width = 680, Height = 580, MinWidth = 440, MinHeight = 360, WindowStartupLocation = WindowStartupLocation.CenterOwner };
    private readonly ComboBox _day = new() { MinWidth = 200 };
    private readonly List<CheckBox> _periods = [];
    private readonly StackPanel _records = new() { Spacing = 8 };
    private readonly TextBlock _status = Ui.Secondary("");
    private string? _editingId;
    private JsonObject? _original;
    private string _baseline = "";
    private bool _allowClose, _closingPrompt, _saving;
    private string Snapshot() => Day + "|" + _editingId + "|" + string.Join(",", _periods.Where(c => c.IsChecked == true).Select(c => c.Tag));
    private Task<bool> Discard() => _baseline != Snapshot() ? new DialogService { Owner = _window }.ConfirmAsync("Μη αποθηκευμένη μετακίνηση", "Να απορριφθούν οι αλλαγές ημέρας και ωρών;") : Task.FromResult(true);

    public TeacherTravelDialog(AppServices services, JsonObject school, string teacherId, string? day = null, int? period = null)
    {
        _services = services; _teacherId = teacherId;
        _day.ItemsSource = ScheduleData.Days(school).Select(d => new EntityChoice(d, ScheduleData.DayLabel(d))).ToArray(); _day.SelectedIndex = 0;
        if (day is not null) SelectDay(day);
        var periods = new WrapPanel();
        for (var p = 1; p <= ScheduleData.Periods(school); p++)
        { var check = new CheckBox { Content = $"{p}η", Tag = p, IsChecked = p == period, Margin = new Thickness(0, 0, 14, 6) }; _periods.Add(check); periods.Children.Add(check); }
        var existing = ExternalSchoolDisplay.Travel(school, teacherId).FirstOrDefault(t => ScheduleData.S(t, "day") == day && period.HasValue && ExternalSchoolDisplay.Periods(t["periods"]).Contains(period.Value));
        if (existing is not null) Edit(existing);
        _window.Content = Ui.Scroller(new StackPanel { Margin = new Thickness(22), Spacing = 14, Children = {
            NativeLayout.Intro(ScheduleData.Name(school, "teachers", teacherId), "Δήλωση χρόνου για μετακίνηση"),
            Ui.Secondary("Οι επιλεγμένες ώρες μένουν χωρίς μάθημα στο σχολείο μας για να μετακινηθεί ο εκπαιδευτικός. Δεν είναι ώρες διδασκαλίας και δεν αυξάνουν κανένα διδακτικό ωράριο."),
            _day, periods, NativeLayout.Row(Ui.Button("Αποθήκευση μετακίνησης", Save), Ui.Button("Νέα δήλωση", async () => { if (await Discard()) Reset(); })),
            Ui.Card("Δηλωμένες μετακινήσεις", _records),
            Ui.Secondary("Ο αυτόματος χρόνος μετακίνησης από μια δήλωση άλλου σχολείου αλλάζει από τις ρυθμίσεις εκείνου του σχολείου. Εδώ καταχωρίζονται επιπλέον, συγκεκριμένες ώρες."),
            _status, Ui.Button("Κλείσιμο", () => { _window.Close(); return Task.CompletedTask; })
        } });
        AutomationProperties.SetAutomationId(_window, "teacher-travel-dialog");
        _baseline = Snapshot();
        _window.Closing += async (_, e) => { if (_allowClose) return; if (_saving) { e.Cancel = true; return; } if (_baseline == Snapshot()) return; e.Cancel = true; if (_closingPrompt) return; _closingPrompt = true; try { if (await Discard()) { _allowClose = true; _window.Close(); } } finally { _closingPrompt = false; } };
    }

    public async Task ShowAsync(Window? owner = null) { await Reload(); await _window.ShowFittedDialogAsync(owner ?? _services.Dialogs.Owner!); }
    private string Day => (_day.SelectedItem as EntityChoice)?.Id ?? "";
    private void SelectDay(string day) { if (_day.ItemsSource is IEnumerable<EntityChoice> choices) _day.SelectedItem = choices.FirstOrDefault(c => c.Id == day) ?? choices.First(); }
    private void Reset() { _editingId = null; _original = null; foreach (var check in _periods) check.IsChecked = false; _baseline = Snapshot(); }
    private void Edit(JsonObject row)
    {
        _original = (JsonObject)row.DeepClone(); _editingId = ScheduleData.S(row, "id"); SelectDay(ScheduleData.S(row, "day"));
        var periods = ExternalSchoolDisplay.Periods(row["periods"]); foreach (var check in _periods) check.IsChecked = periods.Contains((int)check.Tag!); _baseline = Snapshot();
    }
    private async Task Reload()
    {
        var school = await _services.Store.LoadAsync(); _records.Children.Clear();
        foreach (var row in ExternalSchoolDisplay.Travel(school, _teacherId))
        {
            var title = ScheduleData.DayLabel(ScheduleData.S(row, "day")) + " · " + string.Join(", ", ExternalSchoolDisplay.Periods(row["periods"]).Select(p => p + "η"));
            _records.Children.Add(NativeLayout.Row(Ui.Secondary(title), Ui.Button("Επεξεργασία", async () => { if (await Discard()) Edit(row); }), Ui.Button("Διαγραφή", async () => {
                if (await Discard() && await new DialogService { Owner = _window }.ConfirmAsync("Διαγραφή μετακίνησης", title))
                    await Mutate("delete-teacher-travel", new() { ["id"] = ScheduleData.S(row, "id") }, Reset);
            })));
        }
        if (_records.Children.Count == 0) _records.Children.Add(Ui.Secondary("Δεν υπάρχουν πρόσθετες δηλωμένες μετακινήσεις."));
    }
    private async Task Save()
    {
        if (_saving) return;
        var periods = _periods.Where(p => p.IsChecked == true).Select(p => (int)p.Tag!).ToArray();
        if (periods.Length == 0) throw new InvalidOperationException("Επίλεξε τουλάχιστον μία ώρα μετακίνησης.");
        var record = _original?.DeepClone().AsObject() ?? new JsonObject();
        record["id"] = _editingId ?? "TRAVEL_" + Guid.NewGuid().ToString("N")[..12]; record["teacher_id"] = _teacherId; record["day"] = Day;
        record["periods"] = new JsonArray(periods.Select(p => (JsonNode?)JsonValue.Create(p)).ToArray());
        await Mutate("save-teacher-travel", new() { ["travel"] = record }, Reset);
    }
    private Task Mutate(string command, JsonObject payload, Action? afterReload = null) => WithBusyForm(async () =>
    {
        var result = await _services.Engine.ControlAsync(command, payload);
        if (ScheduleData.S(result, "status") != "ok") throw new InvalidOperationException(WorkspacePage.ResultMessage(result));
        _status.Text = WorkspacePage.ResultMessage(result); _services.Refresh(); await Reload();
        afterReload?.Invoke();
    });
    private async Task WithBusyForm(Func<Task> action)
    {
        if (_saving) return;
        var content = _window.Content as Control;
        var wasEnabled = content?.IsEnabled ?? true;
        _saving = true;
        if (content is not null) content.IsEnabled = false;
        try { await action(); }
        finally
        {
            if (content is not null) content.IsEnabled = wasEnabled;
            _saving = false;
        }
    }
}
