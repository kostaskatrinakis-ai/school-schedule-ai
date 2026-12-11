using Avalonia.Controls;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Views.Controls;
using static SchoolScheduleAI.ViewModels.Pages.ScheduleData;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class SchedulePage
{
    private Control BuildNativeReport(JsonObject report)
    {
        var body = new StackPanel { Spacing = 18 };
        var entities = new StackPanel { Spacing = 10 };
        foreach (var entity in Objects(report["difficulties"]?["entities"]))
        {
            var rules = new StackPanel { Spacing = 8, Children = { Ui.Secondary(S(entity, "note")) } };
            foreach (var rule in Objects(entity["rules"]))
            {
                var state = S(rule, "status") switch { "violated" => "Απόκλιση", "satisfied" => "Τηρήθηκε", _ => "Δεν αξιολογήθηκε" };
                rules.Children.Add(Ui.Card(S(rule, "label") + " · " + S(rule, "target"), new StackPanel { Spacing = 4, Children = {
                    Ui.Secondary($"{(B(rule, "is_hard") ? "Αυστηρός" : "Προτίμηση με βάρος " + S(rule, "weight"))} · {state}"), Ui.Secondary(S(rule, "detail")), Ui.Secondary(S(rule, "message")),
                    Ui.Secondary("Ημέρες: " + string.Join(", ", (rule["days"] as JsonArray ?? []).Select(d => DayLabel(d?.ToString() ?? "")))) } }));
            }
            entities.Children.Add(new Expander { Header = $"{S(entity, "entity_name")} · {(S(entity, "entity_kind") == "teacher" ? "Εκπαιδευτικός" : "Τμήμα")} · ελλείψεις {S(entity["metrics"], "missing_hours", "0")} ώρες", Content = rules, HorizontalContentAlignment = Avalonia.Layout.HorizontalAlignment.Stretch });
        }
        if (entities.Children.Count > 0) body.Children.Add(Card("Δυσκολίες ανά καθηγητή και τμήμα", entities));
        body.Children.Add(Card("Προτεινόμενα βάρη περιορισμών", new StackPanel { Spacing = 10, Children = { Ui.Secondary("Έλεγξε τις αποκλίσεις και τις προτάσεις πριν αλλάξεις τη βαρύτητα ή την αυστηρότητα των κανόνων."), Action("Προτεινόμενα βάρη", Weights) } }));
        body.Children.Add(Card("Αναλυτική αναφορά εκπαιδευτικού", TeacherEvidenceDialog.BuildPanel(Services, School, (_teacher.SelectedItem as ViewModels.Pages.EntityChoice)?.Id ?? "", report)));
        var general = report["general"];
        body.Children.Add(Card("Γενικά", Ui.Secondary($"Τοποθετήσεις: {S(general, "schedule_entry_count")} · Καθηγητές: {S(general, "teacher_count")} · Τμήματα: {S(general, "section_count")} · Αναθέσεις: {S(general, "requirement_count")}")));
        if (report["assignment_audit"] is JsonObject audit)
        {
            var summary = audit["summary"];
            var panel = new StackPanel { Spacing = 8, Children = { NativeLayout.Stats(("Υπερβάσεις καθηγητών", S(summary, "teacher_overload_count")), ("Καθηγητές με υπόλοιπο", S(summary, "teacher_underload_count")), ("Ελλείψεις τμημάτων", S(summary, "section_under_target_count")), ("Υπερβάσεις τμημάτων", (I(summary, "section_over_capacity_count") + I(summary, "section_over_target_count")).ToString())) } };
            foreach (var issue in Objects(audit["issues"])) panel.Children.Add(Ui.Secondary("• " + S(issue, "message")));
            body.Children.Add(Card("Προέλεγχος αναθέσεων", panel));
        }
        var gaps = report["gaps"];
        var gapRows = new WrapPanel();
        foreach (var row in Objects(gaps?["per_teacher"])) gapRows.Children.Add(NativeLayout.Cell(S(row, "teacher_name") + " · " + S(row, "total_gaps") + " κενά"));
        body.Children.Add(Card("Κενά ανά καθηγητή", new StackPanel { Spacing = 10, Children = { Ui.Secondary($"Μέσος όρος: {S(gaps, "average_per_teacher")} κενά/καθηγητή · Σύνολο: {S(gaps, "total")} · Μέγιστο: {S(gaps, "max")}"), gapRows } }));
        var fairness = new StackPanel { Spacing = 8 };
        foreach (var row in Objects(report["fairness"]?["above_average"])) fairness.Children.Add(Ui.Secondary(S(row, "teacher_name") + " — " + S(row, "total_gaps") + " κενά\n" + string.Join("\n", (row["reasons"] as JsonArray ?? []).Select(r => "• " + r))));
        if (fairness.Children.Count > 0) body.Children.Add(Card("Παρατηρήσεις για τα κενά πάνω από τον μέσο όρο", fairness));
        var difficulties = new StackPanel { Spacing = 8 };
        foreach (var row in Objects(report["difficulties"]?["unscheduled"])) difficulties.Children.Add(Ui.Secondary($"• {S(row, "subject")} — {S(row, "section")} ({S(row, "teacher")}): λείπουν {S(row, "missing_hours")} ώρες"));
        foreach (var row in Objects(report["difficulties"]?["gap_rule_violations"])) difficulties.Children.Add(Ui.Secondary($"• {S(row, "teacher")}: ο κανόνας «{S(row, "rule") }» έχει απόκλιση ({S(row, "actual_gaps")} παρατηρούμενα συνολικά κενά)."));
        if (difficulties.Children.Count == 0) difficulties.Children.Add(Ui.Secondary("Καμία ακάλυπτη ώρα ή παραβίαση προτίμησης κενών."));
        body.Children.Add(Card("Δυσκολίες", difficulties));
        if (report["constraint_analysis"] is JsonObject analysis) body.Children.Add(ConstraintAnalysisCard(analysis));
        return body;
    }

    private Control ConstraintAnalysisCard(JsonObject analysis)
    {
        var summary = analysis["summary"];
        var panel = new StackPanel { Spacing = 12, Children = { NativeLayout.Stats(("Περιορισμοί", S(summary, "constraint_count")), ("Υποχρεωτικοί", S(summary, "hard_count")), ("Δεν καλύφθηκαν", S(summary, "violation_count")), ("Υψηλό βάρος", S(summary, "high_weight_violation_count"))) } };
        var violations = Objects(analysis["violations"]).ToArray(); var unevaluated = Objects(analysis["unevaluated"]).ToArray();
        if (violations.Length + unevaluated.Length == 0) panel.Children.Add(Ui.Secondary("Δεν βρέθηκαν παραβιάσεις περιορισμών στο αποθηκευμένο πρόγραμμα."));
        foreach (var row in violations) panel.Children.Add(Ui.Secondary($"{S(row, "message")}\nΒάρος {S(row, "weight")} · {(B(row, "is_hard") ? "Υποχρεωτικός" : "Προτίμηση")} · {S(row, "violation_count")} αποκλίσεις"));
        foreach (var row in unevaluated) panel.Children.Add(Ui.Secondary($"Δεν ελέγχθηκε: {S(row, "label")} · {S(row, "target")}. {S(row, "message")}"));
        foreach (var suggestion in Objects(analysis["weight_suggestions"]))
        {
            panel.Children.Add(Ui.Secondary(S(suggestion, "question")));
            if (S(suggestion, "constraint_id").Length == 0) continue;
            var apply = Ui.Button(B(suggestion, "is_hard") ? "Να γίνει χαλαρός" : "Μείωση βάρους", async () =>
            {
                var payload = new JsonObject { ["constraint_id"] = S(suggestion, "constraint_id"), ["weight"] = I(suggestion, "suggested_weight", 50) };
                if (B(suggestion, "is_hard")) payload["is_hard"] = false;
                var result = await Command("set-constraint-weight", payload);
                if (S(result, "status") == "error") throw new InvalidOperationException(ResultMessage(result));
                await ReloadAsync(); await Services.Dialogs.InfoAsync("Η αλλαγή αποθηκεύτηκε", "Η νέα αυστηρότητα θα χρησιμοποιηθεί στην επόμενη δημιουργία προγράμματος. Άνοιξε ξανά την αναφορά για νέο έλεγχο.");
            });
            panel.Children.Add(apply);
        }
        return Card("Αποτελέσματα ελέγχου ενεργών κανόνων", panel);
    }
}
