using Avalonia.Controls;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public static partial class SchoolStructureTools
{
    private static Control SubjectCurriculumTools(AppServices services, Func<JsonObject> school, Action<string> status)
    {
        var grade = "A";
        var statistics = new ContentControl();
        var table = new ContentControl();
        var revision = 0;
        async Task Load()
        {
            var current = ++revision;
            try
            {
                var result = await services.Engine.ControlAsync("subject-curriculum", new JsonObject { ["grade"] = grade });
                if (current != revision) return;
                statistics.Content = NativeLayout.Stats(("Σύνολο Ωρών/εβδομάδα", result["total_hours"]?.ToString() ?? "0"), ("2η Ξένη Γλώσσα", result["second_language_hours"]?.ToString() ?? "0"), ("Τάξη", grade == "A" ? "Α' Τάξη" : grade == "B" ? "Β' Τάξη" : "Γ' Τάξη"));
                var rows = (result["rows"] as JsonArray ?? []).OfType<JsonObject>().Concat((result["second_language_rows"] as JsonArray ?? []).OfType<JsonObject>()).ToArray();
                table.Content = rows.Length == 0 ? NativeLayout.Empty("Δεν φορτώθηκε πρόγραμμα για αυτή την τάξη", "Πάτησε «Φόρτωση Ωρών» για να δεις τα μαθήματα της τάξης.", "schedule") : NativeLayout.Table(rows,
                    ("Μάθημα", 3, item => NativeLayout.Cell(S(item, "subject_name"))),
                    ("Ώρες/εβδομάδα", 1, item => NativeLayout.Cell(S(item, "hours"))),
                    ("Στο app", 1, item => { var saved = B(item, "is_saved"); var cell = NativeLayout.Cell(saved ? "Ναι" : "Όχι"); cell.Foreground = saved ? Brushes.SeaGreen : Brushes.DarkOrange; return cell; }));
            }
            catch (Exception ex) { status(ex.Message); }
        }
        var segments = NativeLayout.Segments([("A", "Α' Τάξη"), ("B", "Β' Τάξη"), ("C", "Γ' Τάξη")], grade, async value => { grade = value; await Load(); });
        var card = Ui.Card("Πρόγραμμα Σπουδών ανά Τάξη", new StackPanel { Spacing = 14, Children = {
            NativeLayout.Row(segments, Ui.Button("Φόρτωση Ωρών", Load)), statistics,
            Ui.Secondary("Αυτό είναι το επίσημο πρόγραμμα της τάξης. «Στο app: Ναι» = το μάθημα υπάρχει ήδη στη λίστα σου πιο κάτω και θα μπει στο πρόγραμμα. «Όχι» = προβλέπεται αλλά λείπει από τη λίστα σου — πρόσθεσέ το για να προγραμματιστεί."), table } }, collapsible: true);
        card.AttachedToVisualTree += async (_, _) => await Load();
        return card;
    }
}
