using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using System.Text.Json.Nodes;
using static SchoolScheduleAI.ViewModels.Pages.ScheduleData;

namespace SchoolScheduleAI.Views.Controls;

public static class EmergencySupervisionCard
{
    public static Control Build(IEnumerable<JsonObject> gaps)
    {
        var body = new StackPanel { Spacing = 12 };
        body.Children.Add(new TextBlock { Text = "⚠  Μαθητές χωρίς μάθημα", FontSize = 18,
            FontWeight = FontWeight.Bold, TextWrapping = TextWrapping.Wrap });
        body.Children.Add(new TextBlock { Text = "Χρειάζεται προγραμματισμός επίβλεψης ή αποχώρησης.", TextWrapping = TextWrapping.Wrap });
        foreach (var gap in gaps)
        {
            var group = S(gap, "group_name"); var section = S(gap, "section_name");
            var name = group.Length == 0 ? section : section.Length > 0 && !group.StartsWith(section, StringComparison.Ordinal) ? section + " · " + group : group;
            if (name.Length == 0) name = "Μαθητές χωρίς μάθημα";
            var heading = NativeLayout.Row(new TextBlock { Text = name, FontSize = 17, FontWeight = FontWeight.Bold,
                TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center });
            if (gap["period"] is not null)
                heading.Children.Add(new Border { Background = new SolidColorBrush(Color.Parse("#33E59B26")),
                    CornerRadius = new CornerRadius(14), Padding = new Thickness(10, 4), Margin = new Thickness(0, 0, 10, 8),
                    Child = new TextBlock { Text = $"{I(gap, "period")}η ώρα · ΧΩΡΙΣ ΜΑΘΗΜΑ", FontWeight = FontWeight.Bold } });
            if (gap["student_count"] is not null)
                heading.Children.Add(new TextBlock { Text = (gap["student_count_is_upper_bound"]?.GetValue<bool>() == true ? "έως " : "") + $"{I(gap, "student_count")} μαθητές", Margin = new Thickness(0, 4, 0, 8) });
            var guidance = S(gap, "kind") switch {
                "early_finish" => "Νωρίτερη λήξη · Προγραμμάτισε αποχώρηση ή επίβλεψη.",
                "gap_before_lesson" => "Κενό πριν από επόμενο μάθημα · Χρειάζεται επίβλεψη.",
                _ => S(gap, "message")
            };
            if (gap["conservative"]?.GetValue<bool>() == true) guidance = S(gap, "message");
            body.Children.Add(new Border { BorderBrush = new SolidColorBrush(Color.Parse("#80E59B26")),
                BorderThickness = new Thickness(3, 0, 0, 0), Padding = new Thickness(10, 2),
                Child = new StackPanel { Children = { heading, Ui.Secondary(guidance) } } });
        }
        body.Children.Add(Ui.Secondary("Αφορά τη συγκεκριμένη πρόταση. Σε άλλη λύση μπορεί να διαφέρουν οι ομάδες και οι ώρες."));
        var card = new Border { Background = new SolidColorBrush(Color.Parse("#14E59B26")),
            BorderBrush = new SolidColorBrush(Color.Parse("#A6E59B26")), BorderThickness = new Thickness(1.5),
            CornerRadius = new CornerRadius(12), Padding = new Thickness(14), Child = body };
        AutomationProperties.SetAutomationId(card, "emergency-supervision-alert");
        return card;
    }
}
