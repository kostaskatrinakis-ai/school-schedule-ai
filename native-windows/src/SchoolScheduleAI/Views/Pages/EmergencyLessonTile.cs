using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Styling;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Views.Pages;

/// <summary>Uses the same subject colors and accent border as the regular timetable.</summary>
public sealed class EmergencyLessonTile : Border
{
    public EmergencyLessonTile(EmergencyLessonPresentation lesson, bool compact)
    {
        var label = new TextBlock
        {
            Text = lesson.Text, FontSize = compact ? 11 : 12, FontWeight = FontWeight.Medium,
            TextWrapping = TextWrapping.Wrap, TextAlignment = TextAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Stretch,
            MaxLines = compact ? 2 : 0, TextTrimming = compact ? TextTrimming.CharacterEllipsis : TextTrimming.None
        };
        Child = label;
        Padding = new Thickness(7);
        CornerRadius = new CornerRadius(7);
        BorderThickness = new Thickness(3, 0, 0, 0);
        MinHeight = compact ? 44 : 72;
        ToolTip.SetTip(this, lesson.Text);
        void Colorize()
        {
            var colors = SubjectPalette.Get(lesson.SubjectId, lesson.SubjectName, ActualThemeVariant == ThemeVariant.Dark);
            Background = new SolidColorBrush(colors.Surface);
            BorderBrush = new SolidColorBrush(colors.Accent);
            label.Foreground = new SolidColorBrush(colors.Foreground);
        }
        ActualThemeVariantChanged += (_, _) => Colorize();
        Colorize();
    }
}
