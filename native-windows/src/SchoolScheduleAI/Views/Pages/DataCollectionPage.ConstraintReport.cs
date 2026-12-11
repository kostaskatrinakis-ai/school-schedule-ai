using System.Text.Json.Nodes;
using Avalonia.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private readonly ContentControl _constraintReportActions = new();

    private Control BuildConstraintCoverageReport()
    {
        var teacher = new ComboBox { MinWidth = 220 };
        var state = new ComboBox { MinWidth = 220, ItemsSource = new[] {
            new EntityChoice("", "Όλα τα αποτελέσματα"), new EntityChoice("violated", "Δεν καλύφθηκαν"),
            new EntityChoice("satisfied", "Καλύφθηκαν"), new EntityChoice("not_evaluated", "Χρειάζονται έλεγχο"), new EntityChoice("inactive", "Ανενεργοί") }, SelectedIndex = 0 };
        var results = new StackPanel { Spacing = 10 };
        var summary = Ui.Secondary("Πάτησε «Ενημέρωση REPORT» για έλεγχο του αποθηκευμένου προγράμματος με τους τρέχοντες κανόνες.");
        var proof = Ui.Secondary("");
        var selectedSummary = Ui.Secondary("");
        var rows = new List<JsonObject>();
        var generation = 0;
        IEnumerable<JsonObject> VisibleRows() => rows.Where(r =>
            (teacher.SelectedItem is not EntityChoice { Id.Length: > 0 } choice || Text(r["teacher_id"]).Length == 0 || Text(r["teacher_id"]) == choice.Id) &&
            (state.SelectedItem is not EntityChoice { Id.Length: > 0 } status || Text(r["status"]) == status.Id));
        void Render()
        {
            results.Children.Clear();
            var visible = VisibleRows().ToArray();
            selectedSummary.Text = "Τρέχουσα επιλογή (μαζί με κοινούς κανόνες): " + visible.Length + " εγγραφές · Καλύφθηκαν: " + visible.Count(r => Text(r["status"]) == "satisfied") + " · Δεν καλύφθηκαν: " + visible.Count(r => Text(r["status"]) == "violated") + " · Χωρίς αξιολόγηση: " + visible.Count(r => Text(r["status"]) == "not_evaluated") + " · Ανενεργοί: " + visible.Count(r => Text(r["status"]) == "inactive");
            foreach (var row in visible)
            {
                var status = CoverageStatus(Text(row["status"]));
                var owner = Text(row["teacher_name"]); if (owner.Length == 0) owner = "Κοινός κανόνας";
                results.Children.Add(new Expander { IsExpanded = Text(row["status"]) is "violated" or "not_evaluated", Header = new TextBlock { Text = status + " · " + owner + " · " + Text(row["title"]), TextWrapping = Avalonia.Media.TextWrapping.Wrap }, Content = new StackPanel { Spacing = 7, Children = {
                    Ui.Secondary("Ζητήθηκε: " + Text(row["requested"])),
                    Ui.Secondary("Στο πρόγραμμα: " + Text(row["actual"])),
                    new TextBlock { Text = Text(row["explanation"]), TextWrapping = Avalonia.Media.TextWrapping.Wrap },
                    Ui.Secondary((Bool(row["is_hard"]) ? "Υποχρεωτικός" : "Προτίμηση · βάρος " + Text(row["weight"])) + " · Πηγή: " + Text(row["source"]))
                } } });
            }
            if (results.Children.Count == 0) results.Children.Add(Ui.Secondary("Δεν υπάρχουν εγγραφές για τα επιλεγμένα φίλτρα."));
        }
        _selectReportTeacher = id => { teacher.SelectedItem = teacher.Items.OfType<EntityChoice>().FirstOrDefault(c => c.Id == id) ?? teacher.Items.OfType<EntityChoice>().FirstOrDefault(); };
        teacher.SelectionChanged += (_, _) => Render(); state.SelectionChanged += (_, _) => Render();
        var refresh = Ui.Button("Ενημέρωση REPORT", async () =>
        {
            var requestGeneration = ++generation;
            rows.Clear(); results.Children.Clear(); proof.Text = "";
            summary.Text = "Έλεγχος αποθηκευμένου προγράμματος…";
            try
            {
                var response = await _services.Engine.ControlAsync("constraints-coverage-report", new JsonObject());
                if (requestGeneration != generation) return;
                if (Text(response["status"]) == "error") throw new InvalidOperationException(response["errors"]?.ToJsonString() ?? "Το REPORT δεν είναι διαθέσιμο.");
                var report = response["report"] as JsonObject ?? response["extra"]?["report"] as JsonObject ?? throw new InvalidOperationException("Το REPORT δεν επέστρεψε αποτελέσματα.");
                rows = ScheduleData.Objects(report["rows"]).ToList();
                var chosen = _focusedConstraintTeacher.Length > 0 ? _focusedConstraintTeacher : (teacher.SelectedItem as EntityChoice)?.Id ?? "";
                teacher.ItemsSource = new[] { new EntityChoice("", "Όλοι οι εκπαιδευτικοί / κανόνες") }.Concat(ScheduleData.Choices(_school, "teachers")).ToArray();
                teacher.SelectedItem = teacher.Items.Cast<EntityChoice>().FirstOrDefault(c => c.Id == chosen) ?? teacher.Items[0];
                var totals = report["summary"];
                summary.Text = (Bool(report["has_schedule"]) ? "Έλεγχος τρέχοντος αποθηκευμένου προγράμματος" : "Δεν υπάρχει αποθηκευμένο πρόγραμμα — οι κανόνες δεν έχουν αξιολογηθεί") +
                    $" · Σύνολο εγγραφών REPORT για όλη την εφαρμογή — Καλύφθηκαν: {totals?["satisfied"]} · Δεν καλύφθηκαν: {totals?["violated"]} · Χωρίς αξιολόγηση: {totals?["not_evaluated"]} · Ανενεργοί: {totals?["inactive"]}";
                proof.Text = Text(report["proof_limit"]); Render();
            }
            catch { if (requestGeneration != generation) return; summary.Text = "Δεν ολοκληρώθηκε ο έλεγχος. Πάτησε ξανά «Ενημέρωση REPORT»."; rows.Clear(); Render(); throw; }
        });
        var export = Ui.Button("Εξαγωγή REPORT", async () =>
        {
            if (rows.Count == 0) throw new InvalidOperationException("Ενημέρωσε πρώτα το REPORT.");
            var path = await _services.Dialogs.SaveFileAsync("REPORT περιορισμών", "constraints-coverage-report.xlsx", ["*.xlsx"]); if (path is null) return;
            var exportRows = new JsonArray(VisibleRows().Select(r => (JsonNode)new JsonObject {
                ["title"] = Text(r["title"]), ["target"] = Text(r["teacher_name"]), ["status"] = CoverageStatus(Text(r["status"])), ["source"] = Text(r["source"]),
                ["description"] = "Ζητήθηκε: " + Text(r["requested"]) + "\nΣτο πρόγραμμα: " + Text(r["actual"]) + "\n" + Text(r["explanation"]) + "\n" + proof.Text,
                ["strictness"] = Bool(r["is_hard"]) ? "Υποχρεωτικός" : "Προτίμηση", ["weight"] = Text(r["weight"])
            }).ToArray());
            EnsureNativeSaved(await _services.Engine.ControlAsync("export-constraints-report", new() { ["school_name"] = Text(_school["school_name"]), ["scope"] = "REPORT · " + summary.Text, ["rows"] = exportRows, ["output_path"] = path }));
        });
        _constraintReportActions.Content = NativeLayout.Row(refresh, export);
        var panel = new StackPanel { Spacing = 12, Children = { summary, Ui.Secondary("Εκπαιδευτικός και κοινοί κανόνες"), NativeLayout.Row(teacher, state), selectedSummary, proof, results } };
        void Invalidate(object? sender, EventArgs args)
        {
            generation++; rows.Clear(); results.Children.Clear(); proof.Text = ""; selectedSummary.Text = "";
            summary.Text = "Τα δεδομένα άλλαξαν. Πάτησε «Ενημέρωση REPORT» για νέο έλεγχο πριν χρησιμοποιήσεις ή εξαγάγεις τα αποτελέσματα.";
        }
        panel.AttachedToVisualTree += (_, _) => _services.RefreshRequested += Invalidate;
        panel.DetachedFromVisualTree += (_, _) => { generation++; _services.RefreshRequested -= Invalidate; };
        return panel;
    }
    private static string CoverageStatus(string status) => status switch { "satisfied" => "✓ Καλύφθηκε", "violated" => "! Δεν καλύφθηκε", "inactive" => "Ανενεργός", _ => "Δεν αξιολογήθηκε" };
}
