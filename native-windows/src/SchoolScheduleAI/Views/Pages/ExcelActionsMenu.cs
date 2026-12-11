using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

internal static class ExcelActionsMenu
{
    public static Button Create(string kind, Func<Task> export, Func<Task> import)
    {
        var button = MenuButton(kind);
        button.Flyout = new MenuFlyout { ItemsSource = new Control[] {
            Item(button, "Εξαγωγή Excel", export, "export"),
            Item(button, "Εισαγωγή Excel", import, "import"), new Separator(),
            Item(button, "Οδηγίες διαμόρφωσης Excel…", () => ShowGuideAsync(button, kind))
        } };
        return button;
    }

    public static Button CreateCatalog(IEnumerable<EntityChoice> choices, Func<string, Task> export, Func<string, Task> import)
    {
        var button = MenuButton("all");
        var exporting = new MenuItem { Header = "Εξαγωγή Excel", Icon = NativeSymbols.Icon("export", 16) };
        var importing = new MenuItem { Header = "Εισαγωγή Excel", Icon = NativeSymbols.Icon("import", 16) };
        var guides = new MenuItem { Header = "Οδηγίες διαμόρφωσης Excel" };
        foreach (var choice in choices)
        {
            exporting.Items.Add(Item(button, choice.Name, () => export(choice.Id)));
            if (choice.Id.StartsWith("schedule_", StringComparison.Ordinal)) continue;
            importing.Items.Add(Item(button, choice.Name, () => import(choice.Id)));
            guides.Items.Add(Item(button, choice.Name, () => ShowGuideAsync(button, choice.Id)));
        }
        button.Flyout = new MenuFlyout { ItemsSource = new Control[] { exporting, importing, new Separator(), guides } };
        return button;
    }

    private static Button MenuButton(string key)
    {
        var button = new Button { Content = NativeSymbols.Icon("excel", 20), Classes = { "glass" }, MinWidth = 36, MinHeight = 34, Padding = new Thickness(7) };
        AutomationProperties.SetName(button, "Ενέργειες Excel");
        AutomationProperties.SetAutomationId(button, "excel-actions-" + key);
        ToolTip.SetTip(button, "Excel: εξαγωγή, εισαγωγή και οδηγίες");
        return button;
    }

    private static MenuItem Item(Button button, string title, Func<Task> action, string? icon = null)
    {
        var item = new MenuItem { Header = title };
        if (icon is not null) item.Icon = NativeSymbols.Icon(icon, 16);
        item.Click += async (_, _) =>
        {
            if (!button.IsEnabled) return;
            button.IsEnabled = false;
            try { await action(); }
            catch (OperationCanceledException) { }
            catch (Exception error)
            {
                Diagnostics.Write("Excel action", error.Message);
                if (TopLevel.GetTopLevel(button) is Window owner) await new DialogService { Owner = owner }.ErrorAsync(error.Message);
            }
            finally { button.IsEnabled = true; }
        };
        return item;
    }

    private static async Task ShowGuideAsync(Button button, string kind)
    {
        if (TopLevel.GetTopLevel(button) is not Window owner) return;
        var window = new Window { Title = "Οδηγίες διαμόρφωσης Excel", Width = 680, Height = 560, MinWidth = 420, MinHeight = 320, CanResize = true };
        var close = new Button { Content = "Κλείσιμο", IsCancel = true, IsDefault = true, HorizontalAlignment = HorizontalAlignment.Right };
        close.Click += (_, _) => window.Close();
        var layout = new Grid { RowDefinitions = new RowDefinitions("Auto,*,Auto"), Margin = new Thickness(24), RowSpacing = 18 };
        layout.Children.Add(new TextBlock { Text = "Οδηγίες διαμόρφωσης Excel", Classes = { "heading" } });
        var instructions = Ui.Scroller(SchoolFormHelp.ExcelGuide(kind));
        Grid.SetRow(instructions, 1); layout.Children.Add(instructions);
        Grid.SetRow(close, 2); layout.Children.Add(close);
        window.Content = layout;
        await window.ShowFittedDialogAsync(owner);
    }
}
