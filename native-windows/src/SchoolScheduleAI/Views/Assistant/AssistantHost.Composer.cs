using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using SchoolScheduleAI.Views.Pages;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace SchoolScheduleAI.Views.Assistant;

public sealed partial class AssistantHost
{
    private readonly StackPanel _composerSurface = new() { Spacing = 10 };
    private readonly CheckBox _websiteImport = new() { Content = "Καταχώριση από ιστοσελίδα", IsChecked = true };
    private readonly CheckBox _photoImport = new() { Content = "Καταχώριση από φωτογραφία", IsChecked = true };
    private Button? _sendButton, _attachButton, _dictateButton;
    private Control Composer()
    {
        _attachButton = RoundButton("+", "Attach", AttachFiles);
        _dictateButton = RoundButton("🎙", "Ελληνική υπαγόρευση", () => { ToggleDictation(); UpdateComposerState(); return Task.CompletedTask; });
        _sendButton = RoundButton("↑", "Αποστολή μηνύματος", async () => { if (_thinking) Cancel(); else await SendCurrent(); });
        AutomationProperties.SetAutomationId(_composer, "assistant-composer"); AutomationProperties.SetName(_composer, "Μήνυμα Assistant");
        AutomationProperties.SetAutomationId(_sendButton, "assistant-send"); _composer.Watermark = "Μήνυμα · Περιγράψτε το αίτημά σας..."; _composer.MinHeight = 68; _composer.MaxHeight = 150; _composer.FontSize = 18; _composer.CornerRadius = new CornerRadius(22);
        var row = new Grid { ColumnDefinitions = new ColumnDefinitions("Auto,Auto,*,Auto"), ColumnSpacing = 10 };
        Control[] controls = [_attachButton, _dictateButton, _composer, _sendButton];
        for (var index = 0; index < controls.Length; index++) { Grid.SetColumn(controls[index], index); controls[index].VerticalAlignment = VerticalAlignment.Bottom; row.Children.Add(controls[index]); }
        var attachments = new ScrollViewer { Content = _attachmentList, HorizontalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto, VerticalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Disabled, MaxHeight = 70 };
        _composerSurface.Children.Add(attachments); _composerSurface.Children.Add(_websiteImport); _composerSurface.Children.Add(_photoImport); _composerSurface.Children.Add(row); UpdateComposerState(); return _composerSurface;
    }
    private void UpdateComposerState()
    {
        _websiteImport.IsVisible = Regex.IsMatch(_composer.Text ?? "", @"https?://\S+");
        _photoImport.IsVisible = _attachments.Any(a => IsAssistantImagePath(a.Path));
        _photoImport.IsEnabled = _websiteImport.IsEnabled = !_thinking;
        if (_attachButton is null || _dictateButton is null || _sendButton is null) return;
        _attachButton.IsEnabled = _dictateButton.IsEnabled = !_thinking;
        _dictateButton.Content = NativeSymbols.Icon(_dictation.IsListening ? "stop" : "microphone", 20, new Avalonia.Media.SolidColorBrush(Avalonia.Media.Color.Parse("#D9861D")));
        _attachButton.Content = NativeSymbols.Icon("attach", 20, new Avalonia.Media.SolidColorBrush(Avalonia.Media.Color.Parse("#D9861D")));
        _sendButton.Content = _thinking ? "■" : "↑";
        AutomationProperties.SetName(_sendButton, _thinking ? "Ακύρωση απάντησης" : "Αποστολή μηνύματος");
        _sendButton.IsEnabled = _thinking || !string.IsNullOrWhiteSpace(_composer.Text) || _attachments.Count > 0;
    }
    private Control SourcePreviewCard(JsonObject preview)
    {
        var body = new StackPanel { Spacing = 10 };
        var stale = ScheduleData.B(_services.Session, "source_import_stale");
        body.Children.Add(Ui.Secondary($"Έτοιμα: {ScheduleData.I(preview, "ready_count")} · Χρειάζονται διευκρίνιση: {ScheduleData.I(preview, "review_count")}"));
        if (stale) body.Children.Add(Ui.Secondary("Τα δεδομένα άλλαξαν. Κάνε επανέλεγχο πριν την καταχώριση."));
        var clarification = ScheduleData.Objects(preview["clarifications"]).FirstOrDefault(c => ScheduleData.S(c, "id") == SourceClarificationId(preview));
        if (clarification is not null) body.Children.Add(ReportView.Build(clarification));
        if (preview["rows"] is JsonNode rows) body.Children.Add(new Expander { Header = "Στοιχεία προς εισαγωγή", Content = ReportView.Build(rows), HorizontalAlignment = HorizontalAlignment.Stretch });
        foreach (var key in new[] { "notices", "warnings", "errors", "sources" })
            if (preview[key] is JsonArray { Count: > 0 } details) body.Children.Add(ReportView.Build(new JsonObject { [key] = details.DeepClone() }));
        Button CommandButton(string title, string command)
        {
            var button = Ui.Button(title, async () =>
            {
                if (_sendCts is not null) return;
                _sendCts = new CancellationTokenSource(); _thinking = true; RenderMessages();
                try { var message = await RunSourceImportCommand(command, "", _sendCts.Token); PostStatus(message); }
                catch (OperationCanceledException) { PostStatus("Η εισαγωγή ακυρώθηκε."); }
                catch (Exception ex) { PostStatus(ex.Message); }
                finally { _sendCts.Dispose(); _sendCts = null; _thinking = false; RenderMessages(); await SaveCurrentStateAsync(); }
            });
            button.IsEnabled = !_thinking && (command != "photo-apply" || !stale && ScheduleData.I(preview, "ready_count") > 0); return button;
        }
        body.Children.Add(NativeLayout.Row(CommandButton("Καταχώριση έτοιμων", "photo-apply"), CommandButton("Αργότερα", "photo-defer"), CommandButton("Επανέλεγχος", "photo-recheck"), CommandButton("Επανεξέταση εκκρεμών", "photo-resume"), CommandButton("Ακύρωση εισαγωγής", "photo-cancel")));
        return Ui.Card("Προεπισκόπηση εισαγωγής", body);
    }
}
