using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed class FetImportDialog : Window
{
    private readonly Func<string, JsonObject, CancellationToken, Task<JsonObject>> _control;
    private readonly string _path;
    private readonly CancellationTokenSource _preview;
    private readonly StackPanel _report = new() { Spacing = 12 };
    private readonly TextBlock _status = new() { TextWrapping = TextWrapping.Wrap };
    private readonly ProgressBar _progress = new() { IsIndeterminate = true, Height = 4 };
    private readonly CheckBox _confirm = new()
    {
        Content = new TextBlock
        {
            Text = "Έλεγξα την προεπισκόπηση και συμφωνώ να αντικατασταθούν τα τρέχοντα δεδομένα του σχολείου.",
            TextWrapping = TextWrapping.Wrap
        },
        IsEnabled = false
    };
    private readonly Button _apply;
    private readonly Button _cancel = new() { Content = "Ακύρωση", IsCancel = true };
    private string _token = "";
    private bool _saving;

    public static async Task<bool> ShowAsync(AppServices services, CancellationToken token = default)
    {
        var file = await services.Dialogs.OpenFileAsync("Επιλογή αρχείου FET για προεπισκόπηση", ["*.fet"]);
        if (file is null || token.IsCancellationRequested) return false;
        var dialog = new FetImportDialog(file, services.Engine.ControlAsync, token);
        var saved = await dialog.ShowFittedDialogAsync<bool>(services.Dialogs.Owner!);
        if (saved) await FetWorkflow.SavedAsync(services, replacedSchool: true);
        return saved;
    }

    public FetImportDialog(string path, Func<string, JsonObject, CancellationToken, Task<JsonObject>> control,
        CancellationToken token = default)
    {
        _path = path;
        _control = control;
        _preview = CancellationTokenSource.CreateLinkedTokenSource(token);
        Title = "Προεπισκόπηση εισαγωγής FET";
        Width = 750;
        Height = 650;
        MinWidth = 480;
        MinHeight = 420;
        _apply = Ui.Button("Αντικατάσταση και εισαγωγή", ApplyAsync);
        _apply.IsEnabled = false;
        _apply.Classes.Add("destructive");
        _confirm.IsCheckedChanged += (_, _) => _apply.IsEnabled = CanApply;
        _cancel.Click += (_, _) => Close(false);
        var body = new StackPanel { Spacing = 12, Children =
        {
            NativeLayout.Intro("Εισαγωγή FET", Path.GetFileName(path)), _report,
            Ui.Secondary("Πριν από την αντικατάσταση δημιουργείται αυτόματο αντίγραφο ασφαλείας. Αν αποτύχει η δημιουργία του ή αλλάξουν τα δεδομένα, η εισαγωγή σταματά."),
            _confirm, _progress, _status
        } };
        var footer = NativeLayout.Row(_cancel, _apply);
        footer.HorizontalAlignment = HorizontalAlignment.Right;
        Grid.SetRow(footer, 1);
        Content = new Grid { RowDefinitions = new RowDefinitions("*,Auto"), RowSpacing = 14,
            Margin = new Thickness(22), Children = { Ui.Scroller(body), footer } };
        Opened += async (_, _) => await PreviewAsync();
        Closing += (_, e) => { if (_saving) e.Cancel = true; };
        Closed += (_, _) => { _preview.Cancel(); _preview.Dispose(); };
    }

    private bool CanApply => !_saving && !_preview.IsCancellationRequested && _token.Length > 0 && _confirm.IsChecked == true;

    private async Task PreviewAsync()
    {
        _status.Text = "Έλεγχος αρχείου και συνοδευτικών δεδομένων…";
        try
        {
            var reply = await _control("preview-fet", new() { ["path"] = _path }, _preview.Token);
            if (_preview.IsCancellationRequested) return;
            var summary = FetWorkflow.Text(reply, "summary");
            if (summary.Length > 0)
                _report.Children.Add(Ui.Card("Τι θα αλλάξει", new TextBlock { Text = summary, TextWrapping = TextWrapping.Wrap }));
            foreach (var (key, heading) in new[] { ("warnings", "Σημεία προσοχής"), ("blocking_issues", "Τι εμποδίζει την εισαγωγή") })
            {
                var lines = FetWorkflow.Lines(reply, key);
                if (lines.Length > 0)
                    _report.Children.Add(Ui.Card(heading, Ui.Secondary("• " + string.Join("\n• ", lines))));
            }
            if (FetWorkflow.Success(reply) && FetWorkflow.Flag(reply, "can_import") && !FetWorkflow.Flag(reply, "saved") &&
                reply["blocking_issues"] is null or JsonArray { Count: 0 } && summary.Length > 0 && reply["counts"] is JsonObject { Count: > 0 })
                _token = FetWorkflow.Text(reply, "preview_token");
            _confirm.IsEnabled = _token.Length > 0;
            _status.Text = _confirm.IsEnabled ? "Δεν έχει γίνει ακόμη καμία αλλαγή." :
                FetWorkflow.Failure(reply, "Η εισαγωγή δεν είναι διαθέσιμη για αυτή την προεπισκόπηση.");
        }
        catch (OperationCanceledException) { _status.Text = "Ο έλεγχος ακυρώθηκε."; }
        catch (Exception ex) { _status.Text = ex.Message; }
        finally { _progress.IsVisible = false; }
    }

    private async Task ApplyAsync()
    {
        if (!CanApply) return;
        var request = new JsonObject { ["path"] = _path, ["preview_token"] = _token, ["confirm"] = true };
        _token = "";
        _saving = true;
        _cancel.IsEnabled = _apply.IsEnabled = _confirm.IsEnabled = false;
        _progress.IsVisible = true;
        _status.Text = "Επανέλεγχος, δημιουργία αντιγράφου ασφαλείας και εισαγωγή…";
        var saved = false;
        try
        {
            // Do not let closing the assistant interrupt the backup/write transaction.
            var reply = await _control("import-fet", request, CancellationToken.None);
            saved = FetWorkflow.Success(reply) && FetWorkflow.Flag(reply, "saved");
            if (!saved) _status.Text = FetWorkflow.Failure(reply, "Η εισαγωγή δεν ολοκληρώθηκε.");
        }
        catch (Exception ex) { _status.Text = ex.Message; }
        finally
        {
            _saving = false;
            _progress.IsVisible = false;
            _cancel.IsEnabled = true;
        }
        if (saved) Close(true);
        else
        {
            _confirm.IsChecked = false;
            _cancel.Content = "Κλείσιμο";
            _status.Text += "\nΓια νέα προσπάθεια άνοιξε ξανά την προεπισκόπηση.";
            _status.BringIntoView();
        }
    }
}
