using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Assistant;

public sealed partial class AssistantHost
{
    private bool _syncingModes;
    private string _resizeCorner = "br";
    private readonly Dictionary<string, ToggleButton> _modeButtons = new();
    private readonly StackPanel _context = new() { Spacing = 3 };
    private readonly TextBlock _validationNotice = Ui.Secondary("");
    private Control Header()
    {
        var handle = new Border { Height = 18, Background = Brushes.Transparent, Cursor = new Cursor(StandardCursorType.SizeAll), Child = new Border { Width = 64, Height = 5, CornerRadius = new CornerRadius(3), Background = Brushes.Gray, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center } };
        handle.PointerPressed += HeaderPointerPressed; handle.PointerMoved += HeaderPointerMoved; handle.PointerReleased += OnPointerReleased;
        AutomationProperties.SetName(handle, "Μετακίνηση Assistant");
        var pills = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var (id, label) in new[] { ("live", "Live"), ("history", "History"), ("telegram", "Telegram"), ("codex", "Codex") })
        {
            var tint = new SolidColorBrush(Color.Parse(id switch { "live" => "#248B55", "history" => "#1788A2", _ => "#367DF2" }));
            var button = new ToggleButton { Content = NativeSymbols.Label(id == "live" ? "assistant" : id, label, tint), Foreground = tint, BorderBrush = tint, BorderThickness = new Thickness(1), Classes = { "assistant-mode", id }, CornerRadius = new CornerRadius(18), FontSize = 13, Margin = new Thickness(0, 0, 6, 4), Padding = new Thickness(9, 5), IsChecked = _mode == id };
            AutomationProperties.SetAutomationId(button, "assistant-mode-" + id); AutomationProperties.SetName(button, label);
            button.IsCheckedChanged += (_, _) => { if (_syncingModes) return; if (button.IsChecked == true && !AssistantBusy()) SetAssistantMode(id); else RefreshModeButtons(); }; _modeButtons[id] = button; pills.Children.Add(button);
        }
        var fresh = Ui.Button("New", NewChat); fresh.Content = NativeSymbols.Label("plus", "New", new SolidColorBrush(Color.Parse("#D9861D"))); fresh.FontSize = 13; fresh.Margin = new Thickness(0, 0, 0, 4); fresh.CornerRadius = new CornerRadius(18); fresh.Classes.Add("assistant-round"); AutomationProperties.SetAutomationId(fresh, "assistant-new"); pills.Children.Add(fresh);
        var close = RoundButton("×", "Κλείσιμο Assistant", () => { Toggle(); return Task.CompletedTask; });
        var row = new Grid { ColumnDefinitions = new ColumnDefinitions("Auto,*,Auto"), RowDefinitions = new RowDefinitions("Auto,Auto"), ColumnSpacing = 10, RowSpacing = 6 };
        row.Children.Add(new TextBlock { Text = "Assistant", FontSize = 23, FontWeight = FontWeight.SemiBold, VerticalAlignment = VerticalAlignment.Center });
        Grid.SetColumn(pills, 1); row.Children.Add(pills); Grid.SetColumn(close, 2); row.Children.Add(close);
        void FitHeader()
        {
            var compact = row.Bounds.Width < 640;
            Grid.SetRow(pills, compact ? 1 : 0); Grid.SetColumn(pills, compact ? 0 : 1); Grid.SetColumnSpan(pills, compact ? 3 : 1);
        }
        row.SizeChanged += (_, _) => FitHeader();

        _status.FontSize = 11; _status.MaxHeight = 40;
        return new StackPanel { Spacing = 8, Margin = new Thickness(0, 0, 0, 12), Children = { handle, row, _status } };
    }
    private void RefreshModeButtons()
    {
        _syncingModes = true;
        foreach (var (id, button) in _modeButtons)
        {
            button.IsChecked = id == _mode;
            IBrush brush = id == _mode ? Brushes.White : new SolidColorBrush(Color.Parse(id switch { "live" => "#248B55", "history" => "#1788A2", _ => "#367DF2" }));
            button.Foreground = brush;
            var label = id switch { "live" => "Live", "history" => "History", "telegram" => "Telegram", _ => "Codex" };
            button.Content = NativeSymbols.Label(id == "live" ? "assistant" : id, label, brush);
        }
        _syncingModes = false;
    }
    private static Button RoundButton(string glyph, string name, Func<Task> action)
    {
        var button = Ui.Button(glyph, action); button.Width = 40; button.Height = 40; button.CornerRadius = new CornerRadius(20); button.Classes.Add("assistant-round"); button.Padding = new Thickness(0); button.FontSize = 20; button.HorizontalContentAlignment = HorizontalAlignment.Center; button.VerticalContentAlignment = VerticalAlignment.Center;
        AutomationProperties.SetName(button, name); ToolTip.SetTip(button, name); return button;
    }
    private void AddResizeHandles(Grid surface)
    {
        foreach (var corner in new[] { "tl", "tr", "bl", "br" })
        {
            var grip = new Border { Tag = corner, Width = 18, Height = 18, Background = Brushes.Transparent, Margin = new Thickness(-12), HorizontalAlignment = corner.Contains('l') ? HorizontalAlignment.Left : HorizontalAlignment.Right, VerticalAlignment = corner.Contains('t') ? VerticalAlignment.Top : VerticalAlignment.Bottom, Cursor = new Cursor(corner is "tl" or "br" ? StandardCursorType.TopLeftCorner : StandardCursorType.TopRightCorner) };
            AutomationProperties.SetName(grip, "Αλλαγή μεγέθους Assistant " + corner);
            grip.PointerPressed += ResizePointerPressed; grip.PointerMoved += ResizePointerMoved; grip.PointerReleased += OnPointerReleased; surface.Children.Add(grip);
        }
    }
    private async Task RefreshContext()
    {
        var school = await _services.Store.LoadAsync(); _context.Children.Clear();
        _context.Children.Add(new TextBlock { Text = ScheduleData.S(school, "school_name"), FontWeight = FontWeight.SemiBold });
        var sections = ScheduleData.Objects(school["sections"]).ToArray();
        var groups = sections.Count(s => ScheduleData.B(s, "is_teaching_group"));
        var structure = ScheduleData.IsGel(school) ? $"{sections.Length - groups} τμήματα · {groups} ομάδες ΓΕΛ" : $"{sections.Length} τμήματα";
        _context.Children.Add(Ui.Secondary($"{ScheduleData.Objects(school["teachers"]).Count()} καθηγητές · {structure} · {ScheduleData.Objects(school["teaching_requirements"]).Count()} αναθέσεις"));
        var report = await _services.Engine.ControlAsync("validation-report"); var issues = ScheduleData.Objects(report["issues"] ?? report["validation"]?["issues"]).ToArray();
        var errors = issues.Count(i => ScheduleData.S(i, "severity") == "error"); var warnings = issues.Count(i => ScheduleData.S(i, "severity") == "warning");
        _validationNotice.Foreground = new SolidColorBrush(Color.Parse("#B87815"));
        _validationNotice.Text = errors + warnings > 0 ? $"Ο assistant εντόπισε {errors} κρίσιμα και {warnings} προειδοποιήσεις στα δεδομένα. Γράψε ‘έλεγξε τα δεδομένα’ ή ‘τι λείπει;’ για αναλυτική αναφορά." : "";
        _validationNotice.IsVisible = errors + warnings > 0;
    }
}
