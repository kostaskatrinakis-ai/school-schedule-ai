using System.Text.Json.Nodes;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private Control BuildNativeRooms()
    {
        JsonObject? editing = null;
        var name = Ui.Box(); name.Watermark = "Όνομα αίθουσας"; Avalonia.Automation.AutomationProperties.SetAutomationId(name, "room-name"); Avalonia.Automation.AutomationProperties.SetName(name, "Όνομα αίθουσας"); name.Width = 260;
        var capacity = new NumericUpDown { Minimum = 1, Maximum = 80, Value = 25, Width = 110 };
        var lab = new CheckBox { Content = "Εργαστήριο" };
        var usage = new ComboBox { ItemsSource = new[] { new EntityChoice("general", "Γενική"), new EntityChoice("section_home", "Έδρα τμήματος"), new EntityChoice("subject_specific", "Για μάθημα"), new EntityChoice("mixed", "Τμήμα + μάθημα") }, SelectedIndex = 0, Width = 220 };
        var section = new ComboBox { ItemsSource = ScheduleData.Choices(_school, "sections", true), SelectedIndex = 0, Width = 210 };
        var subject = new ComboBox { ItemsSource = ScheduleData.Choices(_school, "subjects", true), SelectedIndex = 0, Width = 260 };
        var sectionField = NativeField("Τμήμα", section); var subjectField = NativeField("Μάθημα", subject);
        void Associations() { var value = (usage.SelectedItem as EntityChoice)?.Id; sectionField.IsVisible = value is "section_home" or "mixed"; subjectField.IsVisible = value is "subject_specific" or "mixed"; }
        usage.SelectionChanged += (_, _) => Associations(); Associations();
        subject.SelectionChanged += (_, _) => { if (subject.SelectedItem is EntityChoice choice) lab.IsChecked = Bool((_school["subjects"] as JsonArray)?.OfType<JsonObject>().FirstOrDefault(s => Text(s["id"]) == choice.Id)?["is_lab"]); };
        var save = Ui.Button("Προσθήκη", async () =>
        {
            var room = editing?.DeepClone().AsObject() ?? new JsonObject { ["id"] = "ROOM_" + Guid.NewGuid().ToString("N")[..10].ToUpperInvariant() };
            var mode = (usage.SelectedItem as EntityChoice)?.Id ?? "general";
            room["name"] = name.Text?.Trim(); room["capacity"] = (int)(capacity.Value ?? 25); room["is_lab"] = lab.IsChecked == true; room["usage_mode"] = mode;
            room["assigned_section_id"] = sectionField.IsVisible ? (section.SelectedItem as EntityChoice)?.Id : null;
            room["supported_subject_ids"] = subjectField.IsVisible && subject.SelectedItem is EntityChoice { Id.Length: > 0 } choice ? new JsonArray(choice.Id) : new JsonArray();
            var rooms = CloneArray(_school["rooms"]);
            for (var i = rooms.Count - 1; i >= 0; i--) if (Text(rooms[i]?["id"]) == Text(room["id"])) rooms.RemoveAt(i);
            rooms.Add(room);
            EnsureNativeSaved(await _services.Engine.ControlAsync("bulk-save-rooms", new() { ["rooms"] = rooms, ["expected_revision"] = _school["_native_expected_revision"]?.DeepClone() }));
            _services.Refresh(); await LoadAsync();
        }); save.Classes.Add("primary");
        void Validate() => save.IsEnabled = !string.IsNullOrWhiteSpace(name.Text);
        name.TextChanged += (_, _) => Validate(); Validate();
        var cancel = Ui.Button("Ακύρωση επεξεργασίας", async () => { await LoadAsync(); }); cancel.IsVisible = false;
        var roomsData = (_school["rooms"] as JsonArray ?? []).OfType<JsonObject>().ToArray();
        void Edit(JsonObject item)
        {
            editing = item; name.Text = Text(item["name"]); capacity.Value = Int(item["capacity"]); lab.IsChecked = Bool(item["is_lab"]);
            SelectChoice(usage, Text(item["usage_mode"])); SelectChoice(section, Text(item["assigned_section_id"])); SelectChoice(subject, Text((item["supported_subject_ids"] as JsonArray)?.FirstOrDefault()));
            save.Content = "Αποθήκευση αλλαγών"; cancel.IsVisible = true;
        }
        Control table = roomsData.Length == 0 ? NativeLayout.Empty("Δεν υπάρχουν αίθουσες ακόμη", "Πρόσθεσε την πρώτη σου αίθουσα παραπάνω.") : NativeLayout.Table(roomsData,
            ("Διόρθωση", .7, room => Ui.Button("Διόρθωση", () => { Edit(room); return Task.CompletedTask; })),
            ("Αίθουσα", 2, room => NativeLayout.Cell(ScheduleData.Name(_school, "rooms", Text(room["id"])))),
            ("Χρήση", 1, room => NativeLayout.Cell(Text(room["usage_mode"]) switch { "section_home" => "Έδρα τμήματος", "subject_specific" => "Για μάθημα", "mixed" => "Τμήμα + μάθημα", _ => "Γενική" })),
            ("Τμήμα", 1, room => NativeLayout.Cell(EntityName("sections", Text(room["assigned_section_id"])))),
            ("Χωρητικότητα", .8, room => NativeLayout.Cell(Text(room["capacity"]))),
            ("Ενέργεια", .7, room => NativeDeleteButton("room", room)));
        if (table is DataGrid roomTable) { roomTable.MinHeight = 320; roomTable.MaxHeight = 740; roomTable.Height = Math.Clamp(roomsData.Length * 38 + 48, 320, 740); }
        return Ui.Card("Αίθουσες", new StackPanel { Spacing = 14, Children = { RecordTransferBar("rooms", "αιθουσών"), new Separator(),
            NativeLayout.Row(name, NativeField("Χωρητικότητα", capacity), lab, save, cancel), NativeLayout.Row(NativeField("Χρήση", usage), sectionField, subjectField), new Separator(),
            new Expander { Header = $"Καταχωρημένες αίθουσες · {roomsData.Length}", IsExpanded = true, HorizontalContentAlignment = HorizontalAlignment.Stretch, Content = table } } }, CollectionExcelMenu("rooms"), collapsible: true, initiallyExpanded: false);
    }
    private static Control NativeField(string label, Control control)
    {
        Avalonia.Automation.AutomationProperties.SetName(control, label);
        return new StackPanel { Spacing = 4, Children = { Ui.Secondary(label), control } };
    }
    private static void SelectChoice(ComboBox combo, string id) => combo.SelectedItem = combo.ItemsSource!.Cast<EntityChoice>().FirstOrDefault(c => c.Id == id) ?? combo.ItemsSource!.Cast<EntityChoice>().FirstOrDefault();
}
