using System.Text.Json.Nodes;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private readonly ContentControl _schoolSettings = new();
    private readonly ContentControl _sectionEntry = new();
    private readonly ContentControl _roomCard = new();
    private readonly ContentControl _groupEntry = new();
    private Control? _sectionSegments;
    private string _sectionKind = "general";

    private Control BuildNativeSections()
    {
        var panel = new StackPanel { Spacing = 22, Children = { NativeLayout.Intro("Τμήματα & Δομή", "Σχολείο, τμήματα και αίθουσες — όλα τα βασικά σε μία οθόνη."), _schoolSettings } };
        _sectionEntry.Content = _inlineForm;
        var body = new StackPanel { Spacing = 14, Children = {
            RecordTransferBar("sections", "τμημάτων"), new Separator(),
            (_sectionSegments = NativeLayout.Segments([("general", "Βασικό τμήμα"), ("split", "Χωρισμός τμήματος"), ("combined", "Σύνθεση τμημάτων")], "general", async value =>
            {
                if (!await ConfirmInlineDiscardAsync()) return;
                _sectionKind = value; _sectionEntry.Content = null; Ui.Detach(_inlineForm); Ui.Detach(_groupEntry);
                _sectionEntry.Content = value == "general" ? _inlineForm : _groupEntry;
                if (value != "general") _groupEntry.Content = SchoolStructureTools.NativeGroups(_services, () => _school, LoadAsync, value == "split");
            })), _sectionEntry, new Separator(), _nativeTable } };
        panel.Children.Add(Ui.Card("Τμήματα", body, CollectionExcelMenu("sections"), collapsible: true)); panel.Children.Add(_roomCard); panel.Children.Add(_status);
        return Ui.Scroller(panel);
    }

    private Control RecordTransferBar(string key, string noun)
    {
        var clear = Ui.Button("Εκκαθάριση " + noun, async () =>
        {
            if (!await _services.Dialogs.ConfirmAsync("Εκκαθάριση " + noun, "Να διαγραφούν όλες οι εγγραφές και οι συσχετίσεις τους;")) return;
            if (key == _jsonKey) { _items = []; await SaveAsync(); return; }
            var result = await _services.Engine.ControlAsync("bulk-save-rooms", new() { ["rooms"] = new JsonArray(), ["expected_revision"] = _school["_native_expected_revision"]?.DeepClone() });
            EnsureNativeSaved(result); _services.Refresh(); await LoadAsync();
        });
        clear.Classes.Add("destructive");
        return new StackPanel { Spacing = 10, Children = { clear, Ui.Secondary("Μπορείς επίσης να στείλεις Excel στον AI assistant με επισύναψη για εισαγωγή " + noun + ".") } };
    }

    private Control CollectionExcelMenu(string key) => ExcelActionsMenu.Create(key,
        () => TransferCollectionAsync(key, false), () => TransferCollectionAsync(key, true));

    private async Task TransferCollectionAsync(string key, bool import)
    {
        if (key == _jsonKey) { if (import) await ImportExcelAsync(); else await ExportExcelAsync(); return; }
        if (import)
        {
            var path = await _services.Dialogs.OpenFileAsync("Εισαγωγή Excel", ["*.xlsx"]); if (path is null) return;
            EnsureNativeSaved(await _services.Engine.ControlAsync("import-excel", new() { ["kind"] = key, ["input_path"] = path })); await LoadAsync();
        }
        else
        {
            var path = await _services.Dialogs.SaveFileAsync("Εξαγωγή Excel", key + ".xlsx"); if (path is null) return;
            EnsureNativeSaved(await _services.Engine.ControlAsync("export-excel", new() { ["kind"] = key, ["output_path"] = path }));
        }
    }

    private void RenderNativeSections()
    {
        var schoolControls = new StackPanel { Spacing = 14 };
        schoolControls.Children.Add(SchoolTypeCard.Create(_services, _school, LoadAsync, ConfirmInlineDiscardAsync));
        var gel = ScheduleData.IsGel(_school);
        if (_sectionSegments != null) _sectionSegments.IsVisible = !gel;
        if (gel)
        {
            schoolControls.Children.Add(GelGroupsDialog.GroupsCard(_services, _school, LoadAsync, ConfirmInlineDiscardAsync));
            if (_sectionKind != "general")
            {
                _sectionKind = "general";
                Ui.Detach(_inlineForm);
                _sectionEntry.Content = _inlineForm;
                if (_sectionSegments != null) NativeLayout.SelectSegment(_sectionSegments, "general");
            }
        }
        schoolControls.Children.Add(SchoolStructureTools.NativeSchool(_services, _school, LoadAsync));
        _schoolSettings.Content = schoolControls;
        _roomCard.Content = BuildNativeRooms();
        if (_sectionKind != "general") _groupEntry.Content = SchoolStructureTools.NativeGroups(_services, () => _school, LoadAsync, _sectionKind == "split");
        if (_items.Count == 0) { _nativeTable.Content = NativeLayout.Empty("Δεν υπάρχουν τμήματα ακόμη", "Πρόσθεσε το πρώτο σου τμήμα παραπάνω."); return; }
        var table = NativeLayout.Table(_items.OfType<JsonObject>(),
            ("Διόρθωση", .65, item => Ui.Button("Διόρθωση", async () =>
            {
                if (!await ConfirmInlineDiscardAsync()) return;
                if (!ScheduleData.IsGelGroup(_school, item)) ResetInlineForm(item, _items.IndexOf(item));
                else if (await GelGroupsDialog.ShowAsync(_services, _school, item)) await LoadAsync();
            })),
            ("Τμήμα", 2, item => NativeLayout.Cell(Text(item["name"]))),
            ("Τάξη", .6, item => NativeLayout.Cell(Text(item["grade"]) switch { "1" => "Α΄", "2" => "Β΄", "3" => "Γ΄", var x => x })),
            ("Μαθητές", .7, item => NativeLayout.Cell(Text(item["student_count"] ?? item["count"]))),
            ("Υπεύθυνος", 1.5, item => NativeLayout.Cell(EntityName("teachers", Text(item["responsible_teacher_id"])))),
            ("Ενέργεια", .7, item => ScheduleData.IsGelGroup(_school, item) ? NativeLayout.Cell("Ομάδα ΓΕΛ") : NativeDeleteButton("section", item)));
        table.MinHeight = 360; table.MaxHeight = 780; table.Height = Math.Clamp(_items.Count * 38 + 48, 360, 780);
        table.SelectionChanged += async (_, _) => { if (table.SelectedItem is JsonObject item && !ScheduleData.IsGelGroup(_school, item) && await ConfirmInlineDiscardAsync()) ResetInlineForm(item, _items.IndexOf(item)); };
        _nativeTable.Content = new Expander { Header = $"Καταχωρημένα τμήματα · {_items.Count}", IsExpanded = true, HorizontalContentAlignment = HorizontalAlignment.Stretch, Content = table };
    }

    private Button NativeDeleteButton(string entity, JsonObject item)
    {
        var button = Ui.Button("Αφαίρεση " + Text(item["name"]), async () =>
        {
            if (!await _services.Dialogs.ConfirmAsync("Αφαίρεση", $"Να αφαιρεθεί «{Text(item["name"])}»;")) return;
            EnsureNativeSaved(await _services.Engine.ControlAsync("apply-intent", new() { ["assistant_text"] = "Αφαίρεση από φόρμα", ["needs_clarification"] = false, ["actions"] = new JsonArray(new JsonObject { ["action_type"] = "delete_" + entity, [entity] = new JsonObject { ["id"] = Text(item["id"]) } }) }));
            _services.Refresh(); await LoadAsync();
        });
        button.Content = NativeSymbols.Icon("trash", 16, Avalonia.Media.Brushes.IndianRed); return button;
    }
}
