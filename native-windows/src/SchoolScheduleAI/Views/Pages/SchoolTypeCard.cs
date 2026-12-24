using System.Text.Json.Nodes;
using Avalonia.Automation;
using Avalonia.Controls;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

internal static class SchoolTypeCard
{
    internal static Control Create(AppServices services, JsonObject school, Func<Task> reload, Func<Task<bool>> mayReload) =>
        Build(school, SchoolProfiles.Current, async payload =>
        {
            var result = await services.Engine.ControlAsync("school-type", payload);
            if (result["status"]?.ToString() != "ok")
                throw new InvalidOperationException(WorkspacePage.ResultMessage(result));
            services.Refresh();
            await reload();
        }, mayReload, (title, text) => services.Dialogs.ConfirmAsync(title, text), SchoolProfiles.Open);

    internal static Control Build(JsonObject school, string profile, Func<JsonObject, Task> apply,
        Func<Task<bool>> mayReload, Func<string, string, Task<bool>> confirm, Action<string> open)
    {
        var current = ScheduleData.S(school, "school_type", "gymnasium");
        bool occupied = new[] { "teachers", "sections", "rooms", "external_teaching", "teaching_requirements", "assignments", "constraints", "emergency_plans", "duty_assignments" }
                .Any(key => ScheduleData.Objects(school[key]).Any()) ||
            ScheduleData.Objects(school["subjects"]).Any(s => ScheduleData.S(s, "required_room_id") != "") ||
            ScheduleData.Objects(school["base_schedule"]?["scheduled_assignments"]).Any() || school["fet_source"] != null;
        var text = Ui.Secondary(current switch
        {
            "gel" => "Ημερήσιο ΓΕΛ · Α΄ 35 ώρες · Β΄ 30 + 5 προσανατολισμού · Γ΄ 14 + 18 προσανατολισμού",
            "gymnasium" => "Η επιλογή φορτώνει αυτόματα τα μαθήματα και τις εβδομαδιαίες ώρες ανά τάξη.",
            _ => "Το υπάρχον σχολείο έχει διαφορετικό τύπο. Για Γυμνάσιο ή ΓΕΛ άνοιξε ξεχωριστό προφίλ."
        });
        var controls = new StackPanel { Spacing = 8 };
        Control picker = null!;
        picker = NativeLayout.Segments([("gymnasium", "Γυμνάσιο"), ("gel", "Γενικό Λύκειο (ΓΕΛ)")], current,
            async type => await SelectAsync(type));
        AutomationProperties.SetAutomationId(picker, "school-type");
        var load = Ui.Button("Φόρτωση μαθημάτων και ωρών", () => SelectAsync(current));
        load.IsVisible = current is "gymnasium" or "gel";
        var row = NativeLayout.Row(picker, load);
        if (profile != SchoolProfiles.Main)
            row.Children.Add(Ui.Button("Βασικό προφίλ", () => { open(SchoolProfiles.Main); return Task.CompletedTask; }));
        else
        {
            foreach (var type in new[] { "gel", "gymnasium" })
                if (File.Exists(Path.Combine(SchoolProfiles.DirectoryFor(AppPaths.MainRoot, type), "runtime", "school_data.json")))
                    row.Children.Add(Ui.Button($"Άνοιγμα προφίλ {SchoolProfiles.Title(type)}", () => { open(type); return Task.CompletedTask; }));
        }
        controls.Children.Add(row);
        controls.Children.Add(text);
        return Ui.Card(profile == SchoolProfiles.Main ? "Τύπος σχολείου" : $"Ξεχωριστό προφίλ · {SchoolProfiles.Title(profile)}", controls);

        async Task SelectAsync(string type)
        {
            if (!controls.IsEnabled || type is not ("gymnasium" or "gel")) return;
            controls.IsEnabled = false;
            try
            {
                if (type != current && (occupied || current is not ("gymnasium" or "gel") || (profile != SchoolProfiles.Main && profile != type)))
                {
                    var target = profile == SchoolProfiles.Main ? type : SchoolProfiles.Main;
                    if (await confirm("Άνοιγμα ξεχωριστού προφίλ",
                        $"Τα δεδομένα του τρέχοντος σχολείου θα μείνουν ανέπαφα. Να ανοίξει σε άλλο παράθυρο το {SchoolProfiles.Title(target)};"))
                        open(target);
                    return;
                }
                if (!await mayReload()) return;
                if (current != type && ScheduleData.Objects(school["subjects"]).Any() &&
                    !await confirm("Αλλαγή τύπου σχολείου", $"Να φορτωθούν στο ενεργό σχολείο τα μαθήματα και οι ώρες για {SchoolProfiles.Title(type)};"))
                    return;
                text.Text = "Φόρτωση μαθημάτων και ωρών…";
                await apply(new JsonObject { ["school_type"] = type, ["expected_revision"] = school["_native_expected_revision"]?.DeepClone() });
            }
            catch (Exception ex) { text.Text = ex.Message; }
            finally
            {
                NativeLayout.SelectSegment(picker, current);
                controls.IsEnabled = true;
            }
        }
    }
}
