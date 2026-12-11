using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed class ExternalScheduleImportDialog
{
    private readonly AppServices _services;
    private readonly string _teacherId;
    private readonly string _draftKey;
    private readonly Window _window = new() { Title = "Εισαγωγή προγράμματος άλλου σχολείου", Width = 820, Height = 720, MinWidth = 520, MinHeight = 450, WindowStartupLocation = WindowStartupLocation.CenterOwner };
    private readonly ComboBox _school = new() { MinWidth = 260 };
    private readonly TextBox _text = new() { AcceptsReturn = true, MinHeight = 100, MaxHeight = 200, TextWrapping = TextWrapping.Wrap, Watermark = "Περιγραφή ή διόρθωση: Την Πέμπτη ο καθηγητής διδάσκει στο άλλο σχολείο την 1η και 2η ώρα…" };
    private readonly StackPanel _fileList = new() { Spacing = 5 };
    private readonly StackPanel _review = new() { Spacing = 9 };
    private readonly TextBlock _status = new() { TextWrapping = TextWrapping.Wrap };
    private readonly List<string> _files = [];
    private readonly Dictionary<string, CheckBox> _rows = [];
    private readonly Button _previewButton;
    private readonly Button _applyButton;
    private readonly Button _addFiles;
    private string? _previewId;
    private bool _busy;
    private bool _loading;
    public ExternalScheduleImportDialog(AppServices services, JsonObject school, string teacherId, string schoolId)
    {
        _services = services; _teacherId = teacherId; _draftKey = "external_import_" + teacherId;
        _loading = true;
        _school.ItemsSource = ScheduleData.Objects(school["external_schools"]).Select(s => new EntityChoice(ScheduleData.S(s, "id"), ScheduleData.S(s, "name"))).ToArray(); _school.SelectedIndex = 0;
        var draft = services.Session[_draftKey]; var savedSchoolId = ScheduleData.S(draft, "school_id", schoolId);
        if (_school.ItemsSource is IEnumerable<EntityChoice> choices && choices.FirstOrDefault(s => s.Id == savedSchoolId) is { } selected) _school.SelectedItem = selected;
        _text.Text = ScheduleData.S(draft, "text");
        if (draft?["files"] is JsonArray files) _files.AddRange(files.Select(x => x?.ToString()).OfType<string>().Where(File.Exists));
        _addFiles = Ui.Button("Επισύναψη αρχείων…", AddFiles);
        _previewButton = Ui.Button("Ανάγνωση και προεπισκόπηση", Preview);
        _applyButton = Ui.Button("Καταχώριση επιλεγμένων", Apply);
        _window.Content = Ui.Scroller(new StackPanel { Margin = new Thickness(22), Spacing = 14, Children = {
            NativeLayout.Intro("Πρόγραμμα άλλου σχολείου", "Πρόσθεσε περιγραφή, φωτογραφίες, PDF, Excel ή CSV. Έλεγξε τα αποτελέσματα πριν από την καταχώριση."),
            Ui.Secondary("Αφορά: " + ScheduleData.Name(school, "teachers", teacherId)), _school, _text, NativeLayout.Row(_addFiles, _previewButton), _fileList,
            Ui.Secondary("Η εισαγωγή ενημερώνει μόνο τις εξωτερικές δεσμεύσεις. Το πρόγραμμα και οι αναθέσεις του σχολείου μας διατηρούνται."), _review,
            NativeLayout.Row(_applyButton, Ui.Button("Κλείσιμο", () => { SaveDraft(); _window.Close(); return Task.CompletedTask; })), _status } });
        _school.SelectionChanged += (_, _) => Invalidate(); _text.TextChanged += (_, _) => Invalidate();
        _window.Closing += (_, e) => { if (_busy) { e.Cancel = true; _status.Text = "Περίμενε να ολοκληρωθεί ο τρέχων έλεγχος."; } else SaveDraft(); };
        _loading = false; RenderFiles(); Update();
    }
    public Task ShowAsync(Window owner) => _window.ShowFittedDialogAsync(owner);
    private string SchoolId => (_school.SelectedItem as EntityChoice)?.Id ?? "";
    private void Invalidate()
    {
        if (_loading) return;
        _previewId = null; _rows.Clear(); _review.Children.Clear(); SaveDraft(); Update();
    }
    private void SaveDraft()
    {
        _services.Session[_draftKey] = new JsonObject { ["school_id"] = SchoolId, ["text"] = _text.Text ?? "", ["files"] = new JsonArray(_files.Select(f => (JsonNode?)JsonValue.Create(f)).ToArray()) }; _services.SaveSession();
    }
    private async Task AddFiles()
    {
        var files = await _services.Dialogs.OpenFilesAsync("Πρόγραμμα άλλου σχολείου", ["*.png", "*.jpg", "*.jpeg", "*.webp", "*.pdf", "*.xlsx", "*.xlsm", "*.csv", "*.txt"]);
        if (_files.Union(files, StringComparer.OrdinalIgnoreCase).Count() > 8) throw new InvalidOperationException("Μπορείς να επισυνάψεις έως 8 αρχεία ανά προεπισκόπηση.");
        foreach (var file in files) if (!_files.Contains(file, StringComparer.OrdinalIgnoreCase)) _files.Add(file);
        Invalidate(); RenderFiles();
    }
    private void RenderFiles()
    {
        _fileList.Children.Clear();
        foreach (var path in _files.ToArray())
            _fileList.Children.Add(NativeLayout.Row(Ui.Secondary(Path.GetFileName(path)), Ui.Button("Αφαίρεση αρχείου", () => { _files.Remove(path); Invalidate(); RenderFiles(); return Task.CompletedTask; })));
    }
    private void Update()
    {
        _previewButton.IsEnabled = !_busy && SchoolId.Length > 0 && (_files.Count > 0 || !string.IsNullOrWhiteSpace(_text.Text));
        _applyButton.IsEnabled = !_busy && _previewId is not null && _rows.Values.Any(c => c.IsChecked == true);
        _school.IsEnabled = _text.IsEnabled = _addFiles.IsEnabled = _fileList.IsEnabled = !_busy;
        foreach (var row in _rows.Values) row.IsEnabled = !_busy && row.Tag is true;
    }
    private async Task Preview()
    {
        _busy = true; _status.Text = "Ανάγνωση και αντιστοίχιση εξωτερικών μαθημάτων…"; Update();
        try
        {
            var result = await _services.Engine.ControlAsync("external-import-preview", new() { ["school_id"] = SchoolId, ["teacher_id"] = _teacherId, ["text"] = _text.Text ?? "", ["files"] = new JsonArray(_files.Select(f => (JsonNode?)JsonValue.Create(f)).ToArray()) });
            Ensure(result); _previewId = ScheduleData.S(result, "preview_id"); _review.Children.Clear(); _rows.Clear();
            _review.Children.Add(new TextBlock { Text = "Έλεγχος πριν από την καταχώριση", FontWeight = FontWeight.SemiBold, FontSize = 17 });
            foreach (var row in ScheduleData.Objects(result["rows"]))
            {
                var conflict = ScheduleData.S(row, "conflict"); var duplicate = ScheduleData.B(row, "duplicate"); var certain = ScheduleData.B(row, "certain"); var ready = certain && conflict.Length == 0 && !duplicate;
                var hours = ExternalSchoolDisplay.Periods(row["periods"]);
                var label = $"{ScheduleData.S(row, "teacher_name")} · {ScheduleData.S(row, "school_name")}\n{ScheduleData.DayLabel(ScheduleData.S(row, "day"))} · " + (ScheduleData.B(row, "all_day") ? "Ολόκληρη ημέρα · " : "") + (ScheduleData.B(row, "teaching_hours_known") ? string.Join(", ", hours.Select(p => p + "η")) : "Ώρες διδασκαλίας άγνωστες");
                var check = new CheckBox { Content = new TextBlock { Text = label, TextWrapping = TextWrapping.Wrap }, IsChecked = ready, IsEnabled = ready, Tag = ready };
                check.IsCheckedChanged += (_, _) => Update(); _rows[ScheduleData.S(row, "id")] = check;
                var body = new StackPanel { Spacing = 5, Children = { check } };
                if (conflict.Length > 0) body.Children.Add(Ui.Secondary("Χρειάζεται διόρθωση: " + conflict));
                else if (duplicate) body.Children.Add(Ui.Secondary("Υπάρχει ήδη — δεν θα προστεθεί δεύτερη φορά."));
                else if (!certain) body.Children.Add(Ui.Secondary("Χρειάζεται διευκρίνιση στην περιγραφή και νέα προεπισκόπηση."));
                var details = string.Join(" · ", new[] { ScheduleData.S(row, "subject_name"), ScheduleData.S(row, "section_name") }.Where(s => s.Length > 0));
                if (details.Length > 0) body.Children.Add(Ui.Secondary(details));
                var evidence = ScheduleData.S(row, "evidence"); if (evidence.Length > 0) body.Children.Add(Ui.Secondary("Από την πηγή: " + evidence));
                _review.Children.Add(new Border { Classes = { "inset" }, Padding = new Thickness(12), CornerRadius = new CornerRadius(10), Child = body });
            }
            foreach (var question in result["questions"] as JsonArray ?? []) _review.Children.Add(Ui.Secondary("Χρειάζεται διευκρίνιση: " + question));
            _status.Text = WorkspacePage.ResultMessage(result);
            if (_rows.Count == 0) _review.Children.Add(Ui.Secondary("Δεν βρέθηκαν έτοιμες εξωτερικές δεσμεύσεις. Συμπλήρωσε την περιγραφή και επανάλαβε την προεπισκόπηση."));
        }
        finally { _busy = false; Update(); }
    }
    private async Task Apply()
    {
        if (_previewId is null) return;
        var selected = _rows.Where(r => r.Value.IsChecked == true && r.Value.Tag is true).Select(r => r.Key).ToArray();
        if (selected.Length == 0) return;
        _busy = true; Update();
        try
        {
            var result = await _services.Engine.ControlAsync("external-import-apply", new() { ["preview_id"] = _previewId, ["selected_ids"] = new JsonArray(selected.Select(id => (JsonNode?)JsonValue.Create(id)).ToArray()) });
            Ensure(result); _status.Text = WorkspacePage.ResultMessage(result); _previewId = null; _rows.Clear(); _review.Children.Clear(); _services.Refresh();
        }
        finally { _busy = false; Update(); }
    }
    private static void Ensure(JsonObject result) { if (ScheduleData.S(result, "status") != "ok") throw new InvalidOperationException(WorkspacePage.ResultMessage(result)); }
}
