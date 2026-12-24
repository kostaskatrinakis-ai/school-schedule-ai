using Avalonia.Controls;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Views.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using static SchoolScheduleAI.ViewModels.Pages.ScheduleData;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class EmergencyPage
{
    private Control PlanSummary(JsonObject plan)
    {
        var details = NativeLayout.Row();
        foreach (var (label, key, collection) in new[] { ("Απόντες", "absent_teacher_ids", "teachers"), ("Απόντα τμήματα", "absent_section_ids", "sections"), ("Μη διαθέσιμες αίθουσες", "unavailable_room_ids", "rooms"), ("Επηρεασμένα τμήματα", "modified_sections", "sections") })
            details.Children.Add(Field(label, new TextBlock { Text = Names(plan, key, collection), TextWrapping = Avalonia.Media.TextWrapping.Wrap, MaxWidth = 260 }));
        var body = new StackPanel { Spacing = 12, Children = { Ui.Secondary("Ημέρα: " + DayLabel(S(plan, "day"))), details } };
        if (plan["supervision_gaps"] is JsonArray { Count: > 0 })
            body.Children.Add(EmergencySupervisionCard.Build(Objects(plan["supervision_gaps"])));
        if (UsesFet(plan))
            body.Children.Add(Ui.Secondary($"FET · Εφικτό πρόγραμμα ({S(plan, "solver_status")}) · Δεν έχει αποδειχθεί ότι τα κενά είναι τα ελάχιστα δυνατά."));
        else if (plan["solver_execution"] is JsonObject execution && I(execution, "cp_sat_calls") > 0)
            body.Children.Add(Ui.Secondary($"CP-SAT · {I(execution, "configured_workers", 1)} workers · {I(execution, "cp_sat_calls")} στάδια αναζήτησης · κοινό όριο {S(execution, "time_budget_seconds")} δευτ. · {S(plan, "solver_status")}"));
        if (plan["replanning_metrics"] is JsonObject metrics)
            body.Children.Add(NativeLayout.Stats(("Διατηρήθηκαν", S(metrics, "preserved_entries")), ("Άλλαξαν", S(metrics, "changed_entries")), ("Ακυρώθηκαν", S(metrics, "cancelled_entries")), ("Προστέθηκαν", S(metrics, "added_entries"))));
        var dutyMessages = Objects(plan["validation"]?["duty_changes"]).Select(row => S(row, "message")).ToArray();
        if (dutyMessages.Length > 0)
        {
            var shifts = new StackPanel { Spacing = 6 };
            shifts.Children.Add(new TextBlock { Text = "Αλλαγές εφημεριών για τη συγκεκριμένη ημέρα",
                FontWeight = Avalonia.Media.FontWeight.SemiBold, TextWrapping = Avalonia.Media.TextWrapping.Wrap });
            foreach (var message in dutyMessages)
                shifts.Children.Add(new TextBlock { Text = message, TextWrapping = Avalonia.Media.TextWrapping.Wrap });
            body.Children.Add(shifts);
        }
        if (plan["diagnostics"] is JsonArray diagnostics)
            foreach (var line in diagnostics.Where(line => !dutyMessages.Contains(line?.ToString())).Take(6))
                body.Children.Add(Ui.Secondary(HumanEmergencyMessage(line?.ToString() ?? "")));
        if (I(plan, "format_version", 1) < 2)
            body.Children.Add(Ui.Secondary("Παλαιότερο έκτακτο: δημιούργησε νέα πρόταση για έλεγχο όλων των κανόνων και της κάλυψης μαθητών."));
        var changes = new StackPanel { Spacing = 8 };
        foreach (var change in Objects(plan["changes"]).Where(c => S(c, "kind") != "unchanged"))
            changes.Children.Add(new StackPanel { Spacing = 4, Children = { Ui.Secondary(S(change, "label")), Ui.Secondary($"{S(change, "reason")} · {S(change, "original_period")}η → {S(change, "new_period", "—")}η") } });
        if (changes.Children.Count > 0) body.Children.Add(new Expander { Header = "Αλλαγές από το κανονικό πρόγραμμα", Content = changes });
        if (plan["target_date"] is not null) body.Children.Add(Ui.Secondary("Ημερομηνία: " + S(plan, "target_date")));
        foreach (var pair in plan["absent_teacher_periods"] as JsonObject ?? new())
            body.Children.Add(Ui.Secondary(ScheduleData.Name(School, "teachers", pair.Key) + " · απουσία μόνο ώρες: " + string.Join(", ", (pair.Value as JsonArray ?? []).Select(p => p?.ToString()))));
        if (B(plan, "allow_day_extension")) body.Children.Add(Ui.Secondary("Επιτράπηκε μεταγενέστερη αποχώρηση μέσα στο σχολικό ωράριο. Ελέγξτε τη νέα τελευταία ώρα κάθε τμήματος."));
        if (plan["supervision_gaps"] is null) body.Children.Add(Ui.Secondary("Για αναλυτική αναφορά ομάδων και ωρών επίβλεψης, δημιουργήστε ξανά αυτή την παλαιότερη πρόταση."));
        if (plan["validation"] is JsonObject validation) body.Children.Add(EmergencyRuleReport(validation));
        return body;
    }
    private static string HumanEmergencyMessage(string value) => System.Text.RegularExpressions.Regex.Replace(value, @"\s*·?\s*ID\s+[A-Za-z0-9_:-]+", "").Replace("Ο solver", "Η αναζήτηση");
    private static Control EmergencyRuleReport(JsonObject validation)
    {
        var rows = new StackPanel { Spacing = 12 };
        foreach (var error in validation["errors"] as JsonArray ?? []) rows.Children.Add(Ui.Secondary(error?.ToString() ?? ""));
        foreach (var rule in Objects(validation["rules"]))
        {
            string Entities(string key) => string.Join(", ", Objects(rule[key]).Select(entity => S(entity, "name") + " [" + S(entity, "id") + "]"));
            var body = new StackPanel { Spacing = 5, Children = {
                Ui.Secondary(S(rule, "label")),
                Ui.Secondary($"{(B(rule, "is_hard") ? "Αυστηρός κανόνας" : "Προτίμηση")} · βάρος {I(rule, "weight")}/100 · μονάδες απόκλισης: {I(rule, "violation_units")}"),
                Ui.Secondary("Εκπαιδευτικοί: " + Entities("affected_teachers")), Ui.Secondary("Τμήματα: " + Entities("affected_sections")) } };
            if (rule["days"] is JsonArray { Count: > 0 } days) body.Children.Add(Ui.Secondary("Ημέρες απόκλισης: " + string.Join(", ", days.Select(day => DayLabel(day?.ToString() ?? "")))));
            rows.Children.Add(body);
        }
        rows.Children.Add(Ui.Secondary("Η απόκλιση μετρά την επίδραση του κανόνα στο συγκεκριμένο πρόγραμμα. Δεν αποτελεί απόδειξη ότι μια καλύτερη λύση είναι αδύνατη."));
        return new Expander { Header = "Αναλυτική αναφορά περιορισμών έκτακτου", Content = rows };
    }
}
