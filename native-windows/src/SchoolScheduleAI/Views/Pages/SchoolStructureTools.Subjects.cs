using Avalonia.Controls;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public static partial class SchoolStructureTools
{
    private static Control SubjectCurriculumTools(AppServices services, Func<JsonObject> school, Action<string> status)
    {
        var grade = "A";
        var gel = ScheduleData.IsGel(school());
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
                if (gel)
                {
                    table.Content = GelCurriculum(result);
                    return;
                }
                var rows = (result["rows"] as JsonArray ?? []).OfType<JsonObject>().Concat((result["second_language_rows"] as JsonArray ?? []).OfType<JsonObject>()).ToArray();
                table.Content = rows.Length == 0 ? NativeLayout.Empty("Δεν φορτώθηκε πρόγραμμα για αυτή την τάξη", "Πάτησε «Φόρτωση Ωρών» για να δεις τα μαθήματα της τάξης.", "schedule") : NativeLayout.Table(rows,
                    ("Μάθημα", 3, item => NativeLayout.Cell(S(item, "subject_name"))),
                    ("Ώρες/εβδομάδα", 1, item => NativeLayout.Cell(S(item, "hours"))),
                    ("Στο app", 1, item => { var saved = B(item, "is_saved"); var cell = NativeLayout.Cell(saved ? "Ναι" : "Όχι"); cell.Foreground = saved ? Brushes.SeaGreen : Brushes.DarkOrange; return cell; }));
            }
            catch (Exception ex) { status(ex.Message); }
        }
        var segments = NativeLayout.Segments([("A", "Α' Τάξη"), ("B", "Β' Τάξη"), ("C", "Γ' Τάξη")], grade, async value => { grade = value; await Load(); });
        var content = new StackPanel { Spacing = 14, Children = {
            NativeLayout.Row(segments, Ui.Button("Φόρτωση Ωρών", Load)), statistics,
            Ui.Secondary(gel
                ? "Το σύνολο αφορά κάθε μαθητή. Οι εναλλακτικές επιλογές και οι παράλληλες ομάδες μετρούν μία φορά."
                : "Αυτό είναι το επίσημο πρόγραμμα της τάξης. «Στο app: Ναι» = το μάθημα υπάρχει ήδη στη λίστα σου πιο κάτω και θα μπει στο πρόγραμμα. «Όχι» = προβλέπεται αλλά λείπει από τη λίστα σου — πρόσθεσέ το για να προγραμματιστεί."), table } };
        if (gel) content.Children.Add(Ui.Button("Τμήματα και ομάδες ΓΕΛ", () => services.RequestNavigationAsync("sections")));
        var card = Ui.Card("Πρόγραμμα Σπουδών ανά Τάξη", content, collapsible: true);
        card.AttachedToVisualTree += async (_, _) => await Load();
        return card;
    }

    internal static Control GelCurriculum(JsonObject result)
    {
        var rows = ScheduleData.Objects(result["rows"]).ToArray();
        if (rows.Length == 0) return NativeLayout.Empty("Δεν φορτώθηκαν οι ώρες ΓΕΛ", WorkspacePage.ResultMessage(result));
        var subjects = ScheduleData.Objects(result["gel_subject_rows"]).ToArray();
        var generalChoice = rows.Any(r => S(r, "subject_id") == "CHOICE_GEL");
        var panel = new StackPanel { Spacing = 10 };
        panel.Children.Add(NativeLayout.Table(rows,
            ("Μάθημα", 3, row => NativeLayout.Cell(S(row, "subject_id") switch
            {
                "REL_GEL" => "Θρησκευτικά ή Ηθική",
                "2LANG_GEL" => "Γαλλικά ή Γερμανικά",
                "CHOICE_GEL" => "Μαθηματικά ή Ιστορία γενικής παιδείας",
                _ => S(row, "subject_name")
            })),
            ("Ώρες/εβδομάδα", 1, row => NativeLayout.Cell(S(row, "hours"))),
            ("Ανάθεση", 2, row => NativeLayout.Cell(S(row, "subject_id") switch
            {
                "OP_GEL" or "CHOICE_GEL" => "Ανά ομάδα",
                "REL_GEL" or "2LANG_GEL" => "Επιλογή ή ομάδες",
                _ => "Ανά τμήμα"
            }))));
        foreach (var track in ScheduleData.Objects(result["gel_tracks"]))
        {
            var lessons = ScheduleData.Objects(track["rows"]).Select(r => $"{S(r, "subject_name")} · {S(r, "hours")}ω");
            var extra = generalChoice
                ? "\nΓενική παιδεία · " + (S(track, "track") == "humanities" ? "Μαθηματικά" : "Ιστορία") + " 2ω"
                : "";
            panel.Children.Add(new TextBlock { Text = S(track, "name"), FontWeight = FontWeight.SemiBold });
            panel.Children.Add(Ui.Secondary(string.Join("   /   ", lessons) + extra));
        }
        var missing = subjects.Where(s => !B(s, "is_saved")).Select(s => S(s, "subject_name")).ToArray();
        if (missing.Length > 0)
            panel.Children.Add(Ui.Secondary("Απουσιάζουν από τη λίστα μαθημάτων " + string.Join(", ", missing) +
                ". Επίλεξε «Φόρτωση μαθημάτων και ωρών» στα Τμήματα και Δομή."));
        return panel;
    }
}
