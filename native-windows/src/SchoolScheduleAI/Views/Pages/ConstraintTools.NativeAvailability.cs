using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public static partial class ConstraintTools
{
    public static Control NativeAvailability(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status, Action<bool> dirty, Action<string>? editRule = null, string initialScope = "teacher", string? initialTarget = null, Func<Task<bool>>? beforeSave = null, Action<string>? editGapRule = null, bool teacherOnly = false, bool nonTeacherOnly = false)
    {
        var unsaved = Ui.Secondary("");
        var cycleHelp = Ui.Secondary("");
        var scope = initialScope; var target = new ComboBox { MinWidth = 260 }; var selected = "";
        var grid = SchoolStructureTools.AvailabilityGrid(school, null); var stats = new ContentControl();
        var hard = new ComboBox { ItemsSource = new[] { new EntityChoice("hard", "Υποχρεωτικός (κλειδαριά)"), new EntityChoice("soft", "Προτίμηση (με βάρος)") }, SelectedIndex = 0, Width = 260 };
        var weight = new Slider { Minimum = 1, Maximum = 100, Value = 100, Width = 220 }; var weightLabel = Ui.Secondary("Προτεραιότητα: 100/100");
        var gapShortcut = Ui.Button("Ρύθμιση κενών", () => { editGapRule?.Invoke(selected); return Task.CompletedTask; });
        var weightPanel = new StackPanel { Spacing = 8, Children = { Ui.Secondary("Αυστηρότητα & βάρος περιορισμών «Απαγορεύεται»"), NativeLayout.Row(hard, weightLabel, weight) } };
        var roomEnabled = new CheckBox { Content = "Ενεργή διαθεσιμότητα αίθουσας", IsChecked = true, IsVisible = false };
        var requiredRoom = new ComboBox { MinWidth = 260 };
        Avalonia.Automation.AutomationProperties.SetAutomationId(requiredRoom, "availability-subject-room");
        var subjectRoomPanel = new StackPanel { Spacing = 6, IsVisible = false, Children = {
            Ui.Secondary("Υποχρεωτική αίθουσα μαθήματος"), requiredRoom,
            Ui.Secondary("Ισχύει για όλες τις αναθέσεις. Η αίθουσα και οι ώρες αποθηκεύονται μαζί με Αποθήκευση πλέγματος.")
        } };
        var empty = NativeLayout.Empty("Δεν υπάρχουν εγγραφές για αυτή την κατηγορία.", "Πρόσθεσε στοιχεία στις αντίστοιχες σελίδες.");
        var content = new StackPanel { Spacing = 12 }; var baseline = ""; var baselineGrid = ""; var loading = false;
        var related = new StackPanel { Spacing = 6 };
        ExternalAvailabilityDraft? draft = null;
        async Task OpenExternal(string? day = null, int? period = null, string? commitmentId = null) { if (scope != "teacher" || selected.Length == 0) return; if (Snapshot() != baseline) { status("Αποθήκευσε ή ακύρωσε πρώτα τις αλλαγές του πλέγματος."); return; } if (beforeSave is not null && !await beforeSave()) return; try { await new ExternalSchoolDialog(services, school(), selected, day, period, commitmentId).ShowAsync(); await reload(); } catch (Exception ex) { await services.Dialogs.ErrorAsync(ex.Message); } }
        JsonArray ExternalChanges() => draft?.Changes() ?? new JsonArray();
        JsonObject GridValues()
        {
            var values = SchoolStructureTools.ReadAvailabilityGrid(grid);
            foreach (var cell in grid.Children.OfType<AvailabilityCell>().Where(c => c.EffectiveStatus is "external" or "travel"))
            {
                var key = cell.Tag!.ToString()!.Split(':');
                if (values[key[0]] is not JsonObject) values[key[0]] = new JsonObject();
                values[key[0]]![key[1]] = cell.EffectiveStatus;
            }
            return values;
        }
        string GridSnapshot() => GridValues().ToJsonString() + ExternalChanges().ToJsonString() + $"/{scope}/{selected}/{hard.SelectedIndex}/{weight.Value}/{roomEnabled.IsChecked}/{(scope == "subject" ? SelectedId(requiredRoom, "") : "")}";
        string Snapshot() => GridValues().ToJsonString() + ExternalChanges().ToJsonString() + $"/{scope}/{selected}/{hard.SelectedIndex}/{weight.Value}/{roomEnabled.IsChecked}/{(scope == "subject" ? SelectedId(requiredRoom, "") : "")}";
        void Update()
        {
            if (loading) return;
            var cells = grid.Children.OfType<AvailabilityCell>().ToArray();
            stats.Content = NativeLayout.Stats(("Επιτρέπεται", cells.Count(c => c.EffectiveStatus == "allowed").ToString()), ("Απαγορεύεται", cells.Count(c => c.EffectiveStatus == "blocked").ToString()), ("Προτίμηση αποφυγής", cells.Count(c => c.EffectiveStatus == "conditional").ToString()), ("Άλλο σχολείο", cells.Count(c => c.EffectiveStatus == "external").ToString()), ("Μετακίνηση", cells.Count(c => c.EffectiveStatus == "travel").ToString()));
            weight.IsVisible = weightLabel.IsVisible = hard.SelectedIndex == 1; weightLabel.Text = $"Προτεραιότητα: {(int)weight.Value}/100";
            var changed = baseline.Length > 0 && Snapshot() != baseline;
            unsaved.Text = changed ? "Μη αποθηκευμένες αλλαγές — πάτησε Αποθήκευση πλέγματος." : "Οι επιλογές του πλέγματος είναι αποθηκευμένες.";
            dirty(changed);
        }
        void LoadSelected()
        {
            loading = true; selected = SelectedId(target, "");
            services.Session["availability_scope"] = scope; services.Session["availability_target"] = selected;
            cycleHelp.Text = scope == "teacher"
                ? "Επιτρέπεται → Απαγορεύεται → Αποφυγή → Άλλο σχολείο → Μετακίνηση → Επιτρέπεται"
                : scope == "room" ? "Επιτρέπεται ↔ Απαγορεύεται"
                : "Επιτρέπεται → Απαγορεύεται → Αποφυγή → Επιτρέπεται";
            SchoolStructureTools.LoadAvailabilityGrid(grid, school(), scope, selected);
            draft = scope == "teacher" ? new ExternalAvailabilityDraft(school(), selected, grid.Children.OfType<AvailabilityCell>().ToDictionary(c => c.Tag?.ToString() ?? "", c => c.SelectedItem?.ToString() ?? "allowed")) : null;
            var externalSlots = scope == "teacher" ? ExternalSchoolDisplay.Slots(school(), selected) : new Dictionary<string, ExternalSchoolDisplay.Slot>();
            var projected = scope == "teacher" ? AvailabilityProjection.Rules(school(), selected) : new Dictionary<string, ProjectedAvailability>();
            foreach (var cell in grid.Children.OfType<AvailabilityCell>())
            {
                cell.AllowConditional = scope != "room";
                var tag = cell.Tag?.ToString() ?? "";
                var parts = tag.Split(':'); var period = parts.Length == 2 && int.TryParse(parts[1], out var p) ? p : 1;
                externalSlots.TryGetValue(tag, out var slot);
                void SetDraft(string value)
                {
                    if (draft is null) { cell.SelectedItem = value; return; }
                    draft.Set(tag, value); var slots = draft.Slots(); loading = true;
                    foreach (var item in grid.Children.OfType<AvailabilityCell>())
                    {
                        var key = item.Tag?.ToString() ?? ""; item.SelectedItem = draft.Ordinary(key);
                        if (slots.TryGetValue(key, out var changed)) item.SetProjection(changed.Kind, changed.Label, null, locked: changed.Kind == "travel" && !changed.Manual);
                        else if (!draft.HasChange(key) && projected.TryGetValue(key, out var source)) item.SetProjection(source.Hard ? "blocked" : "conditional", string.Join("; ", source.Reasons), null);
                        else item.SetProjection(null, null, null);
                    }
                    loading = false; Update();
                }
                cell.ConfigureCycle(next =>
                {
                    var currentSlots = draft?.Slots() ?? externalSlots;
                    if (cell.EffectiveStatus == "travel" && currentSlots.TryGetValue(tag, out var externalSlot) && !externalSlot.Manual) { _ = OpenExternal(parts[0], period, externalSlot.CommitmentId); return; }
                    if (projected.TryGetValue(tag, out var ruleSource) && draft?.HasChange(tag) != true) { editRule?.Invoke(ruleSource.RuleIds[0]); return; }
                    SetDraft(next);
                }, includeExternal: scope == "teacher" && !projected.ContainsKey(tag));
                if (slot is not null) { cell.SetProjection(slot.Kind, slot.Label, null, locked: slot.Kind == "travel" && !slot.Manual); continue; }
                projected.TryGetValue(cell.Tag?.ToString() ?? "", out var projection);
                cell.SetProjection(projection is null ? null : projection.Hard ? "blocked" : "conditional", projection is null ? null : string.Join("; ", projection.Reasons), projection is null ? null : () => editRule?.Invoke(projection.RuleIds[0]));
            }
            related.Children.Clear();
            foreach (var pair in projected.Values.SelectMany(p => p.RuleIds.Zip(p.Reasons)).DistinctBy(p => p.First))
                related.Children.Add(Ui.Button(pair.Second, () => { editRule?.Invoke(pair.First); return Task.CompletedTask; }));
            SchoolStructureTools.LoadAvailabilityGrid(grid, school(), scope, selected);
            var room = Objects(school()["rooms"]).FirstOrDefault(r => S(r, "id") == selected);
            roomEnabled.IsChecked = room is null || !room.ContainsKey("availability_enabled") || B(room, "availability_enabled", true);
            gapShortcut.IsVisible = scope == "teacher" && selected.Length > 0 && editGapRule is not null; weightPanel.IsVisible = scope != "room" && selected.Length > 0; roomEnabled.IsVisible = scope == "room" && selected.Length > 0;
            content.IsVisible = selected.Length > 0; empty.IsVisible = !content.IsVisible;
            var targetField = scope + "_id";
            var first = Objects(school()["constraints"]).FirstOrDefault(r => (!r.ContainsKey("is_enabled") || B(r, "is_enabled", true)) && S(r, targetField) == selected && (scope == "teacher" ? new[] { "unavailable", "mandatory_off", "specific_period_off" }.Contains(S(r, "constraint_type")) : S(r, "constraint_type") == scope + "_unavailable"));
            hard.SelectedIndex = first is null || !first.ContainsKey("is_hard") || B(first, "is_hard", true) ? 0 : 1;
            weight.Value = Math.Clamp(I(first, "weight", 100), 1, 100);
            subjectRoomPanel.IsVisible = scope == "subject" && selected.Length > 0;
            requiredRoom.ItemsSource = new[] { new EntityChoice("", "Καμία συγκεκριμένη αίθουσα") }.Concat(ScheduleData.Choices(school(), "rooms")).ToArray();
            Select(requiredRoom, S(Objects(school()["subjects"]).FirstOrDefault(s => S(s, "id") == selected), "required_room_id"));
            if (requiredRoom.SelectedItem is null) requiredRoom.SelectedIndex = 0;
            baseline = Snapshot(); baselineGrid = GridSnapshot(); loading = false; Update();
        }
        void Targets()
        {
            loading = true; target.ItemsSource = ScheduleData.Choices(school(), scope switch { "teacher" => "teachers", "subject" => "subjects", "section" => "sections", _ => "rooms" }); target.SelectedIndex = 0; if (initialTarget is not null) { Select(target, initialTarget); initialTarget = null; } loading = false; LoadSelected();
        }
        Control? scopeControl = null;
        scopeControl = NativeLayout.Segments(nonTeacherOnly ? [("subject", "Μάθημα"), ("section", "Τμήμα"), ("room", "Αίθουσα")] : [("teacher", "Εκπαιδευτικός"), ("subject", "Μάθημα"), ("section", "Τμήμα"), ("room", "Αίθουσα")], scope, async value =>
        {
            if (Snapshot() != baseline && !await services.Dialogs.ConfirmAsync("Αλλαγές πλέγματος", "Να απορριφθούν οι μη αποθηκευμένες επιλογές;")) { NativeLayout.SelectSegment(scopeControl!, scope); return; }
            scope = value; Targets();
        });
        target.SelectionChanged += async (_, _) =>
        {
            if (loading) return;
            if (Snapshot() != baseline && !await services.Dialogs.ConfirmAsync("Αλλαγές πλέγματος", "Να απορριφθούν οι μη αποθηκευμένες επιλογές;")) { loading = true; Select(target, selected); loading = false; return; }
            LoadSelected();
        };
        foreach (var cell in grid.Children.OfType<AvailabilityCell>()) cell.StateChanged += (_, _) => Update();
        hard.SelectionChanged += (_, _) => Update(); weight.PropertyChanged += (_, e) => { if (e.Property == Slider.ValueProperty) Update(); }; roomEnabled.IsCheckedChanged += (_, _) => Update();
        requiredRoom.SelectionChanged += (_, _) => Update();
        content.Children.Add(stats);
        content.Children.Add(Ui.Secondary("Κάθε κλικ αλλάζει την κατάσταση του κελιού."));
        content.Children.Add(cycleHelp);
        content.Children.Add(Ui.Secondary("Οι αλλαγές εφαρμόζονται με «Αποθήκευση πλέγματος». Το λουκέτο και η απαραίτητη αυτόματη μετακίνηση ανοίγουν τον κανόνα που καθορίζει την ώρα."));
        
        content.Children.Add(unsaved);
        content.Children.Add(new ScrollViewer { Content = grid, HorizontalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto });
        content.Children.Add(related);
        content.Children.Add(NativeLayout.Row(Ui.Button("Αποθήκευση πλέγματος", async () => await Save(false)), Ui.Button("Καθαρισμός πλέγματος", async () => { if (await services.Dialogs.ConfirmAsync("Καθαρισμός πλέγματος", "Να καθαριστεί η διαθεσιμότητα της επιλογής;")) await Save(true); }), Ui.Button("Ακύρωση αλλαγών πλέγματος", () => { LoadSelected(); return Task.CompletedTask; })));
        async Task Save(bool clear)
        {
            if (beforeSave is not null && !await beforeSave()) return;
            var payload = new JsonObject { ["scope"] = scope, ["target_id"] = selected, ["grid"] = clear ? new JsonObject() : GridValues(), ["clear"] = clear, ["is_hard"] = hard.SelectedIndex == 0, ["weight"] = (int)weight.Value, ["is_enabled"] = roomEnabled.IsChecked == true };
            if (scope == "subject") payload["required_room_id"] = string.IsNullOrEmpty(SelectedId(requiredRoom, "")) ? null : SelectedId(requiredRoom, "");
            if (scope == "teacher" && !clear) payload["external_changes"] = ExternalChanges();
            var saveGrid = clear || GridSnapshot() != baselineGrid;
            if (!saveGrid) { status("Δεν υπάρχουν αλλαγές για αποθήκευση."); return; }
            var result = await services.Engine.ControlAsync("set-availability-grid", payload);
            if (result["status"]?.ToString() == "error") throw new InvalidOperationException(Result(result));
            baseline = Snapshot(); dirty(false); status(Result(result)); services.Refresh(); await reload();
        }
        Targets();
        var selection = NativeLayout.Row(scopeControl, target); selection.IsVisible = !teacherOnly;
        return new StackPanel { Spacing = 12, Children = { selection, gapShortcut, subjectRoomPanel, weightPanel, roomEnabled, empty, content } };
    }
}
