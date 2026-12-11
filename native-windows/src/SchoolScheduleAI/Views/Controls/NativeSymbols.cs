using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Shapes;
using Avalonia.Layout;
using Avalonia.Media;

namespace SchoolScheduleAI.Views.Controls;

// Original vector equivalents for the macOS navigation symbols; no platform font dependency.
public static class NativeSymbols
{
    public static Control Icon(string name, double size = 19, IBrush? brush = null)
    {
        var data = name switch
        {
            "school" => "M2,8 L12,3 L22,8 L12,13 Z M6,11 L6,17 Q12,22 18,17 L18,11 M22,8 L22,17",
            "sections" => "M3,21 V7 H11 V21 M11,21 V3 H21 V21 M6,10 H8 M6,14 H8 M6,18 H8 M14,7 H17 M14,11 H17 M14,15 H17 M1,21 H23",
            "teachers" => "M9,11 A4,4 0 1 0 9,3 A4,4 0 1 0 9,11 M2,21 V18 Q2,14 9,14 Q16,14 16,18 V21 M17,4 Q23,7 17,11 M19,14 Q23,15 23,19 V21",
            "subjects" => "M3,3 H8 V21 H3 Z M10,3 H14 V21 H10 Z M17,4 L21,3 L24,20 L20,21 Z",
            "curriculum" => "M3,3 H21 V21 H3 Z M6,8 H7 M10,8 H18 M6,12 H7 M10,12 H18 M6,16 H7 M10,16 H18",
            "constraints" => "M7,18 V12 A5,5 0 0 1 17,12 V18 M5,21 H19 M12,1 V4 M3,5 L5,7 M21,5 L19,7 M1,12 H4 M20,12 H23",
            "live" => "M8,3 H16 M9,3 V10 L5,15 H19 L15,10 V3 M12,15 V23",
            "schedule" or "emergency" => "M3,5 H21 V21 H3 Z M3,10 H21 M7,2 V7 M17,2 V7 M7,14 H9 M12,14 H14 M17,14 H19 M7,18 H9 M12,18 H14",
            "archives" => "M2,3 H22 V8 H2 Z M4,8 V21 H20 V8 M9,12 H15",
            "duties" or "validation" => "M12,2 L21,6 V13 Q21,19 12,23 Q3,19 3,13 V6 Z M7,12 L11,16 L17,9",
            "settings" => "M12,8 A4,4 0 1 0 12,16 A4,4 0 1 0 12,8 M9,2 H15 L16,5 L19,6 L22,9 V15 L19,16 L18,19 L15,22 H9 L8,19 L5,18 L2,15 V9 L5,8 L6,5 Z",
            "assistant" => "M13,2 L16,9 L23,12 L16,15 L13,22 L10,15 L3,12 L10,9 Z M4,1 V7 M1,4 H7",
            "sidebar" => "M2,3 H22 V21 H2 Z M8,3 V21 M4,7 H6 M4,11 H6",
            "export" => "M4,11 V21 H20 V11 M12,16 V2 M7,7 L12,2 L17,7",
            "import" => "M4,11 V21 H20 V11 M12,2 V16 M7,11 L12,16 L17,11",
            "trash" => "M3,6 H21 M9,6 V2 H15 V6 M5,6 L6,22 H18 L19,6 M10,10 V18 M14,10 V18",
            "edit" => "M4,16 L17,3 L21,7 L8,20 L3,21 Z M14,6 L18,10 M3,21 H22",
            "lock" => "M6,10 V7 A6,6 0 0 1 18,7 V10 M4,10 H20 V22 H4 Z M12,14 V18",
            "report" => "M4,2 H15 L21,8 V22 H4 Z M15,2 V8 H21 M8,18 V14 M12,18 V11 M16,18 V15",
            "reload" => "M21,10 A9,9 0 1 0 20,17 M21,3 V10 H14",
            "attach" => "M8,13 L15,6 A3,3 0 0 1 19,10 L10,19 A5,5 0 0 1 3,12 L13,2 M6,15 L15,6",
            "microphone" => "M9,3 A3,3 0 0 1 15,3 V11 A3,3 0 0 1 9,11 Z M5,10 V11 A7,7 0 0 0 19,11 V10 M12,18 V23 M8,23 H16",
            "history" => "M3,10 A9,9 0 1 1 5,19 M3,3 V10 H10 M12,6 V12 L16,15",
            "telegram" => "M2,10 L22,2 L17,22 L11,15 L6,19 V12 Z M6,12 L22,2 M11,15 L22,2",
            "codex" => "M12,11 A4,4 0 1 0 12,3 A4,4 0 1 0 12,11 M4,22 V19 Q4,14 12,14 Q20,14 20,19 V22",
            "stop" => "M6,6 H18 V18 H6 Z",
            "plus" => "M12,3 V21 M3,12 H21",
            "excel" => "M3,3 H21 V21 H3 Z M3,9 H21 M3,15 H21 M9,3 V21 M15,3 V21",
            "chevron-down" => "M5,9 L12,16 L19,9",
            "chevron" => "M9,5 L16,12 L9,19",
            "light" => "M12,7 A5,5 0 1 0 12,17 A5,5 0 1 0 12,7 M12,0 V3 M12,21 V24 M0,12 H3 M21,12 H24 M3,3 L5,5 M19,19 L21,21 M3,21 L5,19 M19,5 L21,3",
            "dark" => "M19,16 A9,9 0 0 1 9,3 A10,10 0 1 0 21,17 Z",
            "system" => "M12,2 A10,10 0 1 0 12,22 A10,10 0 1 0 12,2 M12,2 V22",
            _ => "M12,2 A10,10 0 1 0 12,22 A10,10 0 1 0 12,2"
        };
        var path = new Avalonia.Controls.Shapes.Path { Data = Geometry.Parse(data), StrokeThickness = 1.65, Width = 24, Height = 24, StrokeLineCap = PenLineCap.Round, StrokeJoin = PenLineJoin.Round };
        if (brush is not null) path.Stroke = brush;
        else path.Bind(Avalonia.Controls.Shapes.Shape.StrokeProperty, new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("GlassInkBrush"));
        return new Viewbox { Width = size, Height = size, Stretch = Stretch.Uniform, Child = path };
    }
    public static StackPanel Label(string icon, string title, IBrush? brush = null) => new()
    { Orientation = Orientation.Horizontal, Spacing = 8, Children = { Icon(icon, 19, brush), new TextBlock { Text = title, VerticalAlignment = VerticalAlignment.Center } } };
}
