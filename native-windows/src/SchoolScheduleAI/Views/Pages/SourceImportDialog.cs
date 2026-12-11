using System.Diagnostics;
using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

/// <summary>Retains preview receipts and resolves one clarification at a time.</summary>
public sealed class SourceImportDialog(AppServices services)
{
    private readonly List<string> _images = [];
    private readonly TextBox _urls = new() { Watermark = "Ιστοσελίδες σχολείου, μία διεύθυνση ανά γραμμή", AcceptsReturn = true, MinHeight = 60 };
    private readonly TextBox _prompt = new() { Watermark = "Οδηγίες εισαγωγής ή απάντηση στη διευκρίνιση", AcceptsReturn = true, MinHeight = 75, TextWrapping = TextWrapping.Wrap };
    private readonly StackPanel _files = new() { Spacing = 5 };
    private readonly TextBlock _status = new() { TextWrapping = TextWrapping.Wrap };
    private readonly StackPanel _previewView = new() { Spacing = 10 };
    private readonly Dictionary<string, Button> _actions = new();
    private readonly Window _window = new() { Title = "Εισαγωγή από φωτογραφίες και ιστοσελίδες", Width = 950, Height = 790, MinWidth = 700, MinHeight = 570, WindowStartupLocation = WindowStartupLocation.CenterOwner };
    private JsonObject? _preview;
    private CancellationTokenSource? _job;
    private bool _stale;
    private bool _ownRefresh;

    public async Task ShowAsync()
    {
        _preview = services.Session["source_import_preview"]?.DeepClone() as JsonObject;
        _stale = ScheduleData.B(services.Session, "source_import_stale");
        _images.AddRange((services.Session["source_import_images"] as JsonArray ?? []).Select(x => x?.ToString() ?? "").Where(File.Exists));
        _urls.Text = services.Session["source_import_urls"]?.ToString() ?? "";
        _prompt.Text = services.Session["source_import_prompt"]?.ToString() ?? "";
        var actions = new WrapPanel();
        foreach (var (key, text, action) in new (string, string, Func<Task>)[]
        {
            ("pick", "Φωτογραφίες…", Pick), ("preview", "Προεπισκόπηση", () => Run(_images.Count > 0 ? "photo-preview" : "website-preview")),
            ("refine", "Απάντηση / βελτίωση", () => Run("photo-refine")), ("recheck", "Επανέλεγχος", () => Run("photo-recheck")),
            ("apply", "Καταχώριση έτοιμων στοιχείων", Apply), ("defer", "Αργότερα αυτή η διευκρίνιση", () => Run("photo-defer")),
            ("resume", "Επανεξέταση εκκρεμών", () => Run("photo-resume")), ("cancel", "Ακύρωση εισαγωγής", () => Run("photo-cancel")),
            ("stop", "Διακοπή", () => { _job?.Cancel(); return Task.CompletedTask; })
        })
        {
            var button = Ui.Button(text, async () => { try { await action(); } catch (OperationCanceledException) { _status.Text = "Η εργασία διακόπηκε."; } });
            button.Margin = new Thickness(0, 0, 8, 8); _actions[key] = button; actions.Children.Add(button);
        }
        _prompt.TextChanged += (_, _) => UpdateActions(); _urls.TextChanged += (_, _) => UpdateActions();
        _window.Content = new ScrollViewer { Content = new StackPanel { Margin = new Thickness(20), Spacing = 12, Children =
        {
            new TextBlock { Text = "Ελέγξτε τις αντιστοιχίσεις πριν από την καταχώριση.", FontSize = 20, FontWeight = FontWeight.SemiBold },
            _files, _urls, _prompt, actions, _status, _previewView
        } } };
        services.RefreshRequested += DataChanged;
        _window.Closing += (_, _) => { _job?.Cancel(); SaveDraft(); services.RefreshRequested -= DataChanged; };
        RenderFiles(); Render();
        await _window.ShowFittedDialogAsync(services.Dialogs.Owner!);
    }

    private void DataChanged(object? sender, EventArgs e)
    {
        if (_preview is null || _ownRefresh) return;
        _stale = true; SaveDraft(); Render();
    }

    private async Task Pick()
    {
        var files = await services.Dialogs.OpenFilesAsync("Επιλογή έως 8 φωτογραφιών", ["*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif", "*.heic", "*.heif", "*.tif", "*.tiff"]);
        if (files.Count == 0) return;
        if (files.Count > 8) throw new InvalidOperationException("Επίλεξε έως 8 φωτογραφίες ανά εισαγωγή.");
        _images.Clear(); _images.AddRange(files); RenderFiles(); SaveDraft(); UpdateActions();
    }

    private void RenderFiles()
    {
        _files.Children.Clear();
        if (_images.Count == 0) _files.Children.Add(Ui.Secondary("Δεν επιλέχθηκαν φωτογραφίες."));
        foreach (var path in _images.ToArray())
        {
            var row = new WrapPanel { Children =
            {
                Ui.Button("Προβολή: " + Path.GetFileName(path), () => { OpenSource(path); return Task.CompletedTask; }),
                Ui.Button("Αφαίρεση", () => { if (_job is null) { _images.Remove(path); RenderFiles(); SaveDraft(); UpdateActions(); } return Task.CompletedTask; })
            } };
            _files.Children.Add(row);
        }
    }

    private static void OpenSource(string path)
    {
        if (!File.Exists(path) && (!Uri.TryCreate(path, UriKind.Absolute, out var uri) || uri.Scheme is not ("https" or "http")))
            throw new InvalidOperationException("Η πηγή δεν είναι διαθέσιμη.");
        Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
    }

    private string? ClarificationId()
    {
        var deferred = (_preview?["deferred_ids"] as JsonArray ?? []).Select(x => x?.ToString()).ToHashSet();
        return ScheduleData.Objects(_preview?["clarifications"]).Select(x => ScheduleData.S(x, "id")).FirstOrDefault(x => !deferred.Contains(x));
    }

    private async Task Run(string command)
    {
        if (_job is not null) return;
        if (command is not ("photo-preview" or "website-preview") && _preview is null) return;
        var payload = new JsonObject
        {
            ["origin"] = "app",
            ["prompt"] = _prompt.Text ?? "", ["images"] = new JsonArray(_images.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray()),
            ["urls"] = new JsonArray((_urls.Text ?? "").Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Select(x => (JsonNode?)JsonValue.Create(x)).ToArray()),
            ["model"] = services.Preferences.Get("assistant.model", ""), ["reasoning_effort"] = services.Preferences.Get("assistant.reasoning_effort", ""), ["service_tier"] = services.Preferences.Get("assistant.service_tier", "")
        };
        if (_preview is not null) payload["token"] = _preview["token"]?.DeepClone();
        if (command is "photo-refine" or "photo-defer") payload["clarification_id"] = ClarificationId();
        SaveDraft(); _job = new(); UpdateActions(); _status.Text = "Ανάγνωση και έλεγχος πηγής…";
        try
        {
            var result = await services.Engine.CodexAsync(command, payload, _job.Token);
            _status.Text = WorkspacePage.ResultMessage(result);
            var success = ScheduleData.S(result, "status") == "ok";
            if (result["preview"] is JsonObject preview) { _preview = preview.DeepClone().AsObject(); _stale = ScheduleData.B(result, "stale"); }
            else if (success && command is ("photo-apply" or "photo-cancel")) { _preview = null; _stale = false; }
            if (success && command is ("photo-refine" or "photo-preview" or "website-preview")) _prompt.Text = "";
            SaveDraft();
            if (ScheduleData.B(result, "saved")) { _ownRefresh = true; try { services.Refresh(); } finally { _ownRefresh = false; } }
            Render();
        }
        finally { _job.Dispose(); _job = null; UpdateActions(); }
    }

    private async Task Apply()
    {
        if (_preview is not null && !_stale && ScheduleData.I(_preview, "ready_count") > 0 &&
            await services.Dialogs.ConfirmAsync("Καταχώριση εισαγωγής", $"Να καταχωριστούν τα {ScheduleData.I(_preview, "ready_count")} έτοιμα στοιχεία;")) await Run("photo-apply");
    }

    private void SaveDraft()
    {
        services.Session["source_import_preview"] = _preview?.DeepClone();
        services.Session["source_import_stale"] = _stale;
        services.Session["source_import_images"] = new JsonArray(_images.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
        services.Session["source_import_urls"] = _urls.Text ?? ""; services.Session["source_import_prompt"] = _prompt.Text ?? "";
        services.SaveSession();
    }

    private void UpdateActions()
    {
        var idle = _job is null;
        foreach (var button in _actions.Values) button.IsEnabled = idle;
        _prompt.IsEnabled = _urls.IsEnabled = _files.IsEnabled = idle;
        if (_actions.Count == 0) return;
        _actions["stop"].IsEnabled = !idle;
        _actions["preview"].IsEnabled = idle && (_images.Count > 0 || !string.IsNullOrWhiteSpace(_urls.Text));
        foreach (var key in new[] { "refine", "recheck", "apply", "defer", "resume", "cancel" }) _actions[key].IsEnabled = idle && _preview is not null;
        _actions["refine"].IsEnabled &= !string.IsNullOrWhiteSpace(_prompt.Text);
        _actions["defer"].IsEnabled &= ClarificationId() is not null && string.IsNullOrWhiteSpace(_prompt.Text);
        _actions["resume"].IsEnabled &= ((_preview?["deferred_ids"] as JsonArray)?.Count ?? 0) > 0;
        _actions["apply"].IsEnabled &= !_stale && ScheduleData.I(_preview, "ready_count") > 0;
    }

    private void Render()
    {
        _previewView.Children.Clear(); UpdateActions(); if (_preview is null) return;
        _previewView.Children.Add(new TextBlock { Text = $"Έτοιμα: {_preview["ready_count"]} · Χρειάζονται διευκρίνιση: {_preview["review_count"]}", FontSize = 17 });
        if (_stale) _previewView.Children.Add(Ui.Secondary("Τα δεδομένα άλλαξαν. Κάνε επανέλεγχο πριν την καταχώριση."));
        var id = ClarificationId();
        var clarification = ScheduleData.Objects(_preview["clarifications"]).FirstOrDefault(x => ScheduleData.S(x, "id") == id);
        if (clarification is not null) _previewView.Children.Add(Ui.Card("Επόμενη διευκρίνιση", ReportView.Build(clarification)));
        foreach (var source in ScheduleData.Objects(_preview["sources"]))
        {
            var url = ScheduleData.S(source, "url");
            if (Uri.TryCreate(url, UriKind.Absolute, out var uri) && uri.Scheme is "https" or "http")
                _previewView.Children.Add(Ui.Button("Πηγή: " + url, () => { OpenSource(url); return Task.CompletedTask; }));
        }
        foreach (var key in new[] { "rows", "notices" })
            if (_preview[key] is { } value) _previewView.Children.Add(new Expander { Header = key == "rows" ? "Στοιχεία προς εισαγωγή" : "Παρατηρήσεις", Content = ReportView.Build(value), IsExpanded = key == "notices" || clarification is null, HorizontalAlignment = HorizontalAlignment.Stretch });
    }
}
