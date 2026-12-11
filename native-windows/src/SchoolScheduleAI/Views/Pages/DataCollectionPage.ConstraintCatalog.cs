using System.Text.Json.Nodes;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.LogicalTree;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private Func<JsonObject>? _constraintDraftRead;

    private Task<bool> ConfirmConstraintDraftDiscardAsync() => _recordDraftDirty?.Invoke() != true
        ? Task.FromResult(true)
        : _services.Dialogs.ConfirmAsync("Μη αποθηκευμένος περιορισμός", "Η αποθήκευση πλέγματος θα ανανεώσει τη σελίδα. Να απορριφθεί η ανοιχτή φόρμα περιορισμού;");

    private async Task OpenConstraintEditorAsync(string id)
    {
        if (_recordDraftDirty?.Invoke() == true && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθεί η τρέχουσα φόρμα;")) return;
        var rule = _items.OfType<JsonObject>().FirstOrDefault(r => Text(r["id"]) == id);
        if (rule is null) return;
        var entry = ConstraintEntryCatalog.Entries.FirstOrDefault(e => e.Scope == Text(rule["scope"]) && e.Type == Text(rule["constraint_type"]));
        _constraintEditor.Content = entry is null ? InlineRecordEditor(rule) : BuildConstraintForm(entry, rule);
        _constraintEditor.BringIntoView();
    }

    private async Task OpenTeacherGapEditorAsync(string teacherId)
    {
        if (_recordDraftDirty?.Invoke() == true && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθεί η τρέχουσα φόρμα;")) return;
        var rules = _items.OfType<JsonObject>().Where(r => Text(r["teacher_id"]) == teacherId && Text(r["constraint_type"]) is "teacher_no_gaps" or "teacher_max_gaps" or "teacher_desired_gaps" or "max_gaps_per_week").ToArray();
        if (rules.Length == 1) { await OpenConstraintEditorAsync(Text(rules[0]["id"])); return; }
        var entry = ConstraintEntryCatalog.Entries.First(e => e.Type == "teacher_max_gaps");
        if (rules.Length == 0) _constraintEditor.Content = BuildConstraintForm(entry, initialTeacher: teacherId);
        else
        {
            var choices = new StackPanel { Spacing = 8 };
            foreach (var rule in rules) choices.Children.Add(Ui.Button(ConstraintRuleDescription(rule), () => OpenConstraintEditorAsync(Text(rule["id"]))));
            choices.Children.Add(Ui.Button("Νέο όριο κενών", () => { _constraintEditor.Content = BuildConstraintForm(entry, initialTeacher: teacherId); return Task.CompletedTask; }));
            _constraintEditor.Content = Ui.Card("Επίλεξε τον κανόνα κενών που θέλεις να αλλάξεις", choices, collapsible: true);
        }
        _constraintEditor.BringIntoView();
    }

    private Control BuildConstraintCatalog(bool teachersOnly = true)
    {
        var search = new TextBox { Watermark = "Τι θέλεις να ισχύει; π.χ. κενά, ώρες, μάθημα, ημέρα" };
        var cards = new WrapPanel { Orientation = Orientation.Horizontal };
        var selectedScope = teachersOnly ? "teacher" : "all";
        void RenderCatalog()
        {
            cards.Children.Clear();
            foreach (var entry in ConstraintEntryCatalog.Entries.Where(e => (teachersOnly ? e.Scope == "teacher" : e.Scope != "teacher") && (selectedScope == "all" || e.Scope == selectedScope) &&
                         (e.Title + " " + ConstraintEntryCatalog.ScopeLabel(e.Scope)).Contains(search.Text ?? "", StringComparison.CurrentCultureIgnoreCase)))
            {
                var button = Ui.Button(entry.Title, async () => { if (_recordDraftDirty?.Invoke() == true && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθεί η τρέχουσα φόρμα;")) return; _constraintEditor.Content = BuildConstraintForm(entry); _constraintEditor.BringIntoView(); });
                button.Content = new StackPanel { Spacing = 4, Children = { new TextBlock { Text = entry.Title, TextWrapping = Avalonia.Media.TextWrapping.Wrap }, Ui.Secondary(ConstraintEntryCatalog.ScopeLabel(entry.Scope)) } };
                button.Width = 240; button.MinHeight = 76; button.Margin = new Avalonia.Thickness(0, 0, 8, 8); cards.Children.Add(button);
            }
            if (cards.Children.Count == 0) cards.Children.Add(Ui.Secondary("Δεν βρέθηκε κανόνας. Δοκίμασε άλλη λέξη ή επίλεξε «Όλα»."));
        }
        search.TextChanged += (_, _) => RenderCatalog(); RenderCatalog();
        return new StackPanel { Spacing = 12, Children = {
            Ui.Secondary("Διάλεξε κανόνα και συμπλήρωσε μόνο τις σχετικές επιλογές στην ίδια φόρμα. Για διαφορετικές ώρες ανά ημέρα χρησιμοποίησε το πλέγμα πιο κάτω."),
            NativeLayout.Segments(teachersOnly ? [("teacher", "Εκπαιδευτικός")] : [("all", "Όλα"), ("subject", "Μάθημα"), ("section", "Τμήμα"), ("room", "Αίθουσα"), ("global", "Κοινοί κανόνες")], selectedScope, value => { selectedScope = value; RenderCatalog(); }),
            search, new ScrollViewer { Content = cards, MaxHeight = 330 },
            new Expander { Header = "Άλλοι κανόνες και ισοδύναμες ρυθμίσεις", Content = Ui.Secondary("Μέγιστες συνεχόμενες ώρες, ισορροπία φόρτου και δίκαιη κατανομή: γενικοί κανόνες στις Ρυθμίσεις. Μεμονωμένα κενά: «Αποφυγή μεμονωμένων κενών». Για μηδενικά κενά: «Μέγιστα κενά την ημέρα» = 0. Ημερήσια επανάληψη: «Κατανομή μαθήματος σε ημέρες». Συνεχόμενα εργαστήρια: «Συνεχόμενες ώρες μαθήματος». Υποχρεωτική αίθουσα / εργαστήριο: ρύθμιση μαθήματος, ανάθεσης ή αίθουσας — οι πηγές εμφανίζονται παρακάτω.") }
        } };
    }

    private Control BuildConstraintForm(ConstraintEntry entry, JsonObject? existing = null, string? initialTeacher = null)
    {
        if (entry.Type == LessonSequenceData.Type) return BuildLessonSequenceForm(existing);
        initialTeacher ??= entry.Scope == "teacher" && _focusedConstraintTeacher.Length > 0 ? _focusedConstraintTeacher : null;
        var original = existing?.DeepClone().AsObject() ?? new JsonObject { ["id"] = "CTR_" + Guid.NewGuid().ToString("N")[..10].ToUpperInvariant(), ["scope"] = entry.Scope, ["constraint_type"] = entry.Type, ["is_hard"] = true, ["is_enabled"] = true, ["weight"] = 10 };
        if (existing is null && initialTeacher is not null) original["teacher_id"] = initialTeacher;
        if (!original.ContainsKey("is_hard")) original["is_hard"] = true;
        if (!original.ContainsKey("is_enabled")) original["is_enabled"] = true;
        if (!original.ContainsKey("weight")) original["weight"] = 10;
        if (existing is null)
        {
            foreach (var key in entry.Fields.Where(f => f is "max_period" or "period" or "max_hours" or "min_hours" or "target_hours" or "min_days" or "min_days_apart" or "min_daily_periods" or "min_consecutive_periods" or "max_count" or "max_days" or "desired_gaps" or "max_weekly_gaps"))
                original[key] = key switch { "target_hours" => Math.Min(5, ScheduleData.Periods(_school)), "max_period" or "max_hours" => ScheduleData.Periods(_school), "desired_gaps" or "max_weekly_gaps" => 0, "min_consecutive_periods" => 2, _ => 1 };
            if (entry.Type == "teacher_max_period") original.Remove("min_days");
            if (entry.Fields.Contains("use_school_leadership")) original["use_school_leadership"] = true;
        }
        var readers = new Dictionary<string, Func<JsonNode?>>();
        var panel = new StackPanel { Spacing = 12 };
        var fields = new WrapPanel { Orientation = Orientation.Horizontal };
        void Add(string key, Control control, Func<JsonNode?> read)
        {
            readers[key] = read;
            Avalonia.Automation.AutomationProperties.SetName(control, ConstraintFieldLabel(entry, key));
            fields.Children.Add(new StackPanel { Spacing = 5, MinWidth = 190, MaxWidth = 520, Margin = new Avalonia.Thickness(0, 0, 14, 12), Children = { new TextBlock { Text = ConstraintFieldLabel(entry, key), TextWrapping = Avalonia.Media.TextWrapping.Wrap }, control } });
        }
        foreach (var key in entry.Fields.Concat(new[] { "is_hard", "weight", "is_enabled" }))
        {
            if (key.EndsWith("_ids"))
            {
                var choices = new ChoiceCheckList(ScheduleData.Choices(_school, key.Replace("_ids", "s")), ConstraintStringValues(original[key]));
                Add(key, choices, () => choices.SelectedIds());
            }
            else if (key == "periods")
            {
                var hours = new WrapPanel();
                for (var hour = 1; hour <= Math.Max(ScheduleData.Periods(_school), ConstraintStringValues(original[key]).Append(Text(original["period"])).Select(x => int.TryParse(x, out var n) ? n : 0).DefaultIfEmpty().Max()); hour++) hours.Children.Add(new CheckBox { Content = $"{hour}η", Tag = hour, IsChecked = ConstraintStringValues(original[key]).Contains(hour.ToString()) || Text(original["period"]) == hour.ToString(), Margin = new Avalonia.Thickness(4) });
                Add(key, hours, () => new JsonArray(hours.Children.OfType<CheckBox>().Where(c => c.IsChecked == true).Select(c => JsonValue.Create((int)c.Tag!)).ToArray()));
            }
            else if (key == "time_slots")
            {
                var gridSchool = _school.DeepClone().AsObject();
                var frame = gridSchool["schedule_frame"] as JsonObject ?? new JsonObject();
                frame["periods_per_day"] = Math.Max(ScheduleData.Periods(_school), ScheduleData.Objects(original[key]).Select(slot => ScheduleData.I(slot, "period")).DefaultIfEmpty().Max());
                frame["days"] = new JsonArray(ScheduleData.Days(_school).Concat(ScheduleData.Objects(original[key]).Select(slot => Text(slot["day"]))).Distinct().Select(d => JsonValue.Create(d)).ToArray());
                gridSchool["schedule_frame"] = frame;
                var grid = SchoolStructureTools.AvailabilityGrid(() => gridSchool, "allowed");
                foreach (var cell in grid.Children.OfType<AvailabilityCell>()) { cell.AllowConditional = false; cell.SelectedItem = ScheduleData.Objects(original[key]).Any(s => Text(s["day"]) + ":" + Text(s["period"]) == cell.Tag?.ToString()) ? "blocked" : "allowed"; }
                Add(key, new ScrollViewer { Content = grid, HorizontalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto }, () => new JsonArray(grid.Children.OfType<AvailabilityCell>().Where(c => c.SelectedItem?.ToString() == "blocked").Select(c => { var parts = c.Tag!.ToString()!.Split(':'); return (JsonNode)new JsonObject { ["day"] = parts[0], ["period"] = int.Parse(parts[1]) }; }).ToArray()));
            }
            else if (key == "day")
            {
                var day = new ComboBox { ItemsSource = new[] { new EntityChoice("", entry.Type == "teacher_daily_hours_target" ? "Οποιαδήποτε ημέρα (επιλογή αλγορίθμου)" : entry.Type == "teacher_day_off" ? "Ελεύθερη ημέρα που επιλέγει το πρόγραμμα" : entry.Type == "teacher_section_day" ? "Επίλεξε ημέρα" : "Όλες οι ημέρες") }.Concat(ScheduleData.Days(_school).Concat(Text(original[key]).Length > 0 ? new[] { Text(original[key]) } : Array.Empty<string>()).Distinct().Select(d => new EntityChoice(d, ScheduleData.DayLabel(d)))).ToArray() };
                day.SelectedItem = day.Items.Cast<EntityChoice>().FirstOrDefault(c => c.Id == Text(original[key])) ?? day.Items[0];
                Add(key, day, () => (day.SelectedItem as EntityChoice)?.Id is { Length: > 0 } id ? JsonValue.Create(id) : null);
            }
            else if (key == "anchor_requirement_id")
            {
                var combo = new ComboBox { ItemsSource = ScheduleData.Objects(_school["teaching_requirements"]).Select(r => new EntityChoice(Text(r["id"]), ScheduleData.Name(_school, "teachers", Text(r["teacher_id"])) + " · " + ScheduleData.Name(_school, "subjects", Text(r["subject_id"])) + " · " + ScheduleData.Name(_school, "sections", Text(r["section_id"])))).ToArray() };
                combo.SelectedItem = combo.Items.Cast<EntityChoice>().FirstOrDefault(c => c.Id == Text(original[key]));
                Add(key, combo, () => JsonValue.Create((combo.SelectedItem as EntityChoice)?.Id));
            }
            else
            {
                var control = key is "teacher_id" or "subject_id" or "section_id" or "room_id"
                    ? Combo(key.Replace("_id", "s"), original[key], key != entry.Scope + "_id")
                    : EditorFor(key, original[key]);
                if (control is ComboBox combo && existing is null && !original.ContainsKey(key)) combo.SelectedIndex = -1;
                if (control is NumericUpDown numeric)
                {
                    var current = decimal.TryParse(Text(original[key]), out var stored) ? stored : (decimal?)null;
                    var maximum = key == "weight" ? 100 : key == "max_weekly_gaps" ? 60 : key == "desired_gaps" ? 6 : key.Contains("days") ? ScheduleData.Days(_school).Length : ScheduleData.Periods(_school);
                    numeric.Maximum = Math.Max(maximum, current ?? 0);
                    if (key is "weight" or "target_hours") numeric.Minimum = 1;
                    if (key == "min_consecutive_periods") numeric.Minimum = 2;
                    if (current is not null) numeric.Value = current;
                }
                Add(key, control, () => ReadEditors(new Dictionary<string, Control> { [key] = control }, new JsonObject())[key]?.DeepClone());
            }
        }
        JsonObject Read()
        {
            var rule = (JsonObject)original.DeepClone();
            foreach (var (key, read) in readers) { var value = read(); if (value is null || value is JsonValue && value.ToString() == "") rule.Remove(key); else rule[key] = value; }
            if (readers.ContainsKey("periods")) rule.Remove("period");
            return rule;
        }
        _constraintDraftRead = Read;
        var baseline = Read().ToJsonString(); _recordDraftDirty = () => Read().ToJsonString() != baseline;
        var preview = new ContentControl();
        void RefreshPreview() => preview.Content = Ui.Secondary(ConstraintRuleDescription(Read()));
        foreach (var control in fields.GetLogicalDescendants().OfType<Control>())
        {
            if (control is AdjacencyLinksEditor links) links.ValueChanged += (_, _) => RefreshPreview();
            else if (control is ComboBox combo) combo.SelectionChanged += (_, _) => RefreshPreview();
            else if (control is NumericUpDown numeric) numeric.ValueChanged += (_, _) => RefreshPreview();
            else if (control is Avalonia.Controls.Primitives.ToggleButton toggle) toggle.IsCheckedChanged += (_, _) => RefreshPreview();
            else if (control is TextBox text) text.TextChanged += (_, _) => RefreshPreview();
        }
        RefreshPreview();
        panel.Children.Add(Ui.Secondary("Υποχρεωτικός: πρέπει να τηρείται. Προτίμηση: επιτρέπεται απόκλιση και το REPORT θα δείξει το αποτέλεσμα. Μεγαλύτερο βάρος σημαίνει μεγαλύτερη προτεραιότητα." + (entry.Type == "teacher_daily_hours_target"
            ? " Ορίζεις ακριβώς πόσες ώρες διδασκαλίας θέλεις σε συγκεκριμένη ή τουλάχιστον μία οποιαδήποτε ημέρα. Μετρούν και οι δηλωμένες ώρες διδασκαλίας σε άλλα σχολεία. Το εβδομαδιαίο σύνολο των αναθέσεων διατηρείται. Οι ώρες δεν χρειάζεται να είναι συνεχόμενες."
            : " Κενή ημέρα ή κενές ώρες σημαίνουν όλη την εβδομάδα / ημέρα, όπου εφαρμόζεται.")));
        if (entry.Scope != "global" && !ScheduleData.Objects(_school[entry.Scope + "s"]).Any())
            panel.Children.Add(Ui.Secondary("Δεν υπάρχουν εγγραφές για «" + ConstraintEntryCatalog.ScopeLabel(entry.Scope) + "». Πρόσθεσε πρώτα το σχετικό στοιχείο στην αντίστοιχη ενότητα, ώστε να μπορείς να αποθηκεύσεις αυτόν τον κανόνα."));
        if (ConstraintEntryValidation.IsAllWeek(entry.Type)) panel.Children.Add(Ui.Secondary("Αυτός ο κανόνας εφαρμόζεται σε όλη την εβδομάδα. Αν παλαιότερη εγγραφή έχει ημέρα, διατηρείται στο αρχείο αλλά δεν περιορίζει τις ημέρες εφαρμογής του κανόνα."));
        panel.Children.Add(fields); panel.Children.Add(Ui.Secondary("Ο κανόνας που θα αποθηκευτεί:")); panel.Children.Add(preview);
        panel.Children.Add(NativeLayout.Row(Ui.Button("Προεπισκόπηση", () => { var rule = Read(); preview.Content = Ui.Secondary(ConstraintRuleDescription(rule)); return Task.CompletedTask; }), Ui.Button(existing is null ? "Αποθήκευση περιορισμού" : "Αποθήκευση αλλαγών", async () =>
        {
            if (_hasAvailabilityChanges && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένο πλέγμα", "Η αποθήκευση του κανόνα θα ανανεώσει τη σελίδα. Να απορριφθούν οι αλλαγές του πλέγματος;")) return;
            var rule = Read();
            ConstraintEntryValidation.Validate(_school, rule);
            var required = entry.Scope == "global" ? null : entry.Scope + "_id";
            if (required is not null && string.IsNullOrWhiteSpace(Text(rule[required]))) throw new InvalidOperationException("Επίλεξε " + ConstraintEntryCatalog.ScopeLabel(entry.Scope) + ".");
            if (entry.Type == "teacher_section_day" && string.IsNullOrWhiteSpace(Text(rule["day"]))) throw new InvalidOperationException("Επίλεξε συγκεκριμένη ημέρα για αυτόν τον κανόνα.");
            if (entry.Type == "teacher_section_day" && !Bool(rule["is_hard"])) throw new InvalidOperationException("Ο κανόνας εκπαιδευτικού και τμήματος σε ημέρα υποστηρίζεται μόνο ως υποχρεωτικός.");
            if (existing is not null) EnsureNativeSaved(await _services.Engine.ControlAsync("edit-record", new() { ["kind"] = "constraints", ["original"] = existing.DeepClone(), ["changes"] = rule }));
            else { var current = await _services.Store.LoadAsync(); ConstraintEntryValidation.Validate(current, rule); var rules = current["constraints"] as JsonArray ?? new JsonArray(); rules.Add(rule); current["constraints"] = rules; await _services.Store.SaveAsync(current); }
            _recordDraftDirty = null; _constraintEditor.Content = null; _services.Refresh(); await LoadAsync(); _status.Text = "Αποθηκεύτηκε: " + ConstraintRuleDescription(rule);
        }), Ui.Button("Ακύρωση", async () => { if (_recordDraftDirty?.Invoke() == true && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθούν οι αλλαγές;")) return; _recordDraftDirty = null; _constraintEditor.Content = null; })));
        return Ui.Card(entry.Title, panel, collapsible: true);
    }

    private string ConstraintFieldLabel(ConstraintEntry entry, string key) => key switch
    {
        "min_days" when entry.Type == "teacher_max_period" => "Ελάχιστες εργάσιμες ημέρες (κενό = όλες)",
        "max_period" => "Τελευταία επιτρεπτή ώρα",
        "period" when entry.Type == "teacher_start_period" => "Πρώτη ώρα διδασκαλίας",
        "period" when entry.Type == "section_early_finish" => "Λήξη έως την ώρα",
        "desired_gaps" when entry.Type == "teacher_max_gaps" => "Μέγιστα κενά ανά ημέρα",
        "weight" => "Προτεραιότητα προτίμησης (1–100)",
        _ => Label(key)
    };

    private static IEnumerable<string> ConstraintStringValues(JsonNode? value) => value is JsonArray array ? array.Select(x => x?.ToString() ?? "") : Array.Empty<string>();

    private string ConstraintRuleDescription(JsonObject rule)
    {
        if (Text(rule["constraint_type"]) == "teacher_daily_hours_target")
        {
            var when = Text(rule["day"]) is { Length: > 0 } day ? ScheduleData.DayLabel(day) : "τουλάχιστον μία οποιαδήποτε ημέρα (επιλογή αλγορίθμου)";
            return $"{ScheduleData.Name(_school, "teachers", Text(rule["teacher_id"]))}: ακριβώς {Text(rule["target_hours"])} ώρες διδασκαλίας · {when}"
                + (!rule.ContainsKey("is_hard") || Bool(rule["is_hard"]) ? " · Υποχρεωτικός" : " · Προτίμηση · Βάρος " + Text(rule["weight"], "10"))
                + (rule["is_enabled"]?.ToString() == "false" ? " · Ανενεργός" : "");
        }
        if (Text(rule["constraint_type"]) == LessonSequenceData.Type)
            return LessonSequenceData.Describe(_school, rule) + (!rule.ContainsKey("is_hard") || Bool(rule["is_hard"]) ? " · Υποχρεωτικός" : " · Προτίμηση · Βάρος " + Text(rule["weight"], "10"));
        var parts = new List<string> { ConstraintEntryCatalog.Title(Text(rule["scope"]), Text(rule["constraint_type"])) };
        foreach (var (key, node) in rule)
        {
            if (node is null || key is "id" or "scope" or "constraint_type" || node.ToString() is "" or "[]") continue;
            string value;
            if (key is "teacher_ids" or "subject_ids" or "section_ids") value = string.Join(", ", ConstraintStringValues(node).Select(id => ScheduleData.Name(_school, key.Replace("_ids", "s"), id)));
            else if (key == "periods") value = string.Join(", ", ConstraintStringValues(node).Select(x => x + "η"));
            else if (key == "time_slots") value = string.Join(", ", ScheduleData.Objects(node).Select(slot => ScheduleData.DayLabel(Text(slot["day"])) + " " + Text(slot["period"]) + "η"));
            else if (key == "day" && ConstraintEntryValidation.IsAllWeek(Text(rule["constraint_type"]))) value = ScheduleData.DayLabel(Text(node)) + " (παλαιότερη τιμή, δεν εφαρμόζεται — ο κανόνας αφορά όλη την εβδομάδα)";
            else if (key == "is_hard") value = Bool(node) ? "Υποχρεωτικός" : "Προτίμηση";
            else if (key is "is_enabled" or "use_school_leadership") value = Bool(node) ? "Ναι" : "Όχι";
            else if (key == "anchor_requirement_id") value = ConstraintAssignmentName(Text(node));
            else if (key == "adjacency_links") value = string.Join(", ", ScheduleData.Objects(node).Select(link => ConstraintAssignmentName(Text(link["requirement_id"])) + " (" + (Text(link["order"]) switch { "before" => "αμέσως πριν", "after" => "αμέσως μετά", _ => "οποιαδήποτε σειρά" }) + ")"));
            else { var detail = DetailPart(key, node); if (detail.Length > 0) parts.Add(detail); continue; }
            parts.Add(Label(key) + ": " + value);
        }
        return string.Join(" · ", parts);
    }
    private string ConstraintAssignmentName(string id)
    {
        var rule = ScheduleData.Objects(_school["teaching_requirements"]).FirstOrDefault(r => Text(r["id"]) == id);
        return rule is null ? id : ScheduleData.Name(_school, "teachers", Text(rule["teacher_id"])) + " / " + ScheduleData.Name(_school, "subjects", Text(rule["subject_id"])) + " / " + ScheduleData.Name(_school, "sections", Text(rule["section_id"]));
    }
}
