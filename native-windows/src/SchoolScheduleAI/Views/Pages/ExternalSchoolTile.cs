using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

/// <summary>A subdued, explicitly labelled overlay; it is never a draggable local lesson.</summary>
public static class ExternalSchoolTile
{
    public static Border Create(ExternalSchoolDisplay.Slot slot, bool compact, bool conflict = false)
    {
        var text = Ui.Secondary((conflict ? "⚠ Σύμπτωση με τοπικό μάθημα\n" : "") + slot.Label);
        text.FontSize = compact ? 10 : 12;
        text.FontStyle = FontStyle.Italic;
        var tile = new Border {
            Padding = new Thickness(7), CornerRadius = new CornerRadius(7),
            Background = Brush.Parse(conflict ? "#20DF3939" : "#10808080"), Child = text
        };
        ToolTip.SetTip(tile, text.Text);
        Avalonia.Automation.AutomationProperties.SetName(tile, text.Text);
        return tile;
    }
}
