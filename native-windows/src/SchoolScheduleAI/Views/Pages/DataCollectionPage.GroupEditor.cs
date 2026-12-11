using Avalonia.Controls;
using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private Control GroupEditFields()
    {
        var body = new StackPanel { Spacing = 10, Children = { new TextBlock { Text = "Μέλη ομάδας και κατανομή μαθητών" } } };
        var members = (_inlineOriginal["member_section_ids"] as JsonArray ?? []).Select(m => m?.ToString() ?? "").ToHashSet();
        var counts = _inlineOriginal["member_student_counts"]?.DeepClone() as JsonObject ?? new();
        void SaveMembers()
        {
            _inlineOriginal["member_section_ids"] = new JsonArray(members.Select(m => JsonValue.Create(m)).ToArray<JsonNode?>());
            _inlineOriginal["member_student_counts"] = counts.DeepClone();
            if (_inlineEditors["count"] is NumericUpDown total) total.Value = counts.Sum(c => int.TryParse(c.Value?.ToString(), out var count) ? count : 0);
        }
        foreach (var section in ScheduleData.Objects(_school["sections"]).Where(s => !ScheduleData.B(s, "is_teaching_group")))
        {
            var id = Text(section["id"]); var included = new CheckBox { Content = Text(section["name"]), IsChecked = members.Contains(id) };
            var count = new NumericUpDown { Minimum = 0, Maximum = ScheduleData.I(section, "count", ScheduleData.I(section, "student_count", 25)), Value = ScheduleData.I(counts, id), Width = 110, IsVisible = members.Contains(id) };
            included.IsCheckedChanged += (_, _) => { count.IsVisible = included.IsChecked == true; if (count.IsVisible) { members.Add(id); counts[id] = (int)(count.Value ?? 0); } else { members.Remove(id); counts.Remove(id); } SaveMembers(); };
            count.ValueChanged += (_, _) => { if (members.Contains(id)) { counts[id] = (int)(count.Value ?? 0); SaveMembers(); } };
            body.Children.Add(NativeLayout.Row(included, NativeField("Μαθητές", count)));
        }
        var currentParallel = Text(_inlineOriginal["parallel_group_id"]);
        var parallelChoices = ScheduleData.Objects(_school["sections"])
            .Where(s => !string.IsNullOrWhiteSpace(Text(s["parallel_group_id"])))
            .GroupBy(s => Text(s["parallel_group_id"]))
            .Select(g => new EntityChoice(g.Key, string.Join(" + ", g.Select(s => ScheduleData.Name(_school, "sections", Text(s["id"])))))).ToList();
        if (currentParallel.Length > 0 && parallelChoices.All(c => c.Id != currentParallel))
            parallelChoices.Add(new EntityChoice(currentParallel, "Τρέχουσα παράλληλη ομάδα"));
        parallelChoices.Insert(0, new EntityChoice("", "Χωρίς συγχρονισμό"));
        var newParallel = new EntityChoice("PG_" + Guid.NewGuid().ToString("N")[..10].ToUpperInvariant(), "Νέα παράλληλη ομάδα");
        parallelChoices.Add(newParallel);
        var parallel = new ComboBox { ItemsSource = parallelChoices, SelectedItem = parallelChoices.First(c => c.Id == currentParallel), MinWidth = 260 };
        parallel.SelectionChanged += (_, _) => { if (parallel.SelectedItem is EntityChoice choice) _inlineOriginal["parallel_group_id"] = choice.Id.Length == 0 ? null : JsonValue.Create(choice.Id); };
        body.Children.Add(NativeField("Κοινή ομάδα παράλληλης διδασκαλίας", parallel));
        if (_inlineOriginal["rotation"] is JsonObject rotation)
        {
            body.Children.Add(Ui.Secondary("Εναλλασσόμενη διδασκαλία: " + string.Join(" · ", ( _inlineOriginal["group_subject_ids"] as JsonArray ?? []).Select(id => EntityName("subjects", id?.ToString() ?? "")))));
            var separate = new CheckBox { Content = "Οι ώρες του κύριου μαθήματος να μη γίνονται συνεχόμενα", IsChecked = !rotation.ContainsKey("separate_primary_hours") || ScheduleData.B(rotation, "separate_primary_hours") };
            separate.IsCheckedChanged += (_, _) => rotation["separate_primary_hours"] = separate.IsChecked == true; body.Children.Add(separate); body.Children.Add(Ui.Secondary("Η ρύθμιση συγχρονισμού αποθηκεύεται και στις δύο ομάδες."));
        }
        else
        {
            var subjects = (_inlineOriginal["group_subject_ids"] as JsonArray ?? []).Select(s => s?.ToString() ?? "").ToHashSet();
            var picks = new WrapPanel();
            foreach (var subject in ScheduleData.Choices(_school, "subjects")) { var check = new CheckBox { Content = subject.Name, IsChecked = subjects.Contains(subject.Id) }; check.IsCheckedChanged += (_, _) => { if (check.IsChecked == true) subjects.Add(subject.Id); else subjects.Remove(subject.Id); _inlineOriginal["group_subject_ids"] = new JsonArray(subjects.Select(s => JsonValue.Create(s)).ToArray<JsonNode?>()); }; picks.Children.Add(check); }
            body.Children.Add(NativeField("Μαθήματα ομάδας", picks));
        }
        return body;
    }
}
