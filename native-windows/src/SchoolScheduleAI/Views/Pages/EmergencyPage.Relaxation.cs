using Avalonia.Controls;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class EmergencyPage
{
    private Control RelaxationReview(JsonObject proposal)
    {
        var selected = (proposal["selected_ids"] as JsonArray ?? new JsonArray()).Select(v => v?.GetValue<string>() ?? "").Where(v => v.Length > 0).ToHashSet();
        var options = ScheduleData.Objects(proposal["choices"]).ToArray();
        var checks = new List<CheckBox>();
        var body = new StackPanel { Spacing = 12 };
        body.Children.Add(Ui.Secondary(ScheduleData.S(proposal, "message")));
        var retry = Action("Νέα προσπάθεια με τις εξαιρέσεις (Google OR-Tools)", async () =>
        {
            if (selected.Count == 0) return;
            var payload = JsonNode.Parse(ScheduleData.S(proposal, "retry_payload_json"))!.AsObject();
            payload["relaxation_approval"] = new JsonObject {
                ["confirmed"] = true,
                ["source_digest"] = ScheduleData.S(proposal, "source_digest"),
                ["request_digest"] = ScheduleData.S(proposal, "request_digest"),
                ["selected_ids"] = Ids(selected)
            };
            await Retain(await Command("generate-emergency-schedule-candidate", payload));
        });
        retry.IsEnabled = selected.Count > 0;
        foreach (var option in options)
        {
            var id = ScheduleData.S(option, "id");
            var check = new CheckBox { Content = new TextBlock { Text = ScheduleData.S(option, "label"), TextWrapping = Avalonia.Media.TextWrapping.Wrap }, IsChecked = selected.Contains(id) };
            check.IsCheckedChanged += (_, _) => {
                if (check.IsChecked == true) selected.Add(id); else selected.Remove(id);
                retry.IsEnabled = selected.Count > 0;
            };
            checks.Add(check);
            body.Children.Add(check);
            body.Children.Add(Ui.Secondary(ScheduleData.S(option, "detail")));
        }
        body.Children.Add(NativeLayout.Row(
            Action("Επιλογή κανόνων κατανομής", () => {
                for (var i = 0; i < options.Length; i++)
                    if (ScheduleData.S(options[i], "kind") != "availability") checks[i].IsChecked = true;
                return Task.CompletedTask;
            }),
            Action("Καθαρισμός", () => { foreach (var check in checks) check.IsChecked = false; return Task.CompletedTask; })));
        body.Children.Add(NativeLayout.Row(Action("Ακύρωση νέας προσπάθειας", () => {
            _pending.Content = Card("Νέα προσπάθεια ακυρώθηκε", Ui.Secondary("Δεν εκτελέστηκε νέα αναζήτηση και δεν άλλαξαν οι κανόνες."));
            return Task.CompletedTask;
        }), retry));
        return Card(ScheduleData.S(proposal, "title"), body);
    }
}
