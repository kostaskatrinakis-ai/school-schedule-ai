using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;

namespace SchoolScheduleAI.Views.Controls;

internal static class CardChrome
{
    private static readonly Dictionary<string, bool> Expansion = new();

    public static Border Build(string title, Control body, Control? actions, bool collapsible, bool initiallyExpanded)
    {
        Ui.Detach(body);
        var expanded = !collapsible || Expansion.GetValueOrDefault(title, initiallyExpanded);
        var header = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto") };
        var stack = new StackPanel { Spacing = expanded ? 14 : 0 };
        var heading = new TextBlock { Text = title, FontSize = 14, FontWeight = FontWeight.SemiBold, VerticalAlignment = VerticalAlignment.Center };
        if (collapsible)
        {
            var arrow = new ContentControl { Content = NativeSymbols.Icon(expanded ? "chevron-down" : "chevron", 14), VerticalAlignment = VerticalAlignment.Center };
            var toggle = new ToggleButton
            {
                IsChecked = expanded,
                Background = Brushes.Transparent,
                BorderThickness = new Thickness(0),
                Padding = new Thickness(0, 5),
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Left,
                Content = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, Children = { arrow, heading } }
            };
            AutomationProperties.SetName(toggle, title);
            AutomationProperties.SetAutomationId(toggle, "card-disclosure-" + title);
            void Update()
            {
                var open = toggle.IsChecked == true;
                Expansion[title] = open;
                body.IsVisible = open;
                stack.Spacing = open ? 14 : 0;
                arrow.Content = NativeSymbols.Icon(open ? "chevron-down" : "chevron", 14);
                ToolTip.SetTip(toggle, (open ? "Σύμπτυξη: " : "Ανάπτυξη: ") + title);
            }
            toggle.IsCheckedChanged += (_, _) => Update();
            Update();
            header.Children.Add(toggle);
        }
        else header.Children.Add(heading);
        if (actions is not null)
        {
            Ui.Detach(actions);
            actions.HorizontalAlignment = HorizontalAlignment.Right;
            Grid.SetColumn(actions, 1);
            header.Children.Add(actions);
        }
        body.IsVisible = expanded;
        stack.Children.Add(header);
        stack.Children.Add(body);
        return new Border { Classes = { "card" }, Margin = new Thickness(0), Child = stack };
    }
}
