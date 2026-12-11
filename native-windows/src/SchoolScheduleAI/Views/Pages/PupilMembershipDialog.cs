using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

internal sealed class PupilMembershipDialog
{
    private sealed record BaseChoice(string Id, string Name) { public override string ToString() => Name; }
    private readonly AppServices _services;
    private readonly Window _window = new() { Title = "Σύνθεση μαθητικών ομάδων", Width = 680, Height = 640, MinWidth = 520, MinHeight = 420, WindowStartupLocation = WindowStartupLocation.CenterOwner };
    private readonly ComboBox _bases = new();
    private readonly StackPanel _groups = new() { Spacing = 16 };
    private readonly TextBlock _message = Ui.Secondary("");
    private readonly TextBlock _help = Ui.Secondary("");
    private readonly Dictionary<string, TextBox> _editors = new();
    private readonly Button _save;
    private JsonObject? _snapshot;
    private bool _busy, _allowClose, _asking;
    private bool Dirty => _snapshot is not null && ScheduleData.Objects(_snapshot["groups"]).Any(g => _editors[ScheduleData.S(g,"id")].Text != ScheduleData.S(g,"text"));

    public PupilMembershipDialog(AppServices services, JsonObject school)
    {
        _services = services;
        _bases.ItemsSource = ScheduleData.Objects(school["sections"]).Where(s => !ScheduleData.B(s,"is_teaching_group")).Select(s => new BaseChoice(ScheduleData.S(s,"id"), ScheduleData.S(s,"name"))).ToArray();
        _bases.SelectedIndex = 0;
        _bases.SelectionChanged += async (_, _) => await Load();
        _save = Ui.Button("Αποθήκευση σύνθεσης", Save);
        var close = Ui.Button("Κλείσιμο", () => { _window.Close(); return Task.CompletedTask; });
        var layout = new DockPanel { Margin = new Thickness(20) };
        var header = new StackPanel { Spacing = 12, Children = {
            Ui.Secondary("Προαιρετική καταχώριση για ακριβέστερη αναφορά κάλυψης. Το έκτακτο λειτουργεί και χωρίς αυτήν, με συντηρητικό έλεγχο. Χρησιμοποίησε τον ίδιο σταθερό αριθμό για τον ίδιο μαθητή σε όλες τις ομάδες του τμήματός του. Δεν χρειάζονται ονόματα. Οι αριθμοί δεν αναδιατάσσονται όταν αλλάζει μια ομάδα."),
            new TextBlock { Text = "Βασικό τμήμα" }, _bases, _help } };
        DockPanel.SetDock(header, Dock.Top); layout.Children.Add(header);
        var footer = new StackPanel { Spacing = 12, Children = { _message, NativeLayout.Row(close, _save) } };
        DockPanel.SetDock(footer, Dock.Bottom); layout.Children.Add(footer);
        layout.Children.Add(Ui.Scroller(_groups)); _window.Content = layout;
        _window.Closing += async (_, e) => {
            if (_busy) { e.Cancel = true; return; }
            if (_allowClose || !Dirty) return;
            e.Cancel = true;
            if (_asking) return;
            _asking = true;
            try { if (await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένη σύνθεση", "Να απορριφθούν οι αλλαγές σύνθεσης;")) { _allowClose = true; _window.Close(); } }
            finally { _asking = false; }
        };
        UpdateControls();
    }
    public async Task ShowAsync() { await Load(); await _window.ShowFittedDialogAsync(_services.Dialogs.Owner!); }
    private void UpdateControls() { _bases.IsEnabled = !_busy && !Dirty; _groups.IsEnabled = !_busy; _save.IsEnabled = !_busy && Dirty; }
    private async Task Load()
    {
        if (_busy || _bases.SelectedItem is not BaseChoice choice) return;
        _snapshot = null; _editors.Clear(); _groups.Children.Clear();
        await Request(new() { ["base_id"] = choice.Id });
    }
    private async Task Save()
    {
        if (_busy || _snapshot is null) return;
        var values = new JsonObject(); foreach (var (id, editor) in _editors) values[id] = editor.Text ?? "";
        await Request(new() { ["action"] = "save", ["base_id"] = _snapshot["base_id"]?.DeepClone(), ["expected_revision"] = _snapshot["expected_revision"]?.DeepClone(), ["memberships"] = values });
    }
    private async Task Request(JsonObject payload)
    {
        _busy = true; UpdateControls(); _message.Text = "Ενημέρωση σύνθεσης…";
        try {
            var result = await _services.Engine.ControlAsync("pupil-memberships", payload);
            if (ScheduleData.S(result,"status") != "ok") throw new InvalidOperationException(string.Join("\n", (result["errors"] as JsonArray ?? []).Select(v => v?.ToString())));
            _snapshot = null; _groups.Children.Clear(); _editors.Clear();
            foreach (var group in ScheduleData.Objects(result["groups"])) {
                var id = ScheduleData.S(group,"id"); var input = Ui.Box(ScheduleData.S(group,"text"));
                input.Watermark = "π.χ. 1-8, 12, 15"; input.AcceptsReturn = true; input.TextWrapping = Avalonia.Media.TextWrapping.Wrap;
                Avalonia.Automation.AutomationProperties.SetName(input, "Μαθητές στην ομάδα " + ScheduleData.S(group,"name"));
                _editors[id] = input; input.TextChanged += (_, _) => UpdateControls();
                _groups.Children.Add(new StackPanel { Spacing = 6, Children = { new TextBlock { Text = ScheduleData.S(group,"name"), TextWrapping = Avalonia.Media.TextWrapping.Wrap }, Ui.Secondary("Από το τμήμα συμμετέχουν: " + (group["expected_count"]?.ToString() ?? "άγνωστο πλήθος") + " μαθητές"), input } });
            }
            if (_editors.Count == 0) _groups.Children.Add(Ui.Secondary("Δεν υπάρχουν μαθητικές ομάδες για αυτό το τμήμα."));
            _snapshot = result;
            _help.Text = "Αριθμοί μαθητών: 1–" + result["pupil_count"] + ". Κενό πεδίο σημαίνει άγνωστη σύνθεση.";
            _message.Text = payload["action"]?.ToString() == "save" ? "Η σύνθεση μαθητικών ομάδων αποθηκεύτηκε." : "";
        } catch (Exception ex) { _message.Text = ex.Message; }
        finally { _busy = false; UpdateControls(); }
    }
}
