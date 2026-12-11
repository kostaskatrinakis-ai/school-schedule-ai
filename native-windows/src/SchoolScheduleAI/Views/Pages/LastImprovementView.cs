using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public static class LastImprovementView
{
    public static Control? Create(JsonObject response)
    {
        // The read-only backend returns a receipt only when its fingerprints
        // still match the active school data and saved timetable.
        if (response["status"]?.ToString() != "ok" ||
            response["improvement_result"] is not JsonObject receipt ||
            !ScheduleActivation.WasActivated(receipt)) return null;
        var message = receipt["message"]?.ToString();
        if (string.IsNullOrWhiteSpace(message)) return null;
        return new Border
        {
            Classes = { "card" },
            Child = new StackPanel
            {
                Spacing = 8,
                Children =
                {
                    new TextBlock { Text = "Τελευταία βελτίωση", FontSize = 14, FontWeight = FontWeight.SemiBold },
                    new TextBlock { Text = message, TextWrapping = TextWrapping.Wrap }
                }
            }
        };
    }
}
