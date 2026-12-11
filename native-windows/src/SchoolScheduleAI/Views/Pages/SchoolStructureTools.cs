using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public static partial class SchoolStructureTools
{
    public static Control ForPage(string key, AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status) => key switch
    {
        "teachers" => TeacherAvailability(services, school, reload, status),
        "subjects" => SubjectCurriculumTools(services, school, status),
        "sections" => new StackPanel { Spacing = 12, Children = { SectionBuilders(services, school, reload, status), RoomsEditor(services, school, reload, status) } },
        "teaching_requirements" => CurriculumTools(services, school, reload, status),
        _ => new Panel()
    };

    private static Control TeacherAvailability(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var teacher = new ComboBox { MinWidth = 260 };
        var hard = new CheckBox { Content = "Οι αποκλεισμένες ώρες είναι υποχρεωτικές", IsChecked = true };
        var weight = new NumericUpDown { Minimum = 1, Maximum = 100, Value = 100, Width = 120 };
        var grid = AvailabilityGrid(school, null);
        void LoadSelected()
        {
            if (teacher.SelectedItem is EntityChoice choice) LoadAvailabilityGrid(grid, school(), "teacher", choice.Id);
            else ClearAvailabilityGrid(grid);
        }
        void RefreshTeachers()
        {
            teacher.ItemsSource = ScheduleData.Choices(school(), "teachers");
            teacher.SelectedIndex = 0;
            LoadSelected();
        }
        teacher.SelectionChanged += (_, _) => LoadSelected();
        RefreshTeachers();
        var apply = Button("Αποθήκευση διαθεσιμότητας", async () =>
        {
            if (teacher.SelectedItem is not EntityChoice choice || string.IsNullOrWhiteSpace(choice.Id)) return;
            var payload = new JsonObject
            {
                ["scope"] = "teacher",
                ["target_id"] = choice.Id,
                ["grid"] = ReadAvailabilityGrid(grid),
                ["is_hard"] = hard.IsChecked == true,
                ["weight"] = (int)(weight.Value ?? 100)
            };
            status(Result(await services.Engine.ControlAsync("set-availability-grid", payload)));
            services.Refresh();
            await reload();
            LoadSelected();
        });
        var clear = Button("Καθαρισμός διαθεσιμότητας", async () =>
        {
            if (teacher.SelectedItem is not EntityChoice choice || string.IsNullOrWhiteSpace(choice.Id)) return;
            status(Result(await services.Engine.ControlAsync("set-availability-grid", new JsonObject { ["scope"] = "teacher", ["target_id"] = choice.Id, ["clear"] = true, ["grid"] = new JsonObject() })));
            services.Refresh();
            await reload();
            ClearAvailabilityGrid(grid);
        });
        return Ui.Card("Διαθεσιμότητα εκπαιδευτικού", new StackPanel { Spacing = 10, Children = { Ui.Secondary("Φορτώνει τις αποθηκευμένες απαγορευμένες ή υπό προϋποθέσεις ώρες και ενημερώνει τους αντίστοιχους κανόνες."), Row(new TextBlock { Text = "Εκπαιδευτικός" }, teacher, hard, new TextBlock { Text = "Βάρος" }, weight), grid, Row(apply, clear) } });
    }

    private static Control SectionBuilders(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var grade = Box("1");
        var total = Num(0, 999, 60);
        var max = Num(1, 99, 25);
        var memberIds = Box();
        var preset = new ComboBox { ItemsSource = new[] { "language", "stem", "single", "custom" }, SelectedItem = "language", Width = 160 };
        var parallel = Box("LANG_A_1");
        var replace = new CheckBox { Content = "Αντικατάσταση συγκρουόμενων ομάδων", IsChecked = true };
        var frenchCount = Num(0, 999, 0); var germanCount = Num(0, 999, 0);
        var frenchMembers = Box(); var germanMembers = Box();
        var groupACount = Num(0, 999, 0); var groupBCount = Num(0, 999, 0);
        var groupAMembers = Box(); var groupBMembers = Box();
        var separatePrimary = new CheckBox { Content = "Ξεχωριστές ώρες κύριου μαθήματος", IsChecked = true };
        var singleSubject = Box(); var singleName = Box(); var singleCount = Num(0, 999, 0);
        var customSpecs = Box(); var customCounts = Box(); var customMemberCounts = Box();
        var convertGrade = Box("1");
        var report = new ContentControl { Content = Ui.Secondary("Τα αποτελέσματα των εργαλείων τμημάτων θα εμφανιστούν εδώ.") };
        return Ui.Card("Εργαλεία δομής τμημάτων", new StackPanel
        {
            Spacing = 14,
            Children =
            {
                Ui.Secondary("Δημιουργεί βασικά τμήματα και ομάδες διδασκαλίας. Για τα μέλη γράψε κωδικούς τμημάτων με κόμμα."),
                Field("Τάξη", grade), Field("Σύνολο μαθητών", total), Field("Μέγιστοι μαθητές ανά τμήμα", max),
                Row(Button("Προεπισκόπηση τμημάτων", async()=> await RunSectionBuilder(true)), Button("Δημιουργία τμημάτων", async()=> { await RunSectionBuilder(false); await reload(); })),
                Ui.Secondary("Ομάδες διδασκαλίας"),
                Field("Τύπος ομάδων", preset), Field("Τμήματα μέλη", memberIds), Field("Κωδικός παράλληλης ομάδας", parallel), replace,
                Row(Field("Γαλλικά σύνολο", frenchCount), Field("Γερμανικά σύνολο", germanCount)),
                Field("Γαλλικά ανά τμήμα: A1=12, A2=10", frenchMembers), Field("Γερμανικά ανά τμήμα", germanMembers),
                Row(Field("Ομάδα Α / Τεχνολογία", groupACount), Field("Ομάδα Β / Πληροφορική", groupBCount)),
                Field("Ομάδα Α ανά τμήμα", groupAMembers), Field("Ομάδα Β ανά τμήμα", groupBMembers), separatePrimary,
                Row(Field("Μάθημα μίας ομάδας", singleSubject), Field("Όνομα μίας ομάδας", singleName), Field("Μαθητές μίας ομάδας", singleCount)),
                Field("Προσαρμοσμένες ομάδες: ΜΑΘΗΜΑ=Ετικέτα, ΜΑΘΗΜΑ2=Ετικέτα", customSpecs), Field("Μαθητές προσαρμοσμένων ομάδων: 12, 13", customCounts), Field("Μαθητές ανά τμήμα για προσαρμοσμένες ομάδες: ΜΑΘΗΜΑ:A1=6|A2=7; ΜΑΘΗΜΑ2:A1=8", customMemberCounts),
                Row(Button("Προεπισκόπηση ομάδων", async()=> await RunGroupBuilder(true)), Button("Δημιουργία ομάδων", async()=> { await RunGroupBuilder(false); await reload(); })),
                Ui.Secondary("Μετατροπή παλιών ξενόγλωσσων τμημάτων σε ομάδες διδασκαλίας"),
                Field("Τάξη", convertGrade), Button("Μετατροπή ξενόγλωσσων τμημάτων", async()=> { var result = await services.Engine.ControlAsync("convert-legacy-language-sections", new JsonObject { ["grade"] = convertGrade.Text ?? "" }); report.Content = ReportView.Build(result, school: school()); status(Result(result)); await reload(); }),
                report
            }
        });

        async Task RunSectionBuilder(bool preview)
        {
            var payload = new JsonObject { ["grade_num"] = grade.Text ?? "1", ["total_students"] = (int)(total.Value ?? 0), ["max_students_per_section"] = (int)(max.Value ?? 25), ["preview_only"] = preview };
            var result = await services.Engine.ControlAsync("build-general-sections", payload);
            report.Content = ReportView.Build(result, school: school());
            status(Result(result));
        }
        async Task RunGroupBuilder(bool preview)
        {
            var payload = new JsonObject
            {
                ["preset"] = preset.SelectedItem?.ToString() ?? "language",
                ["member_section_ids"] = ArrayFromCsv(memberIds.Text),
                ["parallel_group_id"] = parallel.Text ?? "",
                ["replace_conflicts"] = replace.IsChecked == true,
                ["preview_only"] = preview,
                ["french_count"] = (int)(frenchCount.Value ?? 0),
                ["german_count"] = (int)(germanCount.Value ?? 0),
                ["french_member_counts"] = CountsFromText(frenchMembers.Text),
                ["german_member_counts"] = CountsFromText(germanMembers.Text),
                ["group_a_count"] = (int)(groupACount.Value ?? 0),
                ["group_b_count"] = (int)(groupBCount.Value ?? 0),
                ["group_a_member_counts"] = CountsFromText(groupAMembers.Text),
                ["group_b_member_counts"] = CountsFromText(groupBMembers.Text),
                ["separate_primary_hours"] = separatePrimary.IsChecked == true,
                ["subject_id"] = singleSubject.Text ?? "",
                ["name"] = singleName.Text ?? "",
                ["student_count"] = (int)(singleCount.Value ?? 0),
                ["custom_group_specs"] = CustomSpecs(customSpecs.Text),
                ["custom_counts"] = IntArray(customCounts.Text),
                ["custom_member_counts"] = CustomMemberCounts(customMemberCounts.Text)
            };
            var result = await services.Engine.ControlAsync("build-teaching-groups", payload);
            report.Content = ReportView.Build(result, school: school());
            status(Result(result));
        }
    }

    private static Control RoomsEditor(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var list = new ListBox { MinHeight = 160 };
        var name = Box(); var roomType = Combo(["classroom", "lab", "gym", "multipurpose", "other"]); var usage = Combo(["general", "section_home", "subject_specific", "mixed"]);
        var capacity = Num(0, 999, 0); var lab = new CheckBox { Content = "Εργαστήριο" }; var availability = new CheckBox { Content = "Ενεργή διαθεσιμότητα", IsChecked = true };
        var assigned = new ComboBox { MinWidth = 220 }; var subjects = new ContentControl(); var slots = AvailabilityGrid(school, "blocked");
        JsonObject? selected = null;
        void Refresh()
        {
            list.ItemsSource = ScheduleData.Choices(school(), "rooms");
            subjects.Content = new ChoiceCheckList(ScheduleData.Choices(school(), "subjects"));
            assigned.ItemsSource = ScheduleData.Choices(school(), "sections", true);
            if (list.SelectedIndex < 0 && (list.ItemsSource?.Cast<object>().Any() ?? false)) list.SelectedIndex = 0;
        }
        void LoadRoom(JsonObject room)
        {
            selected = room; name.Text = S(room, "name"); roomType.SelectedItem = S(room, "room_type", "classroom"); usage.SelectedItem = S(room, "usage_mode", "general"); capacity.Value = I(room, "capacity"); lab.IsChecked = B(room, "is_lab"); availability.IsChecked = !room.ContainsKey("availability_enabled") || B(room, "availability_enabled"); Select(assigned, S(room, "assigned_section_id")); subjects.Content = new ChoiceCheckList(ScheduleData.Choices(school(), "subjects"), ArrayValues(room["supported_subject_ids"])); LoadUnavailableSlots(slots, room["unavailable_slots"] as JsonArray);
        }
        list.SelectionChanged += (_, _) => { if (list.SelectedItem is EntityChoice c && Objects(school()["rooms"]).FirstOrDefault(x => S(x, "id") == c.Id) is { } r) LoadRoom(r); };
        Refresh();
        var save = Button("Αποθήκευση αίθουσας", async () =>
        {
            var rooms = CloneArray(school()["rooms"]);
            var id = selected is null ? "ROOM_" + Guid.NewGuid().ToString("N")[..8].ToUpperInvariant() : S(selected, "id");
            var room = new JsonObject
            {
                ["id"] = id,
                ["name"] = name.Text ?? "",
                ["room_type"] = roomType.SelectedItem?.ToString() ?? "classroom",
                ["capacity"] = (int)(capacity.Value ?? 0),
                ["is_lab"] = lab.IsChecked == true,
                ["usage_mode"] = usage.SelectedItem?.ToString() ?? "general",
                ["assigned_section_id"] = assigned.SelectedItem is EntityChoice sec ? sec.Id : "",
                ["supported_subject_ids"] = (subjects.Content as ChoiceCheckList)?.SelectedIds() ?? new JsonArray(),
                ["unavailable_slots"] = SlotArrayFromBlockedGrid(slots),
                ["availability_enabled"] = availability.IsChecked == true
            };
            Upsert(rooms, room);
            status(Result(await services.Engine.ControlAsync("bulk-save-rooms", new JsonObject { ["rooms"] = rooms, ["expected_revision"] = school()["_native_expected_revision"]?.DeepClone() })));
            await reload(); Refresh();
        });
        var add = Button("Νέα αίθουσα", async () => { selected = null; name.Text = ""; roomType.SelectedItem = "classroom"; usage.SelectedItem = "general"; capacity.Value = 0; lab.IsChecked = false; availability.IsChecked = true; Select(assigned, ""); subjects.Content = new ChoiceCheckList(ScheduleData.Choices(school(), "subjects")); ClearAvailabilityGrid(slots); await Task.CompletedTask; });
        var delete = Button("Διαγραφή αίθουσας", async () =>
        {
            if (selected is null || !await services.Dialogs.ConfirmAsync("Διαγραφή αίθουσας", "Να διαγραφεί η επιλεγμένη αίθουσα;")) return;
            var rooms = CloneArray(school()["rooms"]); RemoveById(rooms, S(selected, "id"));
            status(Result(await services.Engine.ControlAsync("bulk-save-rooms", new JsonObject { ["rooms"] = rooms, ["expected_revision"] = school()["_native_expected_revision"]?.DeepClone() })));
            selected = null; await reload(); Refresh();
        });
        return Ui.Card("Αίθουσες", new StackPanel { Spacing = 10, Children = { Ui.Secondary("Διαχείριση αιθουσών με τύπο, χρήση, χωρητικότητα, σταθερό τμήμα, υποστηριζόμενα μαθήματα και μη διαθέσιμες ώρες."), list, Row(add, save, delete), Field("Όνομα", name), Row(Field("Τύπος", roomType), Field("Χρήση", usage), Field("Χωρητικότητα", capacity)), Row(lab, availability), Field("Σταθερό τμήμα", assigned), Field("Υποστηριζόμενα μαθήματα", subjects), slots } });
    }

    private static Control CurriculumTools(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var section = new ComboBox { MinWidth = 240 }; var subject = new ComboBox { MinWidth = 240 }; var teacher = new ComboBox { MinWidth = 240 }; var coTeacher = new ComboBox { MinWidth = 240 }; var room = new ComboBox { MinWidth = 220 };
        var assignmentType = new ComboBox { ItemsSource = new[] { "A", "B", "C", "A/B" }, SelectedItem = "A", Width = 110 };
        var hours = Num(1, 12, 2); var coTeaching = new CheckBox { Content = "Συνδιδασκαλία" };
        var prompt = Box("Κράτα τα δίωρα εργαστήρια συνεχόμενα και τις ξένες γλώσσες παράλληλα", true);
        var report = new ContentControl { Content = Ui.Secondary("Τα αποτελέσματα ύλης, αναθέσεων και σχέσεων θα εμφανιστούν εδώ.") };
        void RefreshChoices()
        {
            section.ItemsSource = ScheduleData.Choices(school(), "sections"); subject.ItemsSource = ScheduleData.Choices(school(), "subjects", true); teacher.ItemsSource = ScheduleData.Choices(school(), "teachers"); coTeacher.ItemsSource = ScheduleData.Choices(school(), "teachers", true); room.ItemsSource = ScheduleData.Choices(school(), "rooms", true);
            section.SelectedIndex = 0; subject.SelectedIndex = 0; teacher.SelectedIndex = 0; coTeacher.SelectedIndex = 0; room.SelectedIndex = 0;
        }
        RefreshChoices();
        return Ui.Card("Έλεγχος ύλης και αναθέσεις", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Ελέγχει κάλυψη ύλης, προσθέτει ανάθεση με πλήρη στοιχεία και δημιουργεί σχέσεις μαθημάτων."),
                CurriculumTeacherSummary.Build(services, school, reload, status),
                Row(Field("Τμήμα", section), Button("Κάλυψη ύλης", async()=> { if(section.SelectedItem is EntityChoice c) { var result = await services.Engine.ControlAsync("curriculum-coverage", new JsonObject { ["section_id"] = c.Id }); report.Content = ReportView.Build(result, school: school()); status(Result(result)); } })),
                Ui.Secondary("Νέα ανάθεση"),
                Row(Field("Εκπαιδευτικός", teacher), Field("Τύπος ανάθεσης", assignmentType), Field("Ώρες", hours), coTeaching),
                Row(Field("Συνδιδάσκων", coTeacher), Field("Αίθουσα", room), Button("Προσθήκη ανάθεσης", async()=>
                {
                    if (teacher.SelectedItem is not EntityChoice t || subject.SelectedItem is not EntityChoice s || section.SelectedItem is not EntityChoice sec || string.IsNullOrWhiteSpace(t.Id) || string.IsNullOrWhiteSpace(s.Id) || string.IsNullOrWhiteSpace(sec.Id)) return;
                    var assignment = new JsonObject { ["teacher_id"] = t.Id, ["subject_id"] = s.Id, ["section_id"] = sec.Id, ["hours_per_week"] = (int)(hours.Value ?? 2), ["assignment_type"] = assignmentType.SelectedItem?.ToString() ?? "A", ["is_co_teaching"] = coTeaching.IsChecked == true };
                    if (coTeaching.IsChecked == true && coTeacher.SelectedItem is EntityChoice ct && !string.IsNullOrWhiteSpace(ct.Id)) assignment["co_teacher_id"] = ct.Id;
                    if (room.SelectedItem is EntityChoice r && !string.IsNullOrWhiteSpace(r.Id)) assignment["room_id"] = r.Id;
                    var result = await services.Engine.ControlAsync("apply-intent", new JsonObject { ["assistant_text"] = "Προσθήκη ανάθεσης από φόρμα", ["needs_clarification"] = false, ["actions"] = new JsonArray { new JsonObject { ["action_type"] = "create_assignment", ["assignment"] = assignment } } });
                    report.Content = ReportView.Build(result, school: school()); status(Result(result)); services.Refresh(); await reload();
                })),
                Field("Οδηγίες για συνδεδεμένους ή συνεχόμενους κανόνες", prompt),
                Button("Εφαρμογή σχέσεων", async()=> { var result = await services.Engine.ControlAsync("parse-constraints-rules", new JsonObject { ["prompt"] = prompt.Text ?? "" }); report.Content = ReportView.Build(result, school: school()); status(Result(result)); await reload(); }), report
            }
        });
    }

    public static Grid AvailabilityGrid(Func<JsonObject> school, string? defaultValue)
    {
        var grid = new Grid { RowDefinitions = new RowDefinitions("Auto"), ColumnDefinitions = new ColumnDefinitions("Auto") };
        var days = ScheduleData.Days(school()); var periods = ScheduleData.Periods(school());
        for (var p = 1; p <= periods; p++) grid.ColumnDefinitions.Add(new ColumnDefinition(GridLength.Auto));
        grid.Children.Add(Cell("Ημέρα", 0, 0));
        for (var p = 1; p <= periods; p++) grid.Children.Add(Cell($"{p}η · {ScheduleData.PeriodTime(p).Start:hh\\:mm}", 0, p));
        for (var d = 0; d < days.Length; d++)
        {
            grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
            grid.Children.Add(Cell(ScheduleData.DayLabel(days[d]), d + 1, 0));
            for (var p = 1; p <= periods; p++)
            {
                var combo = new AvailabilityCell(); combo.SelectedItem = defaultValue ?? "allowed"; combo.Tag = days[d] + ":" + p; combo.Width = 112;
                Grid.SetRow(combo, d + 1); Grid.SetColumn(combo, p); grid.Children.Add(combo);
            }
        }
        return grid;
    }

    public static void LoadAvailabilityGrid(Grid grid, JsonObject school, string scope, string targetId)
    {
        ClearAvailabilityGrid(grid);
        if (scope == "room") LoadUnavailableSlots(grid, Objects(school["rooms"]).FirstOrDefault(r => S(r, "id") == targetId)?["unavailable_slots"] as JsonArray);
        var targetField = scope switch { "subject" => "subject_id", "section" => "section_id", "room" => "room_id", _ => "teacher_id" };
        foreach (var rule in Objects(school["constraints"]))
        {
            if (S(rule, "scope") != scope || S(rule, targetField) != targetId || !IsAvailabilityType(scope, S(rule, "constraint_type"))) continue;
            if (rule.ContainsKey("is_enabled") && !B(rule, "is_enabled")) continue;
            var value = (!rule.ContainsKey("is_hard") || B(rule, "is_hard")) ? "blocked" : "conditional";
            var periods = rule["periods"] is JsonArray array ? array.Select(x => int.TryParse(x?.ToString(), out var n) ? n : 0).Where(n => n > 0).ToArray() : Array.Empty<int>();
            if (I(rule, "period") > 0) periods = periods.Append(I(rule, "period")).Distinct().ToArray();
            var day = S(rule, "day");
            foreach (var combo in grid.Children.OfType<AvailabilityCell>())
            {
                var parts = (combo.Tag?.ToString() ?? "").Split(':');
                if (parts.Length != 2 || !int.TryParse(parts[1], out var period)) continue;
                if (!string.IsNullOrWhiteSpace(day) && parts[0] != day) continue;
                if (periods.Length > 0 && !periods.Contains(period)) continue;
                if (combo.SelectedItem?.ToString() != "blocked") combo.SelectedItem = value;
            }
        }
    }

    public static JsonObject ReadAvailabilityGrid(Grid grid)
    {
        var output = new JsonObject();
        foreach (var combo in grid.Children.OfType<AvailabilityCell>())
        {
            var tag = combo.Tag?.ToString() ?? ":"; var parts = tag.Split(':'); if (parts.Length != 2) continue;
            if (output[parts[0]] is not JsonObject day) { day = new JsonObject(); output[parts[0]] = day; }
            day[parts[1]] = combo.SelectedItem?.ToString() ?? "allowed";
        }
        return output;
    }

    private static void LoadUnavailableSlots(Grid grid, JsonArray? slots)
    {
        ClearAvailabilityGrid(grid);
        foreach (var slot in Objects(slots))
        {
            var tag = S(slot, "day") + ":" + I(slot, "period");
            foreach (var combo in grid.Children.OfType<AvailabilityCell>().Where(c => c.Tag?.ToString() == tag)) combo.SelectedItem = "blocked";
        }
    }

    private static bool IsAvailabilityType(string scope, string type) => scope switch
    {
        "teacher" => type is "unavailable" or "mandatory_off" or "specific_period_off",
        "subject" => type == "subject_unavailable",
        "section" => type == "section_unavailable",
        "room" => type == "room_unavailable",
        _ => false
    };
    private static JsonArray SlotArrayFromBlockedGrid(Grid grid)
    {
        var array = new JsonArray();
        foreach (var combo in grid.Children.OfType<AvailabilityCell>().Where(c => c.SelectedItem?.ToString() == "blocked"))
        {
            var parts = (combo.Tag?.ToString() ?? ":").Split(':'); if (parts.Length == 2 && int.TryParse(parts[1], out var period)) array.Add(new JsonObject { ["day"] = parts[0], ["period"] = period });
        }
        return array;
    }
    public static void ClearAvailabilityGrid(Grid grid) { foreach (var combo in grid.Children.OfType<AvailabilityCell>()) combo.SelectedItem = "allowed"; }

    private static TextBlock Cell(string text, int row, int col) { var c = new TextBlock { Text = text, Margin = new Thickness(4) }; Grid.SetRow(c, row); Grid.SetColumn(c, col); return c; }
    private static TextBox Box(string text = "", bool multi = false) => Ui.Box(text, multi);
    private static NumericUpDown Num(int min, int max, int value) => new() { Minimum = min, Maximum = max, Value = value, Width = 120 };
    private static ComboBox Combo(string[] items) => new() { ItemsSource = items, SelectedItem = items.FirstOrDefault(), MinWidth = 150 };
    private static StackPanel Row(params Control[] controls) { var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 10 }; foreach (var c in controls) { Ui.Detach(c); row.Children.Add(c); } return row; }
    private static StackPanel Field(string label, Control input) { Ui.Detach(input); Avalonia.Automation.AutomationProperties.SetName(input, label); return new() { Spacing = 4, Children = { new TextBlock { Text = label }, input } }; }
    private static Button Button(string label, Func<Task> action) => Ui.Button(label, action);
    private static string SelectedId(ComboBox combo, string fallback) => combo.SelectedItem is EntityChoice choice ? choice.Id : combo.SelectedItem?.ToString() ?? fallback;

    private static JsonObject CountsFromText(string? text)
    {
        var obj = new JsonObject();
        foreach (var token in (text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var parts = token.Split(['=', ':'], 2, StringSplitOptions.TrimEntries);
            if (parts.Length == 2 && int.TryParse(parts[1], out var count)) obj[parts[0]] = count;
        }
        return obj;
    }
    private static JsonArray IntArray(string? text) => new((text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Select(x => int.TryParse(x, out var n) ? JsonValue.Create(n) : null).Where(x => x is not null).ToArray<JsonNode?>());
    private static JsonArray CustomSpecs(string? text)
    {
        var array = new JsonArray();
        foreach (var token in (text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var parts = token.Split(['=', ':'], 2, StringSplitOptions.TrimEntries);
            if (parts.Length > 0 && parts[0].Length > 0) array.Add(new JsonObject { ["subject_id"] = parts[0], ["label"] = parts.Length > 1 ? parts[1] : parts[0] });
        }
        return array;
    }
    private static JsonArray CustomMemberCounts(string? text)
    {
        var array = new JsonArray();
        foreach (var group in (text ?? "").Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var parts = group.Split(':', 2, StringSplitOptions.TrimEntries);
            if (parts.Length == 2) array.Add(CountsFromText(parts[1]));
        }
        return array;
    }
    private static JsonArray ArrayFromCsv(string? text) => new((text ?? "").Split([',', ';', '\n'], StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries).Select(x => JsonValue.Create(x)).ToArray<JsonNode?>());
    private static IEnumerable<string> ArrayValues(JsonNode? node) => node is JsonArray a ? a.Select(x => x?.ToString() ?? "").Where(x => x.Length > 0) : Enumerable.Empty<string>();
    private static IEnumerable<JsonObject> Objects(JsonNode? node) => node is JsonArray a ? a.OfType<JsonObject>() : Enumerable.Empty<JsonObject>();
    private static JsonArray CloneArray(JsonNode? node) => node is JsonArray array ? new JsonArray(array.Select(x => x?.DeepClone()).ToArray()) : new JsonArray();
    private static string S(JsonNode? node, string key, string fallback = "") => node?[key]?.ToString() ?? fallback;
    private static int I(JsonNode? node, string key) => int.TryParse(S(node, key), out var value) ? value : 0;
    private static bool B(JsonNode? node, string key) => bool.TryParse(S(node, key), out var value) && value;
    private static void Upsert(JsonArray array, JsonObject item) { RemoveById(array, S(item, "id")); array.Add(item); }
    private static void RemoveById(JsonArray array, string id) { for (var i = array.Count - 1; i >= 0; i--) if (array[i] is JsonObject o && S(o, "id") == id) array.RemoveAt(i); }
    private static void Select(ComboBox combo, string id) { foreach (var item in combo.ItemsSource?.Cast<object>() ?? []) if (item is EntityChoice c && c.Id == id) { combo.SelectedItem = item; return; } combo.SelectedIndex = 0; }
    private static string Result(JsonObject result) => WorkspacePage.ResultMessage(result).Length > 0 ? WorkspacePage.ResultMessage(result) : "Η ενέργεια ολοκληρώθηκε.";
}
