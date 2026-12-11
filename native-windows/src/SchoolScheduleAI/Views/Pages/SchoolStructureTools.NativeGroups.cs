using Avalonia.Controls;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public static partial class SchoolStructureTools
{
    public static Control NativeGroups(AppServices services, Func<JsonObject> school, Func<Task> reload, bool split)
    {
        var first = new ComboBox { ItemsSource = ScheduleData.Choices(school(), "subjects"), MinWidth = 220 };
        var second = new ComboBox { ItemsSource = ScheduleData.Choices(school(), "subjects"), MinWidth = 220 };
        var third = new ComboBox { ItemsSource = ScheduleData.Choices(school(), "subjects"), MinWidth = 220 };
        Select(first, split ? "TECH_GYM" : "FR_GYM"); Select(second, split ? "IT_GYM" : "DE_GYM"); Select(third, "HOME_ECON_GYM");
        var rotation = new CheckBox { Content = "Εναλλαγή μαθημάτων ανά ομάδα", IsChecked = split, IsVisible = split };
        var separate = new CheckBox { Content = "Οι ώρες Πληροφορικής κάθε ομάδας να μη γίνονται συνεχόμενα", IsChecked = true, IsVisible = split };
        var members = new StackPanel { Spacing = 8 };
        var countRows = new StackPanel { Spacing = 8 };
        var selections = new Dictionary<string, (JsonObject Record, CheckBox Check, NumericUpDown First, NumericUpDown Second)>();
        var note = Ui.Secondary("");
        var add = Ui.Button("Προσθήκη ομάδων", Save); add.Classes.Add("primary");
        foreach (var item in Objects(school()["sections"]).Where(s => !B(s, "is_teaching_group")))
        {
            var id = S(item, "id"); var total = ScheduleData.I(item, "count", I(item, "student_count"));
            var check = new CheckBox { Content = S(item, "name") + " · " + total };
            var a = Num(0, total, total / 2); var b = Num(0, total, total - total / 2);
            var row = NativeLayout.Row(new TextBlock { Text = S(item, "name"), Width = 90 }, Field("Ομάδα Α", a), Field("Ομάδα Β", b), Ui.Secondary("/ " + total)); row.IsVisible = false;
            selections[id] = (item, check, a, b); members.Children.Add(check); countRows.Children.Add(row);
            var syncing = false;
            a.ValueChanged += (_, _) => { if (!syncing) { syncing = true; b.Value = total - (a.Value ?? 0); syncing = false; } Validate(); };
            b.ValueChanged += (_, _) => { if (!syncing) { syncing = true; a.Value = total - (b.Value ?? 0); syncing = false; } Validate(); };
            check.IsCheckedChanged += (_, _) => { if (split && check.IsChecked == true) foreach (var other in selections.Values.Where(v => v.Check != check)) other.Check.IsChecked = false; row.IsVisible = check.IsChecked == true; Validate(); };
        }
        void Validate()
        {
            var selected = selections.Values.Where(v => v.Check.IsChecked == true).ToArray();
            var grade = selected.FirstOrDefault().Record?["grade"]?.ToString() ?? "1";
            var isFirstGrade = grade is "1" or "A" or "Α";
            third.IsVisible = split && rotation.IsChecked == true && isFirstGrade;
            separate.IsVisible = split && rotation.IsChecked == true;
            var subjectIds = new[] { SelectedId(first, ""), SelectedId(second, "") }.Concat(third.IsVisible ? [SelectedId(third, "")] : []).ToArray();
            var sameGrade = selected.Select(v => S(v.Record, "grade")).Distinct().Count() <= 1;
            var totalA = selected.Sum(v => (int)(v.First.Value ?? 0)); var totalB = selected.Sum(v => (int)(v.Second.Value ?? 0));
            add.IsEnabled = selected.Length > 0 && sameGrade && totalA > 0 && totalB > 0 && subjectIds.All(s => s.Length > 0) && subjectIds.Distinct().Count() == subjectIds.Length;
            note.Text = !sameGrade ? "Τα επιλεγμένα τμήματα πρέπει να ανήκουν στην ίδια τάξη." : $"Σύνολο: Ομάδα Α {totalA} · Ομάδα Β {totalB}";
        }
        first.SelectionChanged += (_, _) => Validate(); second.SelectionChanged += (_, _) => Validate(); third.SelectionChanged += (_, _) => Validate(); rotation.IsCheckedChanged += (_, _) => Validate(); Validate();
        async Task Save()
        {
            var selected = selections.Where(v => v.Value.Check.IsChecked == true).ToArray();
            var firstCounts = new JsonObject(); var secondCounts = new JsonObject();
            foreach (var pair in selected) { firstCounts[pair.Key] = (int)(pair.Value.First.Value ?? 0); secondCounts[pair.Key] = (int)(pair.Value.Second.Value ?? 0); }
            var groupId = (split ? "SPLIT_" : "LANG_") + string.Join('_', selected.Select(v => v.Key).Order());
            var result = await services.Engine.ControlAsync("build-teaching-groups", new() { ["preset"] = "custom", ["preview_only"] = true,
                ["member_section_ids"] = new JsonArray(selected.Select(v => JsonValue.Create(v.Key)).ToArray<JsonNode?>()), ["parallel_group_id"] = groupId,
                ["custom_group_specs"] = new JsonArray(new JsonObject { ["subject_id"] = SelectedId(first, ""), ["label"] = first.SelectedItem!.ToString() }, new JsonObject { ["subject_id"] = SelectedId(second, ""), ["label"] = second.SelectedItem!.ToString() }),
                ["custom_counts"] = new JsonArray(selected.Sum(v => (int)(v.Value.First.Value ?? 0)), selected.Sum(v => (int)(v.Value.Second.Value ?? 0))), ["custom_member_counts"] = new JsonArray(firstCounts, secondCounts) });
            if (result["status"]?.ToString() == "error") throw new InvalidOperationException(Result(result));
            var groups = (result["sections"] as JsonArray ?? throw new InvalidOperationException("Δεν δημιουργήθηκαν ομάδες.")).OfType<JsonObject>().Select(v => v.DeepClone().AsObject()).ToArray();
            if (split && rotation.IsChecked == true)
            {
                var firstGrade = S(selected[0].Value.Record, "grade") is "1" or "A" or "Α";
                var hours = new JsonObject { [SelectedId(second, "")] = firstGrade ? 2 : 1, [SelectedId(first, "")] = 1 }; if (firstGrade) hours[SelectedId(third, "")] = 1;
                foreach (var group in groups)
                {
                    group["rotation"] = new JsonObject { ["primary_subject_id"] = SelectedId(second, ""), ["subject_hours"] = hours.DeepClone(), ["separate_primary_hours"] = separate.IsChecked == true };
                    group["group_subject_ids"] = new JsonArray(hours.Select(v => JsonValue.Create(v.Key)).ToArray<JsonNode?>());
                }
            }
            var general = new JsonArray(); var teaching = new JsonArray();
            foreach (var record in Objects(school()["sections"]))
            {
                if (B(record, "is_teaching_group"))
                {
                    var memberIds = (record["member_section_ids"] as JsonArray ?? []).Select(n => n?.ToString() ?? "").Order().ToArray();
                    var selectedIds = selected.Select(v => v.Key).Order().ToArray();
                    var subjects = groups.SelectMany(g => g["group_subject_ids"] as JsonArray ?? []).Select(n => n?.ToString() ?? "").ToHashSet();
                    var overlaps = memberIds.SequenceEqual(selectedIds) && (record["group_subject_ids"] as JsonArray ?? []).Any(n => subjects.Contains(n?.ToString() ?? ""));
                    if (S(record, "parallel_group_id") != groupId && !overlaps) teaching.Add(record.DeepClone());
                }
                else general.Add(record.DeepClone());
            }
            foreach (var group in groups) teaching.Add(group);
            result = await services.Engine.ControlAsync("bulk-save-sections", new() { ["sections"] = general, ["teaching_groups"] = teaching, ["expected_revision"] = school()["_native_expected_revision"]?.DeepClone() });
            if (result["status"]?.ToString() == "error") throw new InvalidOperationException(Result(result));
            services.Refresh(); await reload();
        }
        return new StackPanel { Spacing = 10, Children = { new Expander { Header = "Επιλογή τμημάτων", IsExpanded = true, Content = members },
            NativeLayout.Row(Field(split ? "Τεχνολογία" : "1ο μάθημα", first), Field(split ? "Πληροφορική" : "2ο μάθημα", second), third), rotation, separate,
            Ui.Secondary("Σταθερές ομάδες μαθητών από τα επιλεγμένα τμήματα. Τα δύο μαθήματα γίνονται υποχρεωτικά την ίδια ώρα."), countRows, note, add } };
    }
}
