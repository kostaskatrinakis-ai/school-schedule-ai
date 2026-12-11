using Avalonia;
using Avalonia.Controls;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Views.Controls;
using static SchoolScheduleAI.ViewModels.Pages.ScheduleData;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class SchedulePage
{
    private async Task ShowGenerationSummary()
    {
        var response = await Services.Engine.ControlAsync("schedule-report");
        var report = response["report"] as JsonObject ?? response;
        var window = new Window { Title = "Το πρόγραμμα δημιουργήθηκε", Width = 660, Height = 680 };
        var body = new StackPanel { Spacing = 18 };
        body.Children.Add(Ui.Secondary($"Τοποθετήσεις: {S(report["general"], "schedule_entry_count")} · Καθηγητές: {S(report["general"], "teacher_count")} · Τμήματα: {S(report["general"], "section_count")}"));
        if (report["constraint_analysis"] is JsonObject analysis)
        {
            var summary = analysis["summary"];
            var total = I(summary, "total_constraints", I(summary, "constraint_count"));
            var satisfied = I(summary, "satisfied_count", Math.Max(0, total - I(summary, "constraint_violation_count")));
            var percent = total == 0 ? 100 : (int)Math.Round(100.0 * satisfied / total);
            body.Children.Add(Card("Κάλυψη περιορισμών", new StackPanel { Spacing = 10, Children = {
                new TextBlock { Text = $"{percent}% · {satisfied} από {total} περιορισμοί καλύφθηκαν 100%", FontSize = 18, TextWrapping = Avalonia.Media.TextWrapping.Wrap },
                new ProgressBar { Minimum = 0, Maximum = 100, Value = percent, Height = 8 },
                Ui.Secondary($"Δεν ελέγχθηκαν: {I(summary, "unevaluated_count")}. Δεν θεωρούνται ικανοποιημένοι.") } }));
            body.Children.Add(ConstraintAnalysisCard(analysis));
            var rows = new StackPanel { Spacing = 8 };
            foreach (var rule in Objects(analysis["satisfied"])) rows.Children.Add(Ui.Secondary(S(rule, "label") + " · " + S(rule, "target")));
            if (rows.Children.Count > 0) body.Children.Add(new Expander { Header = "Καλύφθηκαν 100%", Content = rows });
        }
        else body.Children.Add(Ui.Secondary("Το πρόγραμμα δημιουργήθηκε. Δεν υπάρχουν περιορισμοί προς ανάλυση."));
        var full = false;
        var actions = NativeLayout.Row(Ui.Button("Πλήρης αναφορά", () => { full = true; window.Close(); return Task.CompletedTask; }), Ui.Button("Εντάξει", () => { window.Close(); return Task.CompletedTask; }));
        var layout = new Grid { Margin = new Thickness(24), RowDefinitions = new RowDefinitions("Auto,*,Auto"), RowSpacing = 14 };
        layout.Children.Add(new TextBlock { Text = "Το πρόγραμμα δημιουργήθηκε", Classes = { "heading" } });
        var scroll = new ScrollViewer { Content = body }; Grid.SetRow(scroll, 1); layout.Children.Add(scroll); Grid.SetRow(actions, 2); layout.Children.Add(actions); window.Content = layout;
        await window.ShowFittedDialogAsync(Services.Dialogs.Owner!);
        if (full) await Report();
    }
}
