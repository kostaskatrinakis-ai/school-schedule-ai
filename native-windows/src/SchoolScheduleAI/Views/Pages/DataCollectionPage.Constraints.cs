using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Views.Controls;
using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private bool _hasAvailabilityChanges;
    private readonly ContentControl _constraintEditor = new();
    private Control BuildNativeConstraints()
    {
        _filter.Watermark = "Αναζήτηση κανόνα, ονόματος ή λεπτομέρειας"; _filter.TextChanged += (_, _) => RenderRows();
        var create = Ui.Button("Νέος περιορισμός", async () => { if (!await CanLeaveAsync()) return; await ConstraintWizardDialog.OpenAsync(_services, () => _school, LoadAsync, text => _status.Text = text); }); create.Content = NativeSymbols.Label("plus", "Νέος περιορισμός");
        Avalonia.Automation.AutomationProperties.SetAutomationId(create, "new-constraint-top");
        var reports = new Button { Content = "Εξαγωγή καταχωρίσεων ▾", Classes = { "export-action" } };
        var all = new MenuItem { Header = "Όλοι οι περιορισμοί και οι κανόνες πηγών" }; all.Click += async (_, _) => await ExportNativeConstraintReport(false);
        var filtered = new MenuItem { Header = "Με τα τρέχοντα φίλτρα της οθόνης" }; filtered.Click += async (_, _) => await ExportNativeConstraintReport(true);
        reports.Flyout = new MenuFlyout { ItemsSource = new[] { all, filtered } };
        var catalog = BuildConstraintCatalog();
        var toolbar = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto") };
        toolbar.Children.Add(NativeLayout.Intro("Περιορισμοί", "Διάλεξε κανόνα, σημείωσε ημέρες και ώρες και αποθήκευσε. Το REPORT εξηγεί τι τηρήθηκε στο αποθηκευμένο πρόγραμμα."));
        var transfers = NativeLayout.Row(ExcelActionsMenu.Create("constraints", ExportExcelAsync, async () => { if (await CanLeaveAsync()) await ImportExcelAsync(); }), reports);
        transfers.HorizontalAlignment = HorizontalAlignment.Right; Grid.SetColumn(transfers, 1); toolbar.Children.Add(transfers);
        return Ui.Scroller(new StackPanel { Spacing = 18, Children = {
            toolbar,
            BuildLessonSequenceShortcut(),
            Ui.Card("1. Επίλεξε εκπαιδευτικό", _teacherPickerHost, collapsible: true),
            Ui.Card("Άλλο σχολείο & μετακίνηση", _externalSchoolWorkspace, collapsible: true),
            Ui.Card("Όλοι οι τύποι περιορισμών εκπαιδευτικού", catalog, collapsible: true, initiallyExpanded: false),
            _constraintEditor,
            Ui.Card("Διαθεσιμότητα · ημέρες και ώρες", new StackPanel { Spacing = 12, Children = {
                _extraTools,
                new Expander { Header = "Μαθήματα, τμήματα και αίθουσες", Content = _otherConstraintTools, IsExpanded = false }
            } }, collapsible: true),
            Ui.Card("Πρόσθετοι κανόνες μαθημάτων, τμημάτων και αιθουσών", new StackPanel { Spacing = 12, Children = { BuildConstraintCatalog(false), create } }, collapsible: true, initiallyExpanded: false),
            Ui.Card("Περιορισμοί και προτιμήσεις", new StackPanel { Spacing = 12, Children = {
                ConstraintFilters(), _filter, new ScrollViewer { Content = _rows, MinHeight = 120, MaxHeight = 480 }
            } }, collapsible: true),
            Ui.Card("REPORT — τι καλύφθηκε και γιατί", BuildConstraintCoverageReport(), _constraintReportActions, collapsible: true),
            Ui.Card("Μαζική διαχείριση", Ui.Button("Εκκαθάριση καταχωρισμένων περιορισμών", ClearConstraintsSafelyAsync), collapsible: true, initiallyExpanded: false), _status
        } });
    }
    private Control NativeConstraintRow(JsonObject item, int index)
    {
        var active = new CheckBox { Content = "Ενεργός", IsChecked = !item.ContainsKey("is_enabled") || Bool(item["is_enabled"]) };
        var synchronizing = false;
        active.IsCheckedChanged += async (_, _) =>
        {
            if (synchronizing) return;
            var requested = active.IsChecked == true; active.IsEnabled = false;
            try
            {
                if (!await CanLeaveAsync()) return;
                EnsureNativeSaved(await _services.Engine.ControlAsync("edit-record", new() { ["kind"] = "constraints", ["original"] = item.DeepClone(), ["changes"] = new JsonObject { ["is_enabled"] = requested } }));
                _services.Refresh(); await LoadAsync();
            }
            catch (Exception ex) { await _services.Dialogs.ErrorAsync(ex.Message); }
            finally { synchronizing = true; active.IsChecked = !item.ContainsKey("is_enabled") || Bool(item["is_enabled"]); active.IsEnabled = true; synchronizing = false; }
        };
        async Task Edit() { if (_recordDraftDirty?.Invoke() == true && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθεί η τρέχουσα φόρμα;")) return; var entry = ConstraintEntryCatalog.Entries.FirstOrDefault(e => e.Scope == Text(item["scope"]) && e.Type == Text(item["constraint_type"])); _constraintEditor.Content = entry is null ? InlineRecordEditor(item) : BuildConstraintForm(entry, item); _constraintEditor.BringIntoView(); }
        var title = ConstraintEntryCatalog.Title(Text(item["scope"]), Text(item["constraint_type"])) + " · " +
            ConstraintTargetName(item) +
            (item["is_enabled"]?.ToString() == "false" ? " · Ανενεργός" : "");
        return new Expander { Header = new TextBlock { Text = title, TextWrapping = TextWrapping.Wrap }, IsExpanded = false,
            Content = new StackPanel { Spacing = 8, Children = {
                Ui.Secondary(ConstraintRuleDescription(item)), NativeLayout.Row(active,
                Ui.Button(!item.ContainsKey("is_hard") || Bool(item["is_hard"]) ? "Υποχρεωτικός" : "Προτίμηση · " + Text(item["weight"]), Edit),
                Ui.Button("Επεξεργασία", Edit), Ui.Button("Διαγραφή", async () => { if (!await CanLeaveAsync() || !await _services.Dialogs.ConfirmAsync("Διαγραφή περιορισμού", Summary(item))) return;
                    var current = await _services.Store.LoadAsync(); var rules = current["constraints"] as JsonArray ?? new JsonArray();
                    var saved = rules.OfType<JsonObject>().FirstOrDefault(r => Text(r["id"]) == Text(item["id"]));
                    if (saved is null || !JsonNode.DeepEquals(saved, item)) throw new InvalidOperationException("Ο κανόνας άλλαξε από άλλη ενέργεια. Φόρτωσε ξανά τη σελίδα.");
                    rules.Remove(saved); current["constraints"] = rules; await _services.Store.SaveAsync(current); _services.Refresh(); await LoadAsync(); }))
            } } };

    }
    private async Task ClearConstraintsSafelyAsync()
    {
        if (!await CanLeaveAsync() || !await _services.Dialogs.ConfirmAsync("Εκκαθάριση περιορισμών", "Να διαγραφούν όλοι οι καταχωρισμένοι περιορισμοί; Οι κανόνες που προέρχονται από μαθήματα, αίθουσες και γενικές ρυθμίσεις παραμένουν στην πηγή τους.")) return;
        var current = await _services.Store.LoadAsync(); current["constraints"] = new JsonArray();
        await _services.Store.SaveAsync(current); _services.Refresh(); await LoadAsync();
    }

    private string ConstraintTargetName(JsonObject item)
    {
        var scope = Text(item["scope"]);
        var target = Text(item[scope + "_id"]);
        if (target.Length > 0) return ScheduleData.Name(_school, scope + "s", target);
        if (item["teacher_ids"] is JsonArray teachers && teachers.Count > 0) return string.Join(", ", teachers.Select(id => ScheduleData.Name(_school, "teachers", Text(id))));
        if (item["subject_ids"] is JsonArray subjects && subjects.Count > 0) return string.Join(", ", subjects.Select(id => ScheduleData.Name(_school, "subjects", Text(id))));
        return ConstraintEntryCatalog.ScopeLabel(scope);
    }

    private async Task ExportNativeConstraintReport(bool filtered)
    {
        var path = await _services.Dialogs.SaveFileAsync("Αναφορά περιορισμών", "constraints-report.xlsx", ["*.xlsx"]); if (path is null) return;
        var rows = new JsonArray();
        foreach (var item in _items.OfType<JsonObject>().Where(item => !filtered || ConstraintFilterMatches(item) && SearchText(item, Summary(item)).Contains(_filter.Text ?? "", StringComparison.CurrentCultureIgnoreCase)))
            rows.Add(new JsonObject { ["title"] = ConstraintEntryCatalog.Title(Text(item["scope"]), Text(item["constraint_type"])), ["description"] = ConstraintRuleDescription(item), ["target"] = ConstraintTargetName(item), ["source"] = "Αποθηκευμένοι κανόνες", ["status"] = item["is_enabled"]?.ToString() == "false" ? "Ανενεργός" : "Ενεργός", ["strictness"] = !item.ContainsKey("is_hard") || Bool(item["is_hard"]) ? "Υποχρεωτικός" : "Προτίμηση", ["weight"] = Text(item["weight"]) });
        if (!filtered) foreach (var row in ConstraintSourceCatalog.Rows(_school)) rows.Add(row);
        EnsureNativeSaved(await _services.Engine.ControlAsync("export-constraints-report", new() { ["school_name"] = Text(_school["school_name"]), ["scope"] = filtered ? "Καταχωρισμένοι κανόνες με τα τρέχοντα φίλτρα (χωρίς κανόνες άλλων πηγών)" : "Όλοι οι κανόνες", ["rows"] = rows, ["output_path"] = path }));
    }
}
