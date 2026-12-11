using Avalonia.Controls;
using Avalonia.Automation;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public static partial class SchoolStructureTools
{
    public static Control NativeSchool(AppServices services, JsonObject school, Func<Task> reload)
    {
        var name = Ui.Box(S(school, "school_name"));
        var periods = Num(1, 12, Math.Max(1, I(school["schedule_frame"], "periods_per_day")));
        var selectedDays = ScheduleData.Days(school).ToHashSet();
        var days = new[] { "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday" }.Select(day => new CheckBox { Content = ScheduleData.DayLabel(day), Tag = day, IsChecked = selectedDays.Contains(day) }).ToArray();
        var leaders = new[] { new EntityChoice("", "Χωρίς επιλογή") }.Concat(ScheduleData.Choices(school, "teachers")).ToArray();
        var director = new ComboBox { ItemsSource = leaders, MinWidth = 220 };
        var deputy = new ComboBox { ItemsSource = leaders, MinWidth = 220 };
        Select(director, S(school, "director_teacher_id")); Select(deputy, S(school, "deputy_teacher_id"));
        var save = Ui.Button("Αποθήκευση", async () =>
        {
            var current = await services.Store.LoadAsync();
            current["school_name"] = name.Text?.Trim() ?? "";
            current["schedule_frame"] = new JsonObject { ["periods_per_day"] = (int)(periods.Value ?? 7), ["days"] = new JsonArray(days.Where(d => d.IsChecked == true).Select(d => JsonValue.Create(d.Tag!.ToString())).ToArray<JsonNode?>()) };
            current["director_teacher_id"] = SelectedId(director, ""); current["deputy_teacher_id"] = SelectedId(deputy, "");
            await services.Store.SaveAsync(current); services.Refresh(); await reload();
        }); save.Classes.Add("primary");
        AutomationProperties.SetName(name, "Όνομα Σχολείου"); AutomationProperties.SetAutomationId(name, "school-name");
        return Ui.Card("Σχολείο", new StackPanel { Spacing = 12, Children = {
            Field("Όνομα", name), Field("Ώρες ανά ημέρα", periods), Field("Ημέρες", NativeLayout.Row(days)),
            NativeLayout.Row(Field("Διευθυντής", director), Field("Υποδιευθυντής", deputy)), save } }, collapsible: true, initiallyExpanded: false);
    }
}
