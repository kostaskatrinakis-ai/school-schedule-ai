using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public static class ReportView
{
    private static readonly Dictionary<string, string> Labels = new()
    {
        ["errors"] = "Σφάλματα", ["warnings"] = "Παρατηρήσεις", ["message"] = "Αποτέλεσμα", ["status"] = "Κατάσταση",
        ["metrics"] = "Μετρήσεις", ["teachers"] = "Εκπαιδευτικοί", ["sections"] = "Τμήματα", ["issues"] = "Ευρήματα",
        ["summary"] = "Σύνοψη", ["description"] = "Περιγραφή", ["severity"] = "Σοβαρότητα", ["teacher_name"] = "Εκπαιδευτικός",
        ["subject_name"] = "Μάθημα", ["section_name"] = "Τμήμα", ["room_name"] = "Αίθουσα", ["total_hours"] = "Σύνολο ωρών",
        ["target_hours"] = "Ακριβείς διδακτικές ώρες", ["total_gaps"] = "Σύνολο κενών", ["days_present"] = "Ημέρες παρουσίας", ["rows"] = "Αναλυτικά",
        ["violations"] = "Παραβιάσεις", ["assignment_audit"] = "Έλεγχος αναθέσεων", ["comparison"] = "Σύγκριση",
        ["rules"] = "Κανόνες", ["preferences"] = "Προτιμήσεις"
    };
    private static readonly Dictionary<string, string> ReferenceLabels = new()
    {
        ["teacher"] = "Εκπαιδευτικός", ["co_teacher"] = "Συνδιδασκαλία", ["responsible_teacher"] = "Υπεύθυνος εκπαιδευτικός",
        ["subject"] = "Μάθημα", ["section"] = "Τμήμα", ["room"] = "Αίθουσα", ["required_room"] = "Υποχρεωτική αίθουσα",
        ["external_school"] = "Άλλο σχολείο", ["requirement"] = "Ανάθεση", ["assignment"] = "Ανάθεση",
        ["member_section"] = "Τμήματα μέλη", ["group_subject"] = "Μαθήματα ομάδας", ["supported_subject"] = "Υποστηριζόμενα μαθήματα"
    };

    public static Control Build(JsonNode? node, int depth = 0, JsonObject? school = null)
    {
        string Display(string value) => school is null ? value : SchoolDisplayNames.Text(school, value);
        if (node is JsonObject obj)
        {
            var panel = new StackPanel { Spacing = 10 };
            foreach (var pair in obj)
            {
                if (pair.Value is null || pair.Key is "candidate_data" or "base_schedule" or "school_data" or "source_revision" or "id" or "code" or "parallel_group_id") continue;
                var reference = pair.Key.EndsWith("_ids") ? pair.Key[..^4] : pair.Key.EndsWith("_id") ? pair.Key[..^3] : null;
                if (reference is not null)
                {
                    if (school is null || obj.ContainsKey(reference + "_name") || !ReferenceLabels.TryGetValue(reference, out var referenceLabel)) continue;
                    var ids = pair.Value is JsonArray values ? values.Select(x => x?.ToString() ?? "") : new[] { pair.Value.ToString() };
                    var names = string.Join(", ", ids.Where(x => x.Length > 0).Select(id => SchoolDisplayNames.Resolve(school, id)));
                    if (names.Length > 0) panel.Children.Add(new SelectableTextBlock { Text = $"{referenceLabel}: {names}", TextWrapping = TextWrapping.Wrap });
                    continue;
                }
                var label = Labels.GetValueOrDefault(pair.Key, Display(pair.Key).Replace('_', ' '));
                if (pair.Value is JsonObject or JsonArray)
                    panel.Children.Add(new Expander { Header = label, IsExpanded = depth < 2, Content = Build(pair.Value, depth + 1, school), HorizontalAlignment = HorizontalAlignment.Stretch });
                else panel.Children.Add(new SelectableTextBlock { Text = $"{label}: {(pair.Key.EndsWith("_name") ? pair.Value.ToString() : Display(pair.Value.ToString()))}", TextWrapping = TextWrapping.Wrap });
            }
            return panel;
        }
        if (node is JsonArray array)
        {
            var list = new StackPanel { Spacing = 10 };
            foreach (var item in array) list.Children.Add(new Border { Padding = new Thickness(10), BorderBrush = new SolidColorBrush(Color.Parse("#20808080")), BorderThickness = new Thickness(0, 0, 0, 1), Child = Build(item, depth + 1, school) });
            if (array.Count == 0) list.Children.Add(new TextBlock { Text = "Δεν υπάρχουν ευρήματα." });
            return list;
        }
        return new SelectableTextBlock { Text = Display(node?.ToString() ?? "—"), TextWrapping = TextWrapping.Wrap };
    }
}
