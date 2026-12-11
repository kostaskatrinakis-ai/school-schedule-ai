using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed class AscImportDialog(AppServices services)
{
    private readonly Window _window = new() { Title = "Εισαγωγή XML aSc", Width = 940, Height = 740, MinWidth = 700, MinHeight = 500, WindowStartupLocation = WindowStartupLocation.CenterOwner };
    private readonly StackPanel _rows = new() { Spacing = 10 };
    private readonly TextBlock _file = new() { Text = "Επίλεξε αρχείο XML", TextWrapping = Avalonia.Media.TextWrapping.Wrap };
    private readonly TextBlock _status = new() { TextWrapping = Avalonia.Media.TextWrapping.Wrap };
    private readonly CheckBox _schedule = new() { Content = "Εισαγωγή και των τοποθετήσεων προγράμματος", IsChecked = true };
    private readonly CheckBox _clear = new() { Content = "Εκκαθάριση τρέχοντος προγράμματος πριν την εισαγωγή" };
    private readonly JsonObject _mapping = new();
    private JsonObject _school = new();
    private JsonObject? _receipt;
    private Button _apply = null!;
    private Button _preview = null!;
    private Button _choose = null!;
    private CancellationTokenSource? _job;
    private string _path = "";
    private bool _current;

    public async Task ShowAsync()
    {
        _school = await services.Store.LoadAsync();
        _choose = Ui.Button("Επιλογή αρχείου…", Choose);
        _preview = Ui.Button("Προεπισκόπηση", () => Run(false));
        _apply = Ui.Button("Εισαγωγή", () => Run(true));
        _schedule.IsCheckedChanged += (_, _) => Invalidate();
        _clear.IsCheckedChanged += (_, _) => Invalidate();
        var actions = new WrapPanel { Children = { _choose, _preview, _apply, Ui.Button("Κλείσιμο", () => { _window.Close(); return Task.CompletedTask; }) } };
        var content = new StackPanel { Margin = new Thickness(20), Spacing = 12, Children =
        {
            _file, _schedule, _clear,
            Ui.Secondary("Τα στοιχεία συγχωνεύονται με τις υπάρχουσες εγγραφές. Επιλέξτε τις αντιστοιχίσεις και επαναλάβετε την προεπισκόπηση πριν την εισαγωγή. Οι εφημερίες διατηρούνται."),
            actions, _status, _rows
        } };
        _window.Content = new ScrollViewer { Content = content };
        _window.Closing += (_, _) => _job?.Cancel();
        UpdateButtons();
        await _window.ShowFittedDialogAsync(services.Dialogs.Owner!);
    }

    private async Task Choose()
    {
        var path = await services.Dialogs.OpenFileAsync("Επιλογή XML aSc", ["*.xml"]);
        if (path is null) return;
        _path = path; _file.Text = path; _receipt = null; _mapping.Clear(); _rows.Children.Clear(); Invalidate();
    }

    private void Invalidate()
    {
        _current = false;
        if (_receipt is not null) _status.Text = "Οι επιλογές άλλαξαν. Ανανέωσε την προεπισκόπηση.";
        UpdateButtons();
    }

    private void UpdateButtons()
    {
        if (_apply is null) return;
        var idle = _job is null;
        _choose.IsEnabled = _schedule.IsEnabled = _clear.IsEnabled = _rows.IsEnabled = idle;
        _preview.IsEnabled = idle && _path.Length > 0;
        _apply.IsEnabled = idle && _current && ScheduleData.B(_receipt, "can_apply");
    }

    private async Task Run(bool apply)
    {
        if (_job is not null || _path.Length == 0) return;
        if (apply && (!_current || !ScheduleData.B(_receipt, "can_apply"))) return;
        if (apply && !await services.Dialogs.ConfirmAsync("Εισαγωγή XML aSc", "Να εφαρμοστεί η ελεγμένη προεπισκόπηση στα δεδομένα του σχολείου;")) return;
        var request = new JsonObject
        {
            ["path"] = _path, ["import_schedule"] = _schedule.IsChecked == true, ["clear_schedule"] = _clear.IsChecked == true,
            ["mapping"] = _mapping.DeepClone(), ["apply"] = apply,
            ["expected_revision"] = _receipt?["expected_revision"]?.DeepClone(), ["file_digest"] = _receipt?["file_digest"]?.DeepClone()
        };
        _job = new(); UpdateButtons(); _status.Text = "Έλεγχος XML…";
        try
        {
            var result = await services.Engine.ControlAsync("import-asc-xml", request, _job.Token);
            _receipt = result.DeepClone().AsObject();
            _current = ScheduleData.S(result, "status") == "ok";
            _status.Text = WorkspacePage.ResultMessage(result);
            RenderMappings(result);
            if (ScheduleData.B(result, "saved")) { services.Refresh(); _window.Close(); }
        }
        catch (OperationCanceledException) { _status.Text = "Η εισαγωγή διακόπηκε."; _current = false; }
        catch (Exception ex) { _status.Text = ex.Message; _current = false; }
        finally { _job.Dispose(); _job = null; UpdateButtons(); }
    }

    private void RenderMappings(JsonObject result)
    {
        _rows.Children.Clear();
        if (result["counts"] is { } counts) _rows.Children.Add(ReportView.Build(counts));
        foreach (var row in ScheduleData.Objects(result["mappings"]))
        {
            var kind = ScheduleData.S(row, "kind");
            var external = ScheduleData.S(row, "external_id");
            var choices = new[] { new EntityChoice("", "Αυτόματη αντιστοίχιση") }.Concat(ScheduleData.Choices(_school, kind)).ToArray();
            var selector = new ComboBox { ItemsSource = choices, MinWidth = 240, HorizontalAlignment = HorizontalAlignment.Stretch };
            var manual = _mapping[kind]?[external]?.ToString() ?? "";
            selector.SelectedItem = choices.FirstOrDefault(x => x.Id == manual) ?? choices[0];
            selector.SelectionChanged += (_, _) =>
            {
                if (_mapping[kind] is not JsonObject bucket) { bucket = new(); _mapping[kind] = bucket; }
                var value = (selector.SelectedItem as EntityChoice)?.Id ?? "";
                if (value.Length == 0) bucket.Remove(external); else bucket[external] = value;
                Invalidate();
            };
            _rows.Children.Add(Ui.Card(ScheduleData.S(row, "name"), new StackPanel { Spacing = 5, Children =
            {
                Ui.Secondary($"{KindLabel(kind)} · XML {external} → {ScheduleData.S(row, "target_id")}"),
                Ui.Secondary(ScheduleData.S(row, "action") == "ambiguous" ? "Απαιτείται αντιστοίχιση" : "Επιλεγμένη αντιστοίχιση"), selector
            } }));
        }
    }

    private static string KindLabel(string value) => value switch { "teachers" => "Εκπαιδευτικοί", "subjects" => "Μαθήματα", "sections" => "Τμήματα", "rooms" => "Αίθουσες", _ => value };
}
