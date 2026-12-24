using System.Text.Json;
using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage : UserControl
{
    private static readonly HashSet<string> OptionalNumericFields = ["period", "max_period", "desired_gaps", "max_weekly_gaps", "max_hours", "min_hours", "target_hours", "min_days_apart", "min_consecutive_periods", "min_days", "min_daily_periods", "max_count", "max_days"];
    private static readonly HashSet<string> RequiredNumericFields = ["hours_per_week", "max_weekly_hours", "count", "weight"];
    private readonly AppServices _services;
    private readonly string _title;
    private readonly string _jsonKey;
    private readonly string _saveCommand;
    private readonly string[] _fields;
    private readonly StackPanel _rows = new() { Spacing = 8 };
    private readonly TextBox _filter = Ui.Box();
    private readonly ComboBox _constraintScopeFilter = new() { MinWidth = 190 };
    private readonly ComboBox _constraintStatusFilter = new() { MinWidth = 190 };
    private readonly ComboBox _constraintEntityFilter = new() { MinWidth = 260 };
    private readonly ContentControl _extraTools = new();
    private readonly TextBlock _status = Ui.Secondary("");
    private JsonArray _items = [];
    private JsonObject _school = [];
    private string _baselineItems = "[]";

    public DataCollectionPage(AppServices services, string title, string jsonKey, string saveCommand, string[] fields)
    {
        _services = services;
        _title = title;
        _jsonKey = jsonKey;
        _saveCommand = saveCommand;
        _fields = fields;
        Content = Build();
        AttachedToVisualTree += async (_, _) => await LoadAsync();
    }

    public async Task<bool> CanLeaveAsync()
    {
        if (!HasUnsavedPageChanges() && !InlineDirty() && !_hasAvailabilityChanges && _recordDraftDirty?.Invoke() != true) return true;
        return await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Υπάρχουν αλλαγές στη λίστα που δεν έχουν αποθηκευτεί. Να φύγεις από τη σελίδα και να απορριφθούν;");
    }

    private Control Build()
    {
        if (_jsonKey == "constraints") return BuildNativeConstraints();
        if (_jsonKey == "teaching_requirements") return BuildNativeAssignments();
        if (UsesNativeRecords) return BuildNativeRecords();
        _filter.Watermark = "Αναζήτηση";
        _filter.TextChanged += (_, _) => RenderRows();
        var toolbar = new WrapPanel { Orientation = Orientation.Horizontal };
        toolbar.Children.Add(Ui.Button("Προσθήκη", AddAsync));
        toolbar.Children.Add(Ui.Button("Αποθήκευση", SaveAsync));
        toolbar.Children.Add(Ui.Button("Επαναφόρτωση", ReloadAsync));
        toolbar.Children.Add(Ui.Button("Εκκαθάριση", ClearAllAsync));
        toolbar.Children.Add(_filter);
        var panel = new StackPanel { Spacing = 14 };
        var heading = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto") };
        heading.Children.Add(new TextBlock { Text = _title, Classes = { "heading" } });
        var excel = ExcelActionsMenu.Create(_jsonKey, ExportExcelAsync, ImportExcelAsync); Grid.SetColumn(excel, 1); heading.Children.Add(excel);
        panel.Children.Add(heading);
        panel.Children.Add(Ui.Secondary(Description()));
        panel.Children.Add(toolbar);
        if (_jsonKey == "constraints") panel.Children.Add(ConstraintFilters());
        panel.Children.Add(_extraTools);
        panel.Children.Add(_status);
        panel.Children.Add(_rows);
        return Ui.Scroller(panel);
    }

    private string Description() => _jsonKey switch
    {
        "teachers" => "Φόρμες εκπαιδευτικών με ειδικότητα, ωράριο και ειδική αγωγή.",
        "subjects" => "Φόρμες μαθημάτων με εργαστηριακή ένδειξη και απαιτούμενη αίθουσα.",
        "sections" => "Φόρμες τμημάτων και ομάδων διδασκαλίας με υπεύθυνο, μέλη, παράλληλη ομάδα και μαθήματα ομάδας.",
        "teaching_requirements" => "Φόρμες αναθέσεων με εκπαιδευτικό, μάθημα, τμήμα, ώρες, τύπο ανάθεσης και συνδιδασκαλία.",
        "constraints" => "Φίλτρα και φόρμες κανόνων με πεδίο εφαρμογής, τύπο, ημέρα, περίοδο, βάρος και σχετικές οντότητες.",
        _ => "Φόρμες επεξεργασίας σχολικών δεδομένων."
    };

    private Control ExtraTools()
    {
        if (_jsonKey is "teachers" or "subjects" or "sections" or "teaching_requirements")
            return SchoolStructureTools.ForPage(_jsonKey, _services, () => _school, LoadAsync, message => _status.Text = message);
        if (_jsonKey == "constraints")
            return ConstraintTools.Build(_services, () => _school, LoadAsync, message => _status.Text = message);
        return new Panel();
    }

    private string[] Fields => _jsonKey switch
    {
        "sections" => [.. _fields, "member_student_counts", "rotation"],
        "constraints" => ["id", "scope", "constraint_type", "teacher_id", "subject_id", "section_id", "room_id", "day", "period", "periods", "teacher_ids", "subject_ids", "section_ids", "time_slots", "anchor_requirement_id", "adjacency_links", "max_count", "max_days", "weight", "is_hard", "is_enabled", "use_school_leadership", "max_period", "desired_gaps", "max_weekly_gaps", "max_hours", "min_hours", "target_hours", "min_days_apart", "min_consecutive_periods", "min_days", "min_daily_periods"],
        _ => _fields
    };

    private async Task LoadAsync()
    {
        try
        {
            _school = await _services.Store.LoadAsync();
            _recordDraftDirty = null; _constraintEditor.Content = null; _hasAvailabilityChanges = false;
            if (_jsonKey == "subjects") _extraTools.Content = ExtraTools();
            _items = CloneArray(_school[_jsonKey]);
            _baselineItems = ItemsSnapshot();
            RefreshConstraintFilters();
            if (_jsonKey == "constraints") RefreshConstraintTeacherWorkspace();
            if (UsesNativeRecords) ResetInlineForm();
            if (_jsonKey == "teaching_requirements") await RenderNativeAssignmentsAsync();
            else RenderRows();
            if (_jsonKey == "subjects" && _services.Session.Remove("edit_subject_id", out var selectedSubject))
            {
                var record = _items.OfType<JsonObject>().FirstOrDefault(r => Text(r["id"]) == selectedSubject?.ToString());
                if (record is not null) { ResetInlineForm(record, _items.IndexOf(record)); _inlineForm.BringIntoView(); }
            }
            _status.Text = $"{_items.Count} εγγραφές.";
        }
        catch (Exception ex) { await _services.Dialogs.ErrorAsync(ex.Message); }
    }


    private async Task ReloadAsync()
    {
        if (!await CanLeaveAsync()) return;
        await LoadAsync();
    }

    private bool HasUnsavedPageChanges() => ItemsSnapshot() != _baselineItems;
    private string ItemsSnapshot() => JsonSerializer.Serialize(_items);

    private void RenderRows()
    {
        if (UsesNativeRecords) { RenderNativeRecords(); return; }
        _rows.Children.Clear();
        var query = (_filter.Text ?? "").Trim();
        var visible = 0;
        foreach (var (item, index) in _items.Select((node, index) => (node as JsonObject ?? [], index)))
        {
            var text = Summary(item);
            if (query.Length > 0 && !SearchText(item, text).Contains(query, StringComparison.CurrentCultureIgnoreCase)) continue;
            if (_jsonKey == "constraints" && !ConstraintFilterMatches(item)) continue;
            _rows.Children.Add(Row(item, index, text));
            visible++;
        }
        if (visible == 0) _rows.Children.Add(Ui.Secondary("Δεν βρέθηκαν εγγραφές με αυτό το φίλτρο."));
    }

    private Control Row(JsonObject item, int index, string text)
    {
        if (_jsonKey == "constraints") return NativeConstraintRow(item, index);
        var details = new TextBlock { Text = DetailLine(item), TextWrapping = TextWrapping.Wrap, Classes = { "secondary" } };
        var actions = new WrapPanel { Orientation = Orientation.Horizontal };
        actions.Children.Add(Ui.Button("Επεξεργασία", async () => await EditAsync(index)));
        if (_jsonKey == "constraints")
        {
            var active = new CheckBox { Content = "Ενεργός", IsChecked = !item.ContainsKey("is_enabled") || Bool(item["is_enabled"]), VerticalAlignment = VerticalAlignment.Center };
            active.Click += async (_, _) => await SetConstraintEnabledAsync(index, active.IsChecked == true);
            actions.Children.Add(active);
        }
        actions.Children.Add(Ui.Button("Αντιγραφή", async () => { _items.Insert(index + 1, PrepareDuplicate(item)); RenderRows(); await Task.CompletedTask; }));
        actions.Children.Add(Ui.Button("Διαγραφή", async () =>
        {
            if (!await _services.Dialogs.ConfirmAsync("Διαγραφή", "Να διαγραφεί η εγγραφή;")) return;
            _items.RemoveAt(index);
            RenderRows();
        }));
        return Ui.Card(text, new StackPanel { Spacing = 10, Children = { details, actions } });
    }

    private async Task AddAsync()
    {
        var obj = DefaultObject();
        var edited = await EditFormAsync("Νέα εγγραφή", obj);
        if (edited is null) return;
        _items.Add(edited);
        RenderRows();
    }

    private async Task EditAsync(int index)
    {
        if (_items[index] is not JsonObject obj) return;
        var edited = await EditFormAsync("Επεξεργασία", obj);
        if (edited is null) return;
        _items[index] = edited;
        RenderRows();
    }

    private async Task<JsonObject?> EditFormAsync(string title, JsonObject source)
    {
        var editors = new Dictionary<string, Control>();
        var form = new StackPanel { Spacing = 10, Margin = new Thickness(18) };
        form.Children.Add(new TextBlock { Text = title, Classes = { "heading" } });
        form.Children.Add(Ui.Secondary(FormHelp()));
        foreach (var field in Fields.Where(field => field is not ("id" or "parallel_group_id")))
        {
            var editor = EditorFor(field, source[field]);
            editors[field] = editor;
            form.Children.Add(new StackPanel
            {
                Spacing = 5,
                Children = { new TextBlock { Text = Label(field) }, editor }
            });
        }
        var save = new Button { Content = "Αποθήκευση", MinWidth = 110 };
        var cancel = new Button { Content = "Άκυρο", MinWidth = 110 };
        var buttons = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 10, Children = { save, cancel } };
        form.Children.Add(buttons);
        var window = new Window
        {
            Title = title,
            Width = 680,
            Height = 760,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Content = new ScrollViewer { Content = form }
        };
        var initial = JsonSerializer.Serialize(ReadEditors(editors, source));
        bool allowClose = false;
        JsonObject? result = null;
        bool Dirty() => JsonSerializer.Serialize(ReadEditors(editors, source)) != initial;
        async Task RequestCancelAsync()
        {
            if (!Dirty() || await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθούν οι αλλαγές της φόρμας;"))
            {
                allowClose = true;
                window.Close();
            }
        }
        save.Click += (_, _) => { result = ReadEditors(editors, source); allowClose = true; window.Close(); };
        cancel.Click += async (_, _) => await RequestCancelAsync();
        window.Closing += async (_, e) =>
        {
            if (allowClose || !Dirty()) return;
            e.Cancel = true;
            await RequestCancelAsync();
        };
        await window.ShowFittedDialogAsync(_services.Dialogs.Owner!);
        return result;
    }

    private string FormHelp() => _jsonKey switch
    {
        "constraints" => "Συμπλήρωσε μόνο τα πεδία που χρειάζεται ο συγκεκριμένος κανόνας. Τα κενά προαιρετικά πεδία αγνοούνται.",
        "sections" => "Για ομάδα διδασκαλίας επίλεξε τα τμήματα και τα μαθήματα που συμμετέχουν.",
        _ => "Τα πεδία αντιστοιχούν στα δεδομένα του σχολικού προγράμματος."
    };

    private Control EditorFor(string field, JsonNode? value)
    {
        if (field.StartsWith("is_", StringComparison.Ordinal) || field is "availability_enabled" or "use_school_leadership")
            return new CheckBox { IsChecked = Bool(value), VerticalAlignment = VerticalAlignment.Center };
        if (RequiredNumericFields.Contains(field) || OptionalNumericFields.Contains(field))
            return NumericEditor(field, value);
        if (field == "grade") return new ComboBox { ItemsSource = new[] { new EntityChoice("1", "Α΄ Τάξη"), new EntityChoice("2", "Β΄ Τάξη"), new EntityChoice("3", "Γ΄ Τάξη") }, SelectedIndex = Math.Clamp(Int(value) - 1, 0, 2) };
        if (field == "specialty") return ComboValues(TeacherSpecialties(value), value);
        if (field is "teacher_id" or "co_teacher_id" or "responsible_teacher_id") return Combo("teachers", value, field != "teacher_id");
        if (field is "subject_id" or "required_room_id") return field == "required_room_id" ? Combo("rooms", value, true) : Combo("subjects", value, false);
        if (field is "section_id") return Combo("sections", value, false);
        if (field is "room_id") return Combo("rooms", value, true);
        if (field is "assignment_type") return ComboValues(["A/B", "A", "B", "C"], value);
        if (field is "scope") return ComboValues(["teacher", "subject", "section", "room", "global"], value);
        if (field is "constraint_type") return ComboValues(ConstraintTools.AllConstraintTypes(), value);
        if (field is "day") return ComboValues(["", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"], value);
        var collection = field switch
        {
            "teacher_ids" => "teachers", "subject_ids" or "group_subject_ids" or "supported_subject_ids" => "subjects",
            "section_ids" or "member_section_ids" => "sections", _ => ""
        };
        if (collection.Length > 0) return new ChoiceCheckList(ScheduleData.Choices(_school, collection), ConstraintStringValues(value));
        if (field.EndsWith("_ids", StringComparison.Ordinal) || field is "periods") return Ui.Box(ListText(value));
        if (field is "time_slots") return Ui.Box(TimeSlotsText(value));
        if (field is "adjacency_links") return new AdjacencyLinksEditor(_school, value);
        if (field is "member_student_counts") return new MemberCountsEditor(_school, value);
        if (field is "rotation") return new RotationEditor(_school, value);
        return Ui.Box(Text(value));
    }


    private static NumericUpDown NumericEditor(string field, JsonNode? value)
    {
        var hasValue = !string.IsNullOrWhiteSpace(Text(value));
        var min = field is "period" or "max_period" or "max_hours" or "min_hours" or "min_days_apart" or "min_days" or "min_daily_periods" ? 1 : 0;
        return new NumericUpDown { Minimum = min, Maximum = 100, Value = hasValue ? Int(value) : null, Increment = 1 };
    }

    private ComboBox Combo(string collection, JsonNode? value, bool blank)
    {
        var choices = ScheduleData.Choices(_school, collection, blank).ToList();
        var current = Text(value);
        if (current.Length > 0 && choices.All(x => x.Id != current)) choices.Add(new EntityChoice(current, SchoolDisplayNames.Missing(collection)));
        var selected = choices.FirstOrDefault(x => x.Id == current) ?? choices.FirstOrDefault();
        return new ComboBox { ItemsSource = choices, SelectedItem = selected, MinHeight = 34 };
    }


    private string[] TeacherSpecialties(JsonNode? value)
    {
        var values = new List<string>
        {
            "", "ΠΕ01 (Θεολόγοι)", "ΠΕ02 (Φιλόλογοι)", "ΠΕ03 (Μαθηματικοί)", "ΠΕ04.01 (Φυσικοί)", "ΠΕ04.02 (Χημικοί)", "ΠΕ04.04 (Βιολόγοι)", "ΠΕ04.05 (Γεωλόγοι)",
            "ΠΕ05 (Γαλλικής)", "ΠΕ06 (Αγγλικής)", "ΠΕ07 (Γερμανικής)", "ΠΕ08 (Καλλιτεχνικών)", "ΠΕ11 (Φυσικής Αγωγής)", "ΠΕ78 (Κοινωνικών Επιστημών)",
            "ΠΕ79 (Μουσικής)", "ΠΕ80 (Οικονομίας)", "ΠΕ81 (Πολ. Μηχανικών - Αρχιτεκτόνων)", "ΠΕ82 (Μηχανολόγων)", "ΠΕ83 (Ηλεκτρολόγων)", "ΠΕ84 (Ηλεκτρονικών)",
            "ΠΕ86 (Πληροφορικής)", "ΠΕ87 (Υγείας-Πρόνοιας-Ευεξίας)", "ΠΕ88 (Γεωπονίας)", "ΤΕ01 (Τεχνολόγοι)", "ΔΕ01 (Τεχνίτες)"
        };
        if (ScheduleData.IsGel(_school))
        {
            values.AddRange(["ΠΕ04.03 (Φυσιογνώστες)", "ΠΕ33 (Μεθοδολογίας, Ιστορίας και Θεωρίας της Επιστήμης)",
                "ΠΕ85 (Χημικοί Μηχανικοί)", "ΠΕ87.01 (Ιατρικής)", "ΠΕ88.01 (Γεωπόνοι)"]);
            values.Sort(StringComparer.Ordinal);
        }
        var current = Text(value).Trim();
        if (current.Length > 0 && !values.Contains(current)) values.Add(current);
        return values.ToArray();
    }

    private static ComboBox ComboValues(string[] values, JsonNode? value)
    {
        var selected = Text(value);
        return new ComboBox { ItemsSource = values, SelectedItem = values.Contains(selected) ? selected : values.FirstOrDefault(), MinHeight = 34 };
    }

    private JsonObject ReadEditors(Dictionary<string, Control> editors, JsonObject source)
    {
        var output = source.DeepClone().AsObject();
        foreach (var (field, editor) in editors)
        {
            output[field] = editor switch
            {
                CheckBox check => JsonValue.Create(check.IsChecked == true),
                NumericUpDown number when OptionalNumericFields.Contains(field) && number.Value is null => null,
                NumericUpDown number when field == "target_hours" && number.Value is decimal hours && hours != decimal.Truncate(hours) => JsonValue.Create(hours),
                NumericUpDown number => JsonValue.Create((int)(number.Value ?? 0)),
                ComboBox combo when combo.SelectedItem is EntityChoice choice => JsonValue.Create(choice.Id),
                ComboBox combo when combo.SelectedItem is string text => JsonValue.Create(text),
                TextBox text when field.EndsWith("_ids", StringComparison.Ordinal) || field is "periods" => ArrayFromText(text.Text),
                TextBox text when field is "time_slots" => TimeSlotsFromText(text.Text),
                TextBox text when field is "adjacency_links" => AdjacencyFromText(text.Text),
                TextBox text when field is "member_student_counts" => MemberCountsFromText(text.Text),
                MemberCountsEditor counts => counts.Value(),
                ChoiceCheckList choices => choices.SelectedIds(),
                AdjacencyLinksEditor links => links.Value(),
                RotationEditor rotation => rotation.Value(),
                TextBox text => JsonValue.Create(text.Text ?? ""),
                _ => source[field]?.DeepClone()
            };
        }
        Normalize(output);
        return output;
    }

    private void Normalize(JsonObject output)
    {
        if (string.IsNullOrWhiteSpace(Text(output["id"]))) output["id"] = IdPrefix() + Guid.NewGuid().ToString("N")[..10].ToUpperInvariant();
        if (_jsonKey == "constraints" && string.IsNullOrWhiteSpace(Text(output["scope"]))) output["scope"] = "teacher";
        if (_jsonKey == "constraints" && string.IsNullOrWhiteSpace(Text(output["constraint_type"]))) output["constraint_type"] = "unavailable";
        if (_jsonKey == "teaching_requirements") output["is_co_teaching"] = !string.IsNullOrWhiteSpace(Text(output["co_teacher_id"])) || Bool(output["is_co_teaching"]);
        if (_jsonKey == "sections" && !Bool(output["is_teaching_group"])) { output["member_section_ids"] = new JsonArray(); output["member_student_counts"] = new JsonObject(); output["parallel_group_id"] = ""; output["group_subject_ids"] = new JsonArray(); output["rotation"] = null; }
        if (_jsonKey == "subjects" && Bool(output["is_lab"]) && string.IsNullOrWhiteSpace(Text(output["required_room_id"]))) output["required_room_id"] = null;
    }

    private async Task SetConstraintEnabledAsync(int index, bool enabled)
    {
        if (_items[index] is not JsonObject obj) return;
        try
        {
            var original = obj.DeepClone().AsObject();
            var result = await _services.Engine.ControlAsync("edit-record", new JsonObject
            {
                ["kind"] = "constraints",
                ["original"] = original,
                ["changes"] = new JsonObject { ["is_enabled"] = enabled }
            });
            _status.Text = ResultText(result);
            _services.Refresh();
            await LoadAsync();
        }
        catch (Exception ex) { await _services.Dialogs.ErrorAsync(ex.Message); }
    }

    private async Task ExportExcelAsync()
    {
        var path = await _services.Dialogs.SaveFileAsync("Εξαγωγή Excel", SchoolFormHelp.DefaultExcelName(_jsonKey), ["*.xlsx"]);
        if (path is null) return;
        var result = await _services.Engine.ControlAsync("export-excel", new JsonObject { ["kind"] = SchoolFormHelp.ExcelKind(_jsonKey), ["output_path"] = path });
        _status.Text = ResultText(result);
    }

    private async Task ImportExcelAsync()
    {
        var path = await _services.Dialogs.OpenFileAsync("Εισαγωγή Excel", ["*.xlsx", "*.xls"]);
        if (path is null) return;
        if (!await _services.Dialogs.ConfirmAsync("Εισαγωγή Excel", "Να εισαχθούν οι γραμμές από το επιλεγμένο αρχείο;")) return;
        var result = await _services.Engine.ControlAsync("import-excel", new JsonObject { ["kind"] = SchoolFormHelp.ExcelKind(_jsonKey), ["input_path"] = path });
        _status.Text = ResultText(result);
        _services.Refresh();
        await LoadAsync();
    }

    private async Task ClearAllAsync()
    {
        if (_items.Count == 0) return;
        if (!await _services.Dialogs.ConfirmAsync("Εκκαθάριση", "Να διαγραφούν όλες οι εγγραφές αυτής της ενότητας;")) return;
        _items = [];
        await SaveAsync();
    }

    private JsonObject DefaultObject()
    {
        var obj = new JsonObject { ["id"] = IdPrefix() + Guid.NewGuid().ToString("N")[..10].ToUpperInvariant() };
        foreach (var field in Fields) obj[field] ??= DefaultValue(field);
        return obj;
    }

    private JsonObject PrepareDuplicate(JsonObject item)
    {
        var clone = item.DeepClone().AsObject();
        clone["id"] = IdPrefix() + Guid.NewGuid().ToString("N")[..10].ToUpperInvariant();
        return clone;
    }

    private async Task SaveAsync()
    {
        try
        {
            if (_jsonKey == "constraints")
            {
                var school = _school.DeepClone().AsObject();
                school["constraints"] = _items.DeepClone();
                await _services.Store.SaveAsync(school);
                _status.Text = "Αποθηκεύτηκαν οι κανόνες.";
                _services.Refresh();
                await LoadAsync();
                return;
            }
            var payload = SavePayload();
            var result = await _services.Engine.ControlAsync(_saveCommand, payload);
            EnsureNativeSaved(result);
            _status.Text = ResultText(result);
            _services.Refresh();
            await LoadAsync();
        }
        catch (Exception ex) { await _services.Dialogs.ErrorAsync(ex.Message); }
    }

    private JsonObject SavePayload()
    {
        if (_jsonKey == "sections")
        {
            var general = new JsonArray();
            var groups = new JsonArray();
            foreach (var item in _items.OfType<JsonObject>())
            {
                if (Bool(item["is_teaching_group"])) groups.Add(item.DeepClone());
                else general.Add(item.DeepClone());
            }
            return new JsonObject { ["sections"] = general, ["teaching_groups"] = groups, ["expected_revision"] = _school["_native_expected_revision"]?.DeepClone() };
        }
        var key = _saveCommand == "bulk-save-assignments" ? "assignments" : _jsonKey;
        return new JsonObject { [key] = _items.DeepClone(), ["expected_revision"] = _school["_native_expected_revision"]?.DeepClone() };
    }


    private Control ConstraintFilters()
    {
        _constraintScopeFilter.ItemsSource = new[]
        {
            new EntityChoice("all", "Όλες οι κατηγορίες"), new EntityChoice("teacher", "Εκπαιδευτικοί"), new EntityChoice("subject", "Μαθήματα"),
            new EntityChoice("section", "Τμήματα"), new EntityChoice("room", "Αίθουσες"), new EntityChoice("global", "Γενικοί"), new EntityChoice("grade", "Τάξη")
        };
        _constraintStatusFilter.ItemsSource = new[]
        {
            new EntityChoice("all", "Όλοι οι κανόνες"), new EntityChoice("active", "Ενεργοί"), new EntityChoice("disabled", "Ανενεργοί"),
            new EntityChoice("hard", "Υποχρεωτικοί"), new EntityChoice("soft", "Προτιμήσεις")
        };
        _constraintScopeFilter.SelectedIndex = 0;
        _constraintStatusFilter.SelectedIndex = 0;
        _constraintScopeFilter.SelectionChanged += (_, _) => { RefreshConstraintEntityFilter(); RenderRows(); };
        _constraintStatusFilter.SelectionChanged += (_, _) => RenderRows();
        _constraintEntityFilter.SelectionChanged += (_, _) => RenderRows();
        return Ui.Card("Καταχωρισμένοι κανόνες", new StackPanel
        {
            Spacing = 8,
            Children =
            {
                Ui.Secondary("Φίλτρα αναζήτησης για κανόνες, στόχους, ενεργοποίηση και αυστηρότητα."),
                new WrapPanel { Orientation = Orientation.Horizontal, Children = { FieldInline("Αφορά", _constraintScopeFilter), FieldInline("Κατάσταση", _constraintStatusFilter), FieldInline("Όνομα", _constraintEntityFilter), Ui.Button("Καθαρισμός φίλτρων", async()=> { _filter.Text = ""; _constraintScopeFilter.SelectedIndex = 0; _constraintStatusFilter.SelectedIndex = 0; RefreshConstraintEntityFilter(); RenderRows(); await Task.CompletedTask; }) } }
            }
        });
    }

    private void RefreshConstraintFilters()
    {
        if (_jsonKey != "constraints") return;
        if (_constraintScopeFilter.SelectedItem is null) _constraintScopeFilter.SelectedIndex = 0;
        if (_constraintStatusFilter.SelectedItem is null) _constraintStatusFilter.SelectedIndex = 0;
        RefreshConstraintEntityFilter();
    }

    private void RefreshConstraintEntityFilter()
    {
        if (_jsonKey != "constraints") return;
        var current = _constraintEntityFilter.SelectedItem is EntityChoice selected ? selected.Id : "all";
        var scope = SelectedFilter(_constraintScopeFilter, "all");
        var choices = new List<EntityChoice> { new("all", "Όλα") };
        if (scope is "teacher" or "all") choices.AddRange(ScheduleData.Choices(_school, "teachers").Select(c => new EntityChoice("teacher:" + c.Id, c.Name)));
        if (scope is "subject" or "all") choices.AddRange(ScheduleData.Choices(_school, "subjects").Select(c => new EntityChoice("subject:" + c.Id, c.Name)));
        if (scope is "section" or "all" or "grade") choices.AddRange(ScheduleData.Choices(_school, "sections").Select(c => new EntityChoice("section:" + c.Id, c.Name)));
        if (scope is "room" or "all") choices.AddRange(ScheduleData.Choices(_school, "rooms").Select(c => new EntityChoice("room:" + c.Id, c.Name)));
        foreach (var grade in ScheduleData.Objects(_school["sections"]).Select(s => Text(s["grade"])).Where(g => g.Length > 0).Distinct().OrderBy(g => g)) choices.Add(new EntityChoice("grade:" + grade, "Τάξη " + grade));
        _constraintEntityFilter.ItemsSource = choices;
        _constraintEntityFilter.SelectedItem = choices.FirstOrDefault(c => c.Id == current) ?? choices.First();
    }

    private bool ConstraintFilterMatches(JsonObject item)
    {
        var scope = SelectedFilter(_constraintScopeFilter, "all");
        var status = SelectedFilter(_constraintStatusFilter, "all");
        var entity = SelectedFilter(_constraintEntityFilter, "all");
        if (scope != "all" && scope != "grade" && Text(item["scope"]) != scope) return false;
        var active = !item.ContainsKey("is_enabled") || Bool(item["is_enabled"]);
        var hardRule = !item.ContainsKey("is_hard") || Bool(item["is_hard"]);
        if (status == "active" && !active) return false;
        if (status == "disabled" && active) return false;
        if (status == "hard" && !hardRule) return false;
        if (status == "soft" && hardRule) return false;
        if (entity == "all") return true;
        var parts = entity.Split(':', 2);
        if (parts.Length != 2) return true;
        var kind = parts[0]; var id = parts[1];
        if (Text(item["constraint_type"]) == LessonSequenceData.Type && kind is "teacher" or "subject")
            return ScheduleData.Objects(_school["teaching_requirements"]).Any(requirement => LessonSequenceData.Ids(item).Contains(Text(requirement["id"])) &&
                (Text(requirement[kind + "_id"]) == id || kind == "teacher" && Text(requirement["co_teacher_id"]) == id));
        if (kind == "grade") return ConstraintSections(item).Any(sectionId => Text(ScheduleData.Objects(_school["sections"]).FirstOrDefault(s => Text(s["id"]) == sectionId)?["grade"]) == id);
        return kind switch
        {
            "teacher" => Text(item["teacher_id"]) == id || ArrayContains(item["teacher_ids"], id),
            "subject" => Text(item["subject_id"]) == id || ArrayContains(item["subject_ids"], id),
            "section" => Text(item["section_id"]) == id || ArrayContains(item["section_ids"], id),
            "room" => Text(item["room_id"]) == id,
            _ => true
        };
    }

    private IEnumerable<string> ConstraintSections(JsonObject item)
    {
        if (!string.IsNullOrWhiteSpace(Text(item["section_id"]))) yield return Text(item["section_id"]);
        if (item["section_ids"] is JsonArray sections) foreach (var section in sections) if (!string.IsNullOrWhiteSpace(section?.ToString())) yield return section!.ToString();
    }

    private static bool ArrayContains(JsonNode? node, string id) => node is JsonArray array && array.Any(x => x?.ToString() == id);
    private static string SelectedFilter(ComboBox combo, string fallback) => combo.SelectedItem is EntityChoice choice ? choice.Id : fallback;
    private static StackPanel FieldInline(string label, Control input) => new() { Spacing = 3, Margin = new Thickness(0, 0, 10, 6), Children = { new TextBlock { Text = label }, input } };

    private string Summary(JsonObject item)
    {
        var name = Text(item["name"]);
        if (_jsonKey == "teaching_requirements")
            return $"{EntityName("teachers", Text(item["teacher_id"]))} · {EntityName("subjects", Text(item["subject_id"]))} · {EntityName("sections", Text(item["section_id"]))}";
        if (_jsonKey == "constraints")
            return ConstraintRuleDescription(item);
        return string.IsNullOrWhiteSpace(name) ? "Χωρίς όνομα" : name;
    }

    private string DetailLine(JsonObject item)
    {
        var parts = Fields.Where(f => f is not ("name" or "id" or "parallel_group_id")).Select(f => DetailPart(f, item[f])).Where(x => x.Length > 0).Take(8);
        return string.Join(" · ", parts);
    }

    private string DetailPart(string field, JsonNode? node)
    {
        var value = field switch
        {
            "teacher_id" or "co_teacher_id" or "responsible_teacher_id" => EntityName("teachers", Text(node)),
            "subject_id" => EntityName("subjects", Text(node)),
            "section_id" => EntityName("sections", Text(node)),
            "room_id" or "required_room_id" => EntityName("rooms", Text(node)),
            "teacher_ids" => string.Join(", ", ConstraintStringValues(node).Select(id => EntityName("teachers", id))),
            "subject_ids" or "group_subject_ids" or "supported_subject_ids" => string.Join(", ", ConstraintStringValues(node).Select(id => EntityName("subjects", id))),
            "section_ids" or "member_section_ids" => string.Join(", ", ConstraintStringValues(node).Select(id => EntityName("sections", id))),
            "member_student_counts" when node is JsonObject counts => string.Join(", ", counts.Select(pair => $"{EntityName("sections", pair.Key)}: {pair.Value}")),
            "day" => ScheduleData.DayLabel(Text(node)),
            "constraint_type" => ConstraintTypeLabel(Text(node)),
            "scope" => ConstraintScopeLabel(Text(node)),
            _ => Short(node)
        };
        return string.IsNullOrWhiteSpace(value) || value == "[]" ? "" : $"{Label(field)}: {value}";
    }

    private string SearchText(JsonObject item, string summary) => summary + " " + string.Join(" ", item.Select(x => x.Value?.ToString() ?? ""));
    private string EntityName(string collection, string id) => string.IsNullOrWhiteSpace(id) ? "" : ScheduleData.Name(_school, collection, id);
    private string IdPrefix() => _jsonKey switch { "teachers" => "T_", "subjects" => "S_", "sections" => "SEC_", "teaching_requirements" => "ASN_", "constraints" => "CTR_", _ => "ID_" };

    private static JsonArray CloneArray(JsonNode? node) => node is JsonArray array ? new JsonArray(array.Select(x => x?.DeepClone()).ToArray()) : [];

    private static string MemberCountsText(JsonNode? node) => node is JsonObject counts
        ? string.Join(", ", counts.Select(pair => $"{pair.Key}={pair.Value}")) : "";

    private static JsonObject MemberCountsFromText(string? text)
    {
        var result = new JsonObject();
        foreach (var entry in (text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var parts = entry.Split('=', 2, StringSplitOptions.TrimEntries);
            if (parts.Length != 2 || string.IsNullOrWhiteSpace(parts[0]) || !int.TryParse(parts[1], out var count) || count < 0)
                throw new InvalidOperationException("Χρησιμοποιήστε τη μορφή ΚΩΔΙΚΟΣ=πλήθος, με μη αρνητικό ακέραιο πλήθος.");
            if (result.ContainsKey(parts[0]))
                throw new InvalidOperationException($"Ο κωδικός «{parts[0]}» εμφανίζεται περισσότερες από μία φορές.");
            result[parts[0]] = count;
        }
        return result;
    }

    private static string TimeSlotsText(JsonNode? node) => node is JsonArray a ? string.Join(", ", a.OfType<JsonObject>().Select(x => $"{Text(x["day"])}:{Text(x["period"])}")) : Text(node);
    private static JsonArray TimeSlotsFromText(string? text)
    {
        var array = new JsonArray();
        foreach (var token in (text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var parts = token.Split(':', 2, StringSplitOptions.TrimEntries);
            if (parts.Length == 2 && int.TryParse(parts[1], out var period)) array.Add(new JsonObject { ["day"] = parts[0], ["period"] = period });
        }
        return array;
    }
    private static string AdjacencyText(JsonNode? node) => node is JsonArray a ? string.Join(", ", a.OfType<JsonObject>().Select(x => $"{Text(x["requirement_id"])}:{Text(x["order"], "either")}")) : Text(node);
    private static JsonArray AdjacencyFromText(string? text)
    {
        var array = new JsonArray();
        foreach (var token in (text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var parts = token.Split(':', 2, StringSplitOptions.TrimEntries);
            if (parts.Length > 0 && parts[0].Length > 0) array.Add(new JsonObject { ["requirement_id"] = parts[0], ["order"] = parts.Length > 1 && parts[1].Length > 0 ? parts[1] : "either" });
        }
        return array;
    }
    private static JsonArray ArrayFromText(string? text) => new((text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Select(x => JsonValue.Create(x)).ToArray<JsonNode?>());
    private static string ListText(JsonNode? node) => node is JsonArray array ? string.Join(", ", array.Select(x => x?.ToString() ?? "")) : Text(node);
    private static string Text(JsonNode? node, string fallback = "") => node?.ToString() ?? fallback;
    private static int Int(JsonNode? node) => int.TryParse(Text(node), out var value) ? value : 0;
    private static bool Bool(JsonNode? node) => bool.TryParse(Text(node), out var value) && value;

    private static JsonNode? DefaultValue(string field)
    {
        if (field is "is_hard" or "is_enabled" or "use_school_leadership" or "availability_enabled") return JsonValue.Create(true);
        if (field.StartsWith("is_", StringComparison.Ordinal)) return JsonValue.Create(false);
        if (field.EndsWith("_ids", StringComparison.Ordinal) || field is "periods" || field is "time_slots" || field is "adjacency_links") return new JsonArray();
        if (field is "member_student_counts") return new JsonObject();
        if (field is "rotation" || OptionalNumericFields.Contains(field)) return null;
        if (field is "hours_per_week" or "max_weekly_hours" or "count" or "weight") return JsonValue.Create(field switch { "weight" => 10, "max_weekly_hours" => 23, "hours_per_week" => 2, "count" => 25, _ => 0 });
        return JsonValue.Create("");
    }

    private static string Short(JsonNode? node)
    {
        var value = node switch { null => "", JsonArray array => $"[{string.Join(", ", array.Select(x => x?.ToString()))}]", JsonObject obj => $"{{{obj.Count}}}", _ => node.ToString() };
        return value.Length > 60 ? value[..60] + "…" : value;
    }

    private static string ResultText(JsonObject result)
    {
        var lines = new List<string>();
        foreach (var key in new[] { "message", "applied", "warnings", "errors" })
        {
            if (result[key] is JsonArray array) lines.AddRange(array.Select(x => x?.ToString() ?? ""));
            else if (result[key] is JsonValue value && !string.IsNullOrWhiteSpace(value.ToString())) lines.Add(value.ToString());
        }
        return lines.Count > 0 ? string.Join(" ", lines.Where(x => !string.IsNullOrWhiteSpace(x))) : "Η ενέργεια ολοκληρώθηκε.";
    }

    private static string Label(string field) => field switch
    {
        "id" => "Κωδικός",
        "name" => "Όνομα",
        "specialty" => "Ειδικότητα",
        "max_weekly_hours" => "Μέγιστες ώρες/εβδομάδα",
        "is_special_education" => "Ειδική αγωγή",
        "is_lab" => "Εργαστηριακό",
        "required_room_id" => "Απαιτούμενη αίθουσα",
        "grade" => "Τάξη",
        "count" => "Μαθητές",
        "responsible_teacher_id" => "Υπεύθυνος εκπαιδευτικός",
        "is_teaching_group" => "Ομάδα διδασκαλίας",
        "member_section_ids" => "Τμήματα μέλη",
        "parallel_group_id" => "Παράλληλη ομάδα",
        "group_subject_ids" => "Μαθήματα ομάδας",
        "member_student_counts" => "Μαθητές ανά τμήμα μέλος",
        "rotation" => "Εναλλαγή μαθημάτων",
        "teacher_id" => "Εκπαιδευτικός",
        "co_teacher_id" => "Συνδιδάσκων",
        "subject_id" => "Μάθημα",
        "section_id" => "Τμήμα",
        "hours_per_week" => "Ώρες/εβδομάδα",
        "assignment_type" => "Τύπος ανάθεσης",
        "is_co_teaching" => "Συνδιδασκαλία",
        "room_id" => "Αίθουσα",
        "scope" => "Πεδίο κανόνα",
        "constraint_type" => "Τύπος κανόνα",
        "day" => "Ημέρα",
        "period" => "Περίοδος",
        "periods" => "Περίοδοι",
        "weight" => "Βάρος",
        "is_hard" => "Σκληρός κανόνας",
        "max_period" => "Μέγιστη περίοδος",
        "desired_gaps" => "Επιθυμητά κενά",
        "max_weekly_gaps" => "Μέγιστα κενά/εβδομάδα",
        "max_hours" => "Μέγιστες ώρες",
        "min_hours" => "Ελάχιστες ώρες",
        "target_hours" => "Ακριβείς διδακτικές ώρες",
        "min_days_apart" => "Ελάχιστες μέρες απόσταση",
        "min_consecutive_periods" => "Ελάχιστες συνεχόμενες περίοδοι",
        "min_days" => "Ελάχιστες ημέρες",
        "min_daily_periods" => "Ελάχιστες ώρες/ημέρα",
        "teacher_ids" => "Εκπαιδευτικοί",
        "subject_ids" => "Μαθήματα",
        "section_ids" => "Τμήματα",
        "time_slots" => "Χρονικές θέσεις",
        "anchor_requirement_id" => "Κεντρική ανάθεση",
        "adjacency_links" => "Συνδεδεμένες αναθέσεις",
        "max_count" => "Μέγιστο πλήθος",
        "max_days" => "Μέγιστες ημέρες",
        "is_enabled" => "Ενεργός",
        "use_school_leadership" => "Χρήση ρόλων διεύθυνσης",
        _ => field
    };

    private static string ConstraintScopeLabel(string value) => value switch { "teacher" => "Εκπαιδευτικός", "subject" => "Μάθημα", "section" => "Τμήμα", "room" => "Αίθουσα", "global" => "Γενικός", _ => value };
    private static string ConstraintTypeLabel(string value) => value.Replace('_', ' ');
    private sealed class RotationEditor : StackPanel
    {
        private readonly ComboBox _primary = new() { MinWidth = 220 };
        private readonly TextBox _hours = Ui.Box();
        private readonly CheckBox _separate = new() { Content = "Ξεχωριστές ώρες κύριου μαθήματος", IsChecked = true };
        public RotationEditor(JsonObject school, JsonNode? value)
        {
            Spacing = 6;
            _primary.ItemsSource = ScheduleData.Choices(school, "subjects", true);
            Children.Add(new TextBlock { Text = "Κύριο μάθημα" }); Children.Add(_primary);
            Children.Add(new TextBlock { Text = "Ώρες ανά μάθημα: SUBJECT=ώρες, SUBJECT2=ώρες" }); Children.Add(_hours); Children.Add(_separate);
            if (value is JsonObject obj)
            {
                Select(_primary, Text(obj["primary_subject_id"]));
                _hours.Text = obj["subject_hours"] is JsonObject hours ? string.Join(", ", hours.Select(p => $"{p.Key}={p.Value}")) : "";
                _separate.IsChecked = !obj.ContainsKey("separate_primary_hours") || Bool(obj["separate_primary_hours"]);
            }
            else _primary.SelectedIndex = 0;
        }
        public JsonNode? Value()
        {
            var primary = _primary.SelectedItem is EntityChoice c ? c.Id : "";
            var hours = MemberCountsFromText(_hours.Text);
            if (string.IsNullOrWhiteSpace(primary) || hours.Count == 0) return null;
            return new JsonObject { ["primary_subject_id"] = primary, ["subject_hours"] = hours, ["separate_primary_hours"] = _separate.IsChecked == true };
        }
        private static void Select(ComboBox combo, string id) { foreach (var item in combo.ItemsSource?.Cast<object>() ?? []) if (item is EntityChoice c && c.Id == id) { combo.SelectedItem = item; return; } combo.SelectedIndex = 0; }
    }

}
