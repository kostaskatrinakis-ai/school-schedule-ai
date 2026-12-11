using Avalonia.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public static class ImprovementPlanView
{
    public static Control? Create(JsonObject candidate, JsonObject school)
    {
        var plan = candidate["solver_plan"] ?? candidate["candidate_data"]?["_improvement_proposal"]?["plan"] ?? candidate["candidate"]?["candidate_data"]?["_improvement_proposal"]?["plan"];
        if (plan is null) return null;
        var panel = new StackPanel { Spacing = 8 };
        var explanation = ScheduleData.S(plan, "assistant_text");
        if (explanation.Length > 0) panel.Children.Add(Ui.Secondary(explanation));
        foreach (var action in ScheduleData.Objects(plan["actions"]))
        {
            var kind = ScheduleData.S(action, "action_type");
            if (kind == "create_constraint" && action["constraint"] is JsonObject rule)
            {
                var name = ScheduleData.Name(school, "teachers", ScheduleData.S(rule, "teacher_id"));
                var label = ScheduleData.S(rule, "description", ScheduleData.S(rule, "name"));
                if (label.Length == 0) label = ScheduleData.S(rule, "constraint_type") switch {
                    "teacher_max_period" => $"Λήξη έως {ScheduleData.I(rule, "max_period")}η ώρα, τουλάχιστον {ScheduleData.I(rule, "min_days", 1)} ημέρα/ες",
                    "teacher_no_gaps" => "Χωρίς κενά", "teacher_max_gaps" => $"Έως {ScheduleData.I(rule, "max_gaps", ScheduleData.I(rule, "desired_gaps"))} κενά", "unavailable" => "Δήλωση μη διαθεσιμότητας",
                    "teacher_daily_hours_target" => $"Ακριβώς {ScheduleData.I(rule, "target_hours")} ώρες διδασκαλίας · " + (ScheduleData.S(rule, "day") is { Length: > 0 } day ? ScheduleData.DayLabel(day) : "τουλάχιστον μία οποιαδήποτε ημέρα"),
                    "teacher_start_period" => "Προτίμηση έναρξης διδασκαλίας", _ => "Νέος κανόνας για το ζητούμενο της βελτίωσης" };
                panel.Children.Add(Ui.Secondary($"• {name}: {label} · " + (ScheduleData.B(rule, "is_hard") ? "Υποχρεωτικό" : $"Προτίμηση, βάρος {ScheduleData.I(rule, "weight")}")));
            }
            else if (kind is "set_teacher_workload_target" or "update_teacher_workload_target") panel.Children.Add(Ui.Secondary("• Ημερήσιος στόχος συνολικής διδασκαλίας, με ξεχωριστή διατήρηση των τοπικών αναθέσεων."));
            else if (kind == "update_solver_rules") panel.Children.Add(Ui.Secondary("• Προσαρμογή στόχων ποιότητας και ισοκατανομής."));
        }
        foreach (var item in ScheduleData.Objects(candidate["request_evaluation"]))
            panel.Children.Add(Ui.Secondary(ScheduleData.S(item, "message", ScheduleData.S(item, "description"))));
        panel.Children.Add(Ui.Secondary("Οι νέοι κανόνες και το πρόγραμμα αποθηκεύονται μαζί μόνο με την Αποδοχή της πρότασης."));
        return Ui.Card("Πώς μεταφράστηκε το αίτημά σου", panel);
    }
}
