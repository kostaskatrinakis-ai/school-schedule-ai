using System.Text.Json;
using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private bool UsesNativeRecords => _jsonKey is "teachers" or "subjects" or "sections";
    private readonly ContentControl _inlineForm = new();
    private Dictionary<string, Control> _inlineEditors = new();
    private JsonObject _inlineOriginal = new();
    private string _inlineBaseline = "";
    private int _editingIndex = -1;
    private readonly ContentControl _nativeTable = new();

    private Control BuildNativeRecords()
    {
        if (_jsonKey == "sections") return BuildNativeSections();
        var description = _jsonKey == "teachers"
            ? "Ονοματεπώνυμο, ειδικότητα και ωράριο — προσθήκη και αφαίρεση με απλές κινήσεις."
            : "Διάλεξε τάξη για να δεις ποια μαθήματα γίνονται και πόσες ώρες έχει το καθένα — η βάση για το εβδομαδιαίο πρόγραμμα. Πιο κάτω προσθέτεις ή αφαιρείς μαθήματα.";
        var page = new StackPanel { Spacing = 22 };
        page.Children.Add(new StackPanel { Spacing = 6, Children = { new TextBlock { Text = _title, Classes = { "heading" } }, new TextBlock { Text = description, Classes = { "workspace-copy" } } } });
        if (_jsonKey == "subjects") page.Children.Add(_extraTools);
        var body = new StackPanel { Spacing = 14 };
        var clearTitle = _jsonKey == "teachers" ? "Εκκαθάριση εκπαιδευτικών" : "Εκκαθάριση μαθημάτων";
        var clear = Ui.Button(clearTitle, ClearAllAsync); clear.Content = NativeSymbols.Label("trash", clearTitle); clear.Classes.Add("destructive"); body.Children.Add(clear);
        body.Children.Add(Ui.Secondary(_jsonKey == "teachers"
            ? "Μπορείς επίσης να στείλεις Excel στον AI assistant με επισύναψη και αίτημα όπως «βάλε αυτούς τους καθηγητές»."
            : "Μπορείς επίσης να στείλεις Excel στον AI assistant με επισύναψη και αίτημα όπως «βάλε αυτά τα μαθήματα»."));
        body.Children.Add(new Separator()); body.Children.Add(_inlineForm); body.Children.Add(new Separator()); body.Children.Add(_nativeTable);
        page.Children.Add(Ui.Card(_title, body, ExcelActionsMenu.Create(_jsonKey, ExportExcelAsync, ImportExcelAsync), collapsible: _jsonKey == "subjects")); page.Children.Add(_status);
        return Ui.Scroller(page);
    }

    private void ResetInlineForm(JsonObject? record = null, int index = -1)
    {
        if (_jsonKey == "sections" && index >= 0)
        {
            _sectionKind = "general"; _sectionEntry.Content = null; Ui.Detach(_inlineForm); _sectionEntry.Content = _inlineForm;
            if (_sectionSegments is not null) NativeLayout.SelectSegment(_sectionSegments, "general");
        }
        _editingIndex = index;
        _inlineOriginal = (record ?? DefaultObject()).DeepClone().AsObject();
        if (_jsonKey == "sections") { _inlineOriginal["count"] = record?["student_count"]?.DeepClone() ?? record?["count"]?.DeepClone() ?? JsonValue.Create(25); _inlineOriginal["grade"] ??= "1"; }
        _inlineEditors = new();
        var fields = _jsonKey == "sections" ? new[] { "name", "grade", "count", "responsible_teacher_id" } : _jsonKey == "teachers" ? new[] { "name", "specialty", "max_weekly_hours", "is_special_education" } : new[] { "name", "is_lab", "required_room_id" };
        var row = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var field in fields)
        {
            var editor = EditorFor(field, _inlineOriginal[field]);
            AutomationProperties.SetName(editor, Label(field));
            AutomationProperties.SetAutomationId(editor, $"{_jsonKey}-{field}");
            if (editor is CheckBox check) { check.Content = field == "is_lab" ? "Εργαστήριο" : "Ειδικής Αγωγής"; check.Margin = new Thickness(8, 0); }
            else
            {
                editor.Width = field is "max_weekly_hours" or "count" ? 110 : field == "name" ? 260 : 240;
                editor.Margin = new Thickness(0, 0, 12, 8);
                if (editor is TextBox text) text.Watermark = _jsonKey == "teachers" ? "Ονοματεπώνυμο" : "Όνομα μαθήματος";
            }
            if (editor is NumericUpDown hours) { hours.Minimum = field == "count" ? 0 : 1; hours.Maximum = field == "count" ? 1000 : 40; }
            _inlineEditors[field] = editor;
            if (field is "max_weekly_hours" or "count" or "grade" or "responsible_teacher_id") row.Children.Add(new StackPanel { Spacing = 3, Children = { Ui.Secondary(_jsonKey == "teachers" && field == "max_weekly_hours" ? "Ώρες στο σχολείο μας" : Label(field)), editor } });
            else row.Children.Add(editor);
        }
        var save = Ui.Button(index < 0 ? "Προσθήκη" : "Αποθήκευση αλλαγών", SaveInlineAsync); save.Classes.Add("primary"); row.Children.Add(save);
        var panel = new StackPanel { Spacing = 10 };
        if (index >= 0) panel.Children.Add(new TextBlock { Text = $"Επεξεργασία: {Text(record?["name"])}", FontWeight = FontWeight.SemiBold });
        panel.Children.Add(row);
        if (_jsonKey == "sections" && Bool(_inlineOriginal["is_teaching_group"])) panel.Children.Add(GroupEditFields());
        if (_jsonKey == "subjects") panel.Children.Add(Ui.Secondary("Η υποχρεωτική αίθουσα ισχύει για όλες τις υπάρχουσες και μελλοντικές αναθέσεις. Για νέα αίθουσα μαζί με το μάθημα, επίλεξε Περιορισμοί → Νέος περιορισμός → Μάθημα μόνο σε συγκεκριμένη αίθουσα."));
        if (index >= 0 || _jsonKey == "subjects") panel.Children.Add(Ui.Button(index >= 0 ? "Ακύρωση επεξεργασίας" : "Καθαρισμός νέου μαθήματος", async () => { if (await ConfirmInlineDiscardAsync()) ResetInlineForm(); }));
        _inlineForm.Content = panel;
        _inlineBaseline = JsonSerializer.Serialize(ReadEditors(_inlineEditors, _inlineOriginal));
        if (_inlineEditors["name"] is TextBox name)
        {
            void Validate() => save.IsEnabled = !string.IsNullOrWhiteSpace(name.Text);
            name.TextChanged += (_, _) => Validate(); Validate();
        }
    }

    private bool InlineDirty() => UsesNativeRecords && _inlineEditors.Count > 0 && JsonSerializer.Serialize(ReadEditors(_inlineEditors, _inlineOriginal)) != _inlineBaseline;
    private Task<bool> ConfirmInlineDiscardAsync() => !InlineDirty() ? Task.FromResult(true) : _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθούν οι αλλαγές της φόρμας;");

    private async Task SaveInlineAsync()
    {
        var record = ReadEditors(_inlineEditors, _inlineOriginal);
        if (string.IsNullOrWhiteSpace(Text(record["name"]))) return;
        if (_editingIndex >= 0)
        {
            var result = await _services.Engine.ControlAsync("edit-record", new() { ["kind"] = _jsonKey, ["original"] = _inlineOriginal.DeepClone(), ["changes"] = record });
            EnsureNativeSaved(result);
        }
        else
        {
            var entity = _jsonKey switch { "teachers" => "teacher", "sections" => "section", _ => "subject" };
            var result = await _services.Engine.ControlAsync("apply-intent", new()
            {
                ["assistant_text"] = "Προσθήκη από τη φόρμα", ["needs_clarification"] = false,
                ["actions"] = new JsonArray(new JsonObject { ["action_type"] = "create_" + entity, [entity] = record })
            });
            EnsureNativeSaved(result);
        }
        _inlineBaseline = JsonSerializer.Serialize(record); _services.Refresh(); await LoadAsync();
    }

    private static void EnsureNativeSaved(JsonObject result)
    {
        if (result["status"]?.ToString() == "error" || result["errors"] is JsonArray { Count: > 0 } || result["needs_clarification"]?.ToString().Equals("true", StringComparison.OrdinalIgnoreCase) == true)
            throw new InvalidOperationException(result["errors"]?.ToJsonString() ?? result["clarification_question"]?.ToString() ?? result["message"]?.ToString() ?? "Η αποθήκευση δεν ολοκληρώθηκε.");
    }

    private void RenderNativeRecords()
    {
        if (_jsonKey == "sections") { RenderNativeSections(); return; }
        if (_items.Count == 0)
        {
            _nativeTable.Content = new StackPanel { MinHeight = 140, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center, Spacing = 8, Children =
            { NativeSymbols.Icon(_jsonKey, 34), new TextBlock { Text = _jsonKey == "teachers" ? "Δεν υπάρχουν εκπαιδευτικοί ακόμη" : "Δεν υπάρχουν μαθήματα ακόμη", FontSize = 17, FontWeight = FontWeight.SemiBold }, Ui.Secondary(_jsonKey == "teachers" ? "Πρόσθεσε τον πρώτο σου εκπαιδευτικό παραπάνω." : "Πρόσθεσε το πρώτο σου μάθημα παραπάνω.") } };
            return;
        }
        var table = new DataGrid { AutoGenerateColumns = false, IsReadOnly = true, MinHeight = _jsonKey == "teachers" ? 320 : 260, MaxHeight = 640, SelectionMode = DataGridSelectionMode.Single, ItemsSource = _items.OfType<JsonObject>().ToArray() };
        DataGridTemplateColumn Column(string title, Func<JsonObject, Control> view, double width = 1) => new()
        { Header = title, Width = new DataGridLength(width, DataGridLengthUnitType.Star), CellTemplate = new FuncDataTemplate<JsonObject>((item, _) => view(item!)) };
        table.Columns.Add(Column(_jsonKey == "teachers" ? "Ονοματεπώνυμο" : "Μάθημα", item => new StackPanel { Margin = new Thickness(8, 5), Spacing = 1, Children =
        { new TextBlock { Text = Text(item["name"]), FontWeight = FontWeight.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis } } }, 2.5));
        Control Cell(string value) => new TextBlock { Text = value, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(8, 0), TextTrimming = TextTrimming.CharacterEllipsis };
        if (_jsonKey == "teachers")
        {
            table.Columns.Add(Column("Ειδικότητα", item => Cell(string.IsNullOrEmpty(Text(item["specialty"])) ? "-" : Text(item["specialty"])), 2));
            table.Columns.Add(Column("Ειδική Αγωγή", item => Cell(Bool(item["is_special_education"]) ? "Ναι" : "Όχι")));
            table.Columns.Add(Column("Ώρες στο σχολείο μας", item => Cell(Text(item["max_weekly_hours"]) + " ώρες")));
            table.Columns.Add(Column("Άλλα σχολεία", item => Ui.Button("Διδασκαλία / ωράριο…", async () => { if (!await ConfirmInlineDiscardAsync()) return; await new ExternalSchoolDialog(_services, _school, Text(item["id"])).ShowAsync(); await LoadAsync(); }), 2));
        }
        else
        {
            table.Columns.Add(Column("Τύπος", item => Cell(Bool(item["is_lab"]) ? "Εργαστήριο" : "Γενικό")));
            table.Columns.Add(Column("Ώρες", item => Cell(item["default_hours"]?.ToString() ?? "-")));
        }
        table.Columns.Add(Column("Ενέργεια", item =>
        {
            var delete = Ui.Button("Αφαίρεση " + Text(item["name"]), async () =>
            {
                if (!await _services.Dialogs.ConfirmAsync("Αφαίρεση", $"Να αφαιρεθεί η εγγραφή «{Text(item["name"])}»;")) return;
                var entity = _jsonKey switch { "teachers" => "teacher", "sections" => "section", _ => "subject" };
                EnsureNativeSaved(await _services.Engine.ControlAsync("apply-intent", new() { ["assistant_text"] = "Αφαίρεση από τη φόρμα", ["needs_clarification"] = false, ["actions"] = new JsonArray(new JsonObject { ["action_type"] = "delete_" + entity, [entity] = new JsonObject { ["id"] = Text(item["id"]), ["name"] = Text(item["name"]) } }) }));
                _services.Refresh(); await LoadAsync();
            });
            delete.Content = NativeSymbols.Icon("trash", 16, Brushes.IndianRed); delete.MinWidth = 28; delete.Padding = new Thickness(6);
            var edit = Ui.Button("Επεξεργασία " + Text(item["name"]), async () => { if (await ConfirmInlineDiscardAsync()) { ResetInlineForm(item, _items.IndexOf(item)); _inlineForm.BringIntoView(); } });
            edit.Content = NativeSymbols.Icon("edit", 16, new SolidColorBrush(Color.Parse("#367DF2"))); edit.Padding = new Thickness(6);
            return new StackPanel { Orientation = Orientation.Horizontal, Spacing = 5, VerticalAlignment = VerticalAlignment.Center, Children = { edit, delete } };
        }, 1.2));
        table.SelectionChanged += async (_, _) =>
        {
            if (table.SelectedItem is JsonObject item && await ConfirmInlineDiscardAsync()) ResetInlineForm(item, _items.IndexOf(item));
        };
        _nativeTable.Content = table;
    }
}
