using System.Globalization;
using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed class FetComparisonDialog : Window
{
    private readonly Func<string, JsonObject, CancellationToken, Task<JsonObject>> _control;
    private readonly TextBox _path = new() { Watermark = "Πλήρης διαδρομή προς το fet-cl.exe" };
    private readonly NumericUpDown _seconds = new() { Minimum = 1, Maximum = 60, Value = 15, Increment = 1, FormatString = "0", Width = 105 };
    private readonly TextBlock _status = new() { TextWrapping = TextWrapping.Wrap };
    private readonly StackPanel _results = new() { Spacing = 10 };
    private readonly StackPanel _options = new() { Spacing = 8 };
    private readonly ProgressBar _progress = new() { IsVisible = false, IsIndeterminate = true, Height = 4 };
    private readonly Button _close = new() { Content = "Κλείσιμο", IsCancel = true };
    private readonly Button _cancel = new() { Content = "Διακοπή", IsVisible = false };
    private readonly Button _accept;
    private CancellationTokenSource? _job;
    private string _comparisonId = "";
    private string _selected = "";
    private bool _saving;

    public static async Task<bool> ShowAsync(AppServices services, JsonObject school)
    {
        var configured = ScheduleData.S(school["solver_rules"], "fet_executable");
        var dialog = new FetComparisonDialog(configured, services.Engine.ControlAsync,
            () => services.Dialogs.OpenFileAsync("Επιλογή fet-cl.exe", ["*.exe"]));
        var saved = await dialog.ShowFittedDialogAsync<bool>(services.Dialogs.Owner!);
        if (saved) await FetWorkflow.SavedAsync(services, replacedSchool: false);
        return saved;
    }

    public FetComparisonDialog(string configured, Func<string, JsonObject, CancellationToken, Task<JsonObject>> control,
        Func<Task<string?>> pick)
    {
        _control = control;
        Title = "Σύγκριση λύσεων OR-Tools και FET";
        Width = 860;
        Height = 790;
        MinWidth = 550;
        MinHeight = 420;
        _path.Text = configured.StartsWith('/') ? "" : configured;
        AutomationProperties.SetName(_path, "Εκτελέσιμο FET");
        AutomationProperties.SetName(_seconds, "Δευτερόλεπτα ανά μηχανή");
        _accept = Ui.Button("Αποδοχή και αποθήκευση", AcceptAsync);
        _accept.Classes.Add("primary");
        _accept.IsEnabled = false;
        _close.Click += (_, _) => Close(false);
        _cancel.Click += (_, _) => _job?.Cancel();
        _path.PropertyChanged += (_, e) => { if (e.Property == TextBox.TextProperty) ClearResults(); };
        _seconds.ValueChanged += (_, _) => ClearResults();
        var browse = Ui.Button("Επιλογή .exe…", async () => { if (await pick() is { } file) _path.Text = file; });
        var compare = Ui.Button("Σύγκριση λύσεων", () => RunAsync(detect: false));
        compare.Classes.Add("primary");
        _options.Children.Add(_path);
        _options.Children.Add(NativeLayout.Row(Ui.Button("Εντοπισμός FET", () => RunAsync(detect: true)), browse,
            new TextBlock { Text = "Δευτ. ανά μηχανή", VerticalAlignment = VerticalAlignment.Center }, _seconds, compare));
        var body = new StackPanel { Spacing = 10, Children =
        {
            NativeLayout.Intro("OR-Tools και FET", "Οι δύο μηχανές δοκιμάζουν τα ίδια σχολικά δεδομένα με το ίδιο χρονικό όριο. Η σύγκριση δεν αλλάζει το αποθηκευμένο πρόγραμμα."),
            _options, _progress, _status, _results
        } };
        var footer = NativeLayout.Row(_cancel, _close, _accept);
        footer.HorizontalAlignment = HorizontalAlignment.Right;
        Grid.SetRow(footer, 1);
        Content = new Grid { RowDefinitions = new RowDefinitions("*,Auto"), RowSpacing = 12,
            Margin = new Thickness(22), Children = { Ui.Scroller(body), footer } };
        Closing += (_, e) => { if (_saving) e.Cancel = true; else _job?.Cancel(); };
    }

    private void ClearResults()
    {
        _comparisonId = _selected = "";
        _accept.IsEnabled = false;
        _results.Children.Clear();
        _status.Text = "";
    }

    private async Task RunAsync(bool detect)
    {
        if (_job is not null || _saving) return;
        ClearResults();
        using var job = new CancellationTokenSource();
        _job = job;
        _options.IsEnabled = false;
        _progress.IsVisible = _cancel.IsVisible = true;
        try
        {
            if (detect)
            {
                _status.Text = "Αναζήτηση του fet-cl.exe στον υπολογιστή…";
                var detected = await _control("detect-fet", new(), job.Token);
                job.Token.ThrowIfCancellationRequested();
                var executable = FetWorkflow.Text(detected, "executable");
                if (!FetWorkflow.Success(detected) || executable.Length == 0)
                {
                    _status.Text = FetWorkflow.Failure(detected, "Δεν βρέθηκε το FET. Επίλεξε χειροκίνητα το fet-cl.exe.");
                    return;
                }
                _path.Text = executable;
                _status.Text = $"Βρέθηκε το FET {FetWorkflow.Text(detected, "version")}. Πάτησε «Σύγκριση λύσεων» για έλεγχο και αναζήτηση.";
                return;
            }
            var seconds = (int)Math.Clamp(_seconds.Value ?? 15, 1, 60);
            var payload = new JsonObject { ["seconds"] = seconds };
            if (!string.IsNullOrWhiteSpace(_path.Text)) payload["executable"] = _path.Text.Trim();
            _status.Text = $"Έλεγχος συμβατότητας και αναζήτηση προγραμμάτων για έως {seconds} δευτερόλεπτα ανά μηχανή…";
            var reply = await _control("compare-fet", payload, job.Token);
            job.Token.ThrowIfCancellationRequested();
            if (FetWorkflow.Success(reply) && !FetWorkflow.Flag(reply, "saved")) Render(reply);
            else _status.Text = FetWorkflow.Failure(reply, "Η σύγκριση δεν ολοκληρώθηκε. Έλεγξε τη σύνδεση FET και τους κανόνες του σχολείου.");
        }
        catch (OperationCanceledException) { _status.Text = "Η αναζήτηση διακόπηκε. Το πρόγραμμα παρέμεινε ίδιο."; }
        catch (Exception ex) { ClearResults(); _status.Text = ex.Message; }
        finally
        {
            _job = null;
            _progress.IsVisible = _cancel.IsVisible = false;
            _options.IsEnabled = true;
        }
    }

    private void Render(JsonObject reply)
    {
        _comparisonId = FetWorkflow.Text(reply, "comparison_id");
        var rows = ScheduleData.Objects(reply["candidates"]).ToArray();
        if (_comparisonId.Length == 0 || rows.Length != 2 ||
            rows.Count(c => FetWorkflow.Text(c, "engine") == "ortools") != 1 ||
            rows.Count(c => FetWorkflow.Text(c, "engine") == "fet") != 1)
            throw new InvalidDataException("Δεν επιστράφηκαν δύο αναγνωρίσιμες λύσεις για σύγκριση. Επανάλαβε την αναζήτηση.");
        _status.Text = "Η σύγκριση ολοκληρώθηκε. Το πρόγραμμα παραμένει αμετάβλητο.";
        var candidates = rows.OrderBy(c => FetWorkflow.Text(c, "engine") == "fet").ToArray();
        var table = new Grid { ColumnDefinitions = new ColumnDefinitions("1.4*,*,*"), ColumnSpacing = 8, RowSpacing = 6 };
        void Row(string name, Func<JsonObject, Control> cell)
        {
            var row = table.RowDefinitions.Count;
            table.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
            var label = Ui.Secondary(name);
            label.VerticalAlignment = VerticalAlignment.Center;
            Grid.SetRow(label, row);
            table.Children.Add(label);
            for (var column = 0; column < candidates.Length; column++)
            {
                var content = cell(candidates[column]);
                Grid.SetRow(content, row);
                Grid.SetColumn(content, column + 1);
                table.Children.Add(content);
            }
        }
        static TextBlock Value(string text) => new() { Text = text, FontWeight = FontWeight.SemiBold, TextWrapping = TextWrapping.Wrap };
        Row("Μηχανή", c => Value(Label(c)));
        Row("Έλεγχος λύσης", c => Value(Selectable(c) ? "Έγκυρη" : "Χωρίς έγκυρη λύση"));
        Row("Κάλυψη ωρών", c => Value($"{Number(c, "covered")} / {Number(c, "total")}"));
        Row("Κενά εκπαιδευτικών", c => Value(Number(c, "gaps")));
        Row("Χρόνος επίλυσης", c => Value(Number(c, "seconds", " δευτ.")));
        Row("Παραβιάσεις υποχρεωτικών κανόνων", c => Value(Number(c, "hard_errors")));
        Row("Ικανοποίηση προτιμήσεων", c => Value(Number(c, "preference_percent", "%")));
        Row("Βαθμοί προτιμήσεων", c => Value(Number(c, "preference_score")));
        Row("Επιλογή για αποδοχή", c =>
        {
            var choice = new RadioButton { GroupName = _comparisonId, Content = Label(c), IsEnabled = Selectable(c) };
            choice.IsCheckedChanged += (_, _) =>
            {
                if (choice.IsChecked != true || !choice.IsEnabled || !Selectable(c)) return;
                _selected = FetWorkflow.Text(c, "engine");
                _accept.IsEnabled = _comparisonId.Length > 0;
            };
            return choice;
        });
        _results.Children.Add(Ui.Card("Αποτελέσματα", table));
        if (FetWorkflow.Text(reply, "summary") is { Length: > 0 } summary)
            _results.Children.Add(Ui.Card("Εξήγηση του τοπικού βοηθού",
                new TextBlock { Text = summary, TextWrapping = TextWrapping.Wrap }));
        _results.Children.Add(Ui.Secondary("Η παύλα σημαίνει ότι δεν υπάρχει διαθέσιμη μέτρηση. Οι βαθμοί προτιμήσεων μπορεί να είναι αρνητικοί. Υψηλότερη βαθμολογία σημαίνει καλύτερη κάλυψη."));
        foreach (var c in candidates)
            if (FetWorkflow.Text(c, "details") is { Length: > 0 } details)
                _results.Children.Add(Ui.Secondary($"{Label(c)} · {details}"));
        foreach (var warning in FetWorkflow.Lines(reply, "warnings")) _results.Children.Add(Ui.Secondary(warning));
        _results.Children.Add(new TextBlock { TextWrapping = TextWrapping.Wrap, Text = candidates.Any(Selectable)
            ? "Η αποδοχή αντικαθιστά το εβδομαδιαίο πρόγραμμα μετά από νέο έλεγχο και αντίγραφο ασφαλείας. Η προεπιλεγμένη μηχανή παραμένει ίδια."
            : "Δεν υπάρχει πλήρης, ελεγμένη λύση για αποδοχή." });
    }

    private static string Label(JsonObject candidate) => FetWorkflow.Text(candidate, "engine") == "fet" ? "FET" : "OR-Tools";
    private static string Number(JsonObject candidate, string key, string suffix = "") =>
        double.TryParse(candidate[key]?.ToJsonString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var value) && double.IsFinite(value)
            && (key != "preference_percent" || value is >= 0 and <= 100)
            ? value.ToString("0.##", CultureInfo.GetCultureInfo("el-GR")) + suffix : "—";
    private static bool Selectable(JsonObject candidate) =>
        FetWorkflow.Flag(candidate, "feasible") && ScheduleData.I(candidate, "hard_errors", -1) == 0 &&
        ScheduleData.I(candidate, "total") > 0 && ScheduleData.I(candidate, "covered", -1) == ScheduleData.I(candidate, "total");

    private async Task AcceptAsync()
    {
        if (_saving || _job is not null || _comparisonId.Length == 0 || _selected is not ("ortools" or "fet")) return;
        var request = new JsonObject { ["comparison_id"] = _comparisonId, ["engine"] = _selected };
        _saving = true;
        _results.IsEnabled = _accept.IsEnabled = _options.IsEnabled = _close.IsEnabled = false;
        _progress.IsVisible = true;
        _status.Text = "Επανέλεγχος και αποθήκευση της επιλεγμένης λύσης…";
        var saved = false;
        try
        {
            var reply = await _control("accept-fet-comparison", request, CancellationToken.None);
            saved = FetWorkflow.Success(reply) && FetWorkflow.Flag(reply, "saved");
            if (!saved) _status.Text = FetWorkflow.Failure(reply, "Η λύση δεν αποθηκεύτηκε.");
        }
        catch (Exception ex) { _status.Text = ex.Message; }
        finally
        {
            _saving = _progress.IsVisible = false;
            _options.IsEnabled = _close.IsEnabled = true;
        }
        if (saved) Close(true);
        else
        {
            _comparisonId = _selected = "";
            _results.Children.Clear();
            _results.IsEnabled = true;
            _status.Text += "\nΕπανάλαβε τη σύγκριση πριν επιλέξεις λύση.";
        }
    }
}
