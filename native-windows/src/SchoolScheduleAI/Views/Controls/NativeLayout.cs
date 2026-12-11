using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Controls;

public static class NativeLayout
{
    public static StackPanel Intro(string title, string caption) => new() { Spacing = 6, Children = { new TextBlock { Text = title, Classes = { "heading" } }, new TextBlock { Text = caption, Classes = { "workspace-copy" } } } };
    public static WrapPanel Row(params Control[] controls)
    {
        var row = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var control in controls) { Ui.Detach(control); control.Margin = new Thickness(0, 0, 10, 8); row.Children.Add(control); }
        return row;
    }
    public static Control Segments((string Id, string Title)[] choices, string selected, Action<string> changed)
    {
        var panel = new WrapPanel { Orientation = Orientation.Horizontal };
        var buttons = new List<ToggleButton>();
        var synchronizing = false;
        foreach (var choice in choices)
        {
            var button = new ToggleButton { Content = choice.Title, IsChecked = selected == choice.Id, Classes = { "theme-segment" }, Tag = choice.Id };
            AutomationProperties.SetName(button, choice.Title);
            button.IsCheckedChanged += (_, _) =>
            {
                if (synchronizing) return;
                if (button.IsChecked != true) { synchronizing = true; button.IsChecked = true; synchronizing = false; return; }
                synchronizing = true;
                foreach (var item in buttons) item.IsChecked = ReferenceEquals(item, button);
                synchronizing = false; changed(choice.Id);
            };
            buttons.Add(button); panel.Children.Add(button);
        }
        return new Border { Tag = (Action<string>)(id => { synchronizing = true; foreach (var button in buttons) button.IsChecked = button.Tag?.ToString() == id; synchronizing = false; }), Classes = { "inset" }, Padding = new Thickness(4), CornerRadius = new CornerRadius(12), HorizontalAlignment = HorizontalAlignment.Left, Child = panel };
    }
    public static void SelectSegment(Control control, string selected)
    {
        if (control.Tag is Action<string> select) select(selected);
    }
    public static Control Stats(params (string Label, string Value)[] stats)
    {
        var grid = new Grid { ColumnDefinitions = new ColumnDefinitions(string.Join(',', stats.Select(_ => "*"))) };
        for (var i = 0; i < stats.Length; i++)
        {
            var card = new Border { Classes = { "inset" }, CornerRadius = new CornerRadius(14), Padding = new Thickness(14), Margin = new Thickness(0, 0, 10, 0), Child = new StackPanel { Spacing = 6, Children = { Ui.Secondary(stats[i].Label), new TextBlock { Text = stats[i].Value, FontSize = 24, FontWeight = FontWeight.Bold } } } };
            Grid.SetColumn(card, i); grid.Children.Add(card);
        }
        return grid;
    }
    public static DataGrid Table(IEnumerable<JsonObject> rows, params (string Title, double Width, Func<JsonObject, Control> Cell)[] columns)
    {
        var table = new DataGrid { AutoGenerateColumns = false, IsReadOnly = true, MinHeight = 240, MaxHeight = 560, ItemsSource = rows.ToArray(), SelectionMode = DataGridSelectionMode.Single };
        foreach (var column in columns) table.Columns.Add(new DataGridTemplateColumn { Header = column.Title, Width = new DataGridLength(column.Width, DataGridLengthUnitType.Star), CellTemplate = new FuncDataTemplate<JsonObject>((item, _) => column.Cell(item!)) });
        return table;
    }
    public static TextBlock Cell(string value) => new() { Text = value, Margin = new Thickness(8, 4), VerticalAlignment = VerticalAlignment.Center, TextWrapping = TextWrapping.Wrap };
    public static Control Empty(string title, string caption, string icon = "sections") => new Border { MinHeight = 140, Child = new StackPanel { VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Center, Spacing = 8, Children = { NativeSymbols.Icon(icon, 32), new TextBlock { Text = title, FontSize = 17, FontWeight = FontWeight.SemiBold }, Ui.Secondary(caption) } } };
}
