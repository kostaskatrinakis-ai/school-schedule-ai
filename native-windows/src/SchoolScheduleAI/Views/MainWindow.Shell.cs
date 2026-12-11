using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Models;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views;

public sealed partial class MainWindow
{
    private readonly TextBlock _workspaceCaption = new() { Classes = { "workspace-copy" } };
    private readonly TextBlock _teacherCount = new();
    private readonly TextBlock _sectionCount = new();
    private readonly Dictionary<string, ToggleButton> _themeSegments = new();
    private bool _synchronizingTheme;

    private static string WorkspaceTitle(string key) => key switch
    {
        "sections" => "Τμήματα & Δομή", "teachers" => "Εκπαιδευτικοί", "subjects" => "Μαθήματα",
        "curriculum" => "Αναθέσεις", "constraints" => "Περιορισμοί", "live" => "Live",
        "schedule" => "Πρόγραμμα", "emergency" => "Έκτακτο Πρόγραμμα", "archives" => "Αποθηκευμένα",
        "duties" => "Εφημερίες", "validation" => "Έλεγχος", "settings" => "Ρυθμίσεις", _ => "School Schedule AI"
    };

    private Control BuildSidebar()
    {
        var stack = new StackPanel { Spacing = 18, Margin = new Thickness(22, 22, 22, 14) };
        var badge = AppBrandIcon.Create(38);
        stack.Children.Add(new StackPanel { Orientation = Orientation.Horizontal, Spacing = 10, Children =
        { badge, new StackPanel { Spacing = 2, Children = { new TextBlock { Text = "School Schedule AI", Classes = { "rail-heading" }, TextWrapping = TextWrapping.Wrap }, new TextBlock { Text = "Τοπικός χώρος", Classes = { "workspace-copy" } } } } } });
        var modes = new Grid { ColumnDefinitions = new ColumnDefinitions("*,*,*"), ColumnSpacing = 4 };
        var modeIndex = 0;
        foreach (var (key, label) in new[] { ("system", "Σύστημα"), ("light", "Φωτεινό"), ("dark", "Σκούρο") })
        {
            var labelPanel = new StackPanel { Spacing = 4, HorizontalAlignment = HorizontalAlignment.Center, Children =
            {
                NativeSymbols.Icon(key, 16),
                new TextBlock { Text = label, FontSize = 11, HorizontalAlignment = HorizontalAlignment.Center }
            } };
            var button = new ToggleButton { Content = labelPanel, Classes = { "appearance-option" } };
            AutomationProperties.SetAutomationId(button, "appearance-" + key);
            Grid.SetColumn(button, modeIndex++);
            AutomationProperties.SetName(button, label); ToolTip.SetTip(button, label);
            button.IsCheckedChanged += (_, _) =>
            {
                if (_synchronizingTheme) return;
                if (button.IsChecked == true) _services.Preferences.Set("theme", key);
                RefreshThemeSegments();
            };
            _themeSegments[key] = button; modes.Children.Add(button);
        }
        var appearance = new Border { Classes = { "rail-surface" }, CornerRadius = new CornerRadius(28), BorderThickness = new Thickness(1), Padding = new Thickness(4), Child = modes };
        appearance.Bind(Border.BorderBrushProperty, new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("GlassBorderBrush"));
        AutomationProperties.SetName(appearance, "Θέμα εμφάνισης");
        stack.Children.Add(appearance);
        RefreshThemeSegments();
        stack.Children.Add(new TextBlock { Text = "Πλοήγηση", Classes = { "workspace-copy" } });
        var navigation = new StackPanel { Spacing = 8 };
        foreach (var page in NavigationPage.All)
        {
            var label = new Grid { ColumnDefinitions = new ColumnDefinitions("24,*,18"), MinHeight = 32, Margin = new Thickness(6, 0) };
            label.Children.Add(NativeSymbols.Icon(page.Key));
            var title = new TextBlock { Text = WorkspaceTitle(page.Key), TextWrapping = TextWrapping.Wrap, FontWeight = FontWeight.Medium, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(10, 0, 6, 0) };
            Grid.SetColumn(title, 1); label.Children.Add(title);
            var chevron = NativeSymbols.Icon("chevron", 12); chevron.Classes.Add("selection-chevron"); Grid.SetColumn(chevron, 2); label.Children.Add(chevron);
            var button = new Button { Content = label, Classes = { "rail" } };
            AutomationProperties.SetName(button, page.Title); AutomationProperties.SetAutomationId(button, "nav-" + page.Key);
            ToolTip.SetTip(button, page.Title); button.Click += (_, _) => Navigate(page.Key);
            _navigation[page.Key] = button; navigation.Children.Add(button);
        }
        stack.Children.Add(navigation);
        var assistant = new Button { Content = NativeSymbols.Label("assistant", "AI Assistant"), Classes = { "rail", "assistant-launch" }, HorizontalContentAlignment = HorizontalAlignment.Center };
        AutomationProperties.SetName(assistant, "AI Assistant"); assistant.Click += (_, _) => _assistant?.Open(); stack.Children.Add(assistant);
        stack.Children.Add(new Separator { Margin = new Thickness(0, 12) });
        foreach (var count in new[] { _teacherCount, _sectionCount })
            stack.Children.Add(new Border { Classes = { "rail-surface" }, CornerRadius = new CornerRadius(24), BorderThickness = new Thickness(1), BorderBrush = new SolidColorBrush(Color.Parse("#26000000")), Padding = new Thickness(14), Child = count });
        return new Border { MinWidth = 292, MaxWidth = 380, Background = Brushes.Transparent, Child = Ui.Scroller(stack) };
    }

    private void RefreshThemeSegments()
    {
        var selected = _services.Preferences.Get("theme", "system");
        _synchronizingTheme = true;
        try { foreach (var pair in _themeSegments) pair.Value.IsChecked = pair.Key == selected; }
        finally { _synchronizingTheme = false; }
    }

    private Control BuildWorkspaceHeader()
    {
        _schoolName.Classes.Add("workspace-title");
        var title = new StackPanel { Spacing = 4, Children = { _schoolName, _workspaceCaption } };
        var summary = new Border { CornerRadius = new CornerRadius(14), Padding = new Thickness(12, 8), VerticalAlignment = VerticalAlignment.Center, Child = _counts };
        summary.Classes.Add("inset");
        var heading = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto"), Margin = new Thickness(0, 0, 0, 24) };
        heading.Children.Add(title); Grid.SetColumn(summary, 1); heading.Children.Add(summary);
        var toggle = new Button { Content = NativeSymbols.Icon("sidebar"), Width = 34, Padding = new Thickness(7) };
        AutomationProperties.SetName(toggle, "Εμφάνιση / απόκρυψη πλοήγησης"); ToolTip.SetTip(toggle, "Εμφάνιση / απόκρυψη πλοήγησης · Ctrl+B");
        toggle.Click += (_, _) => ToggleNavigation();
        MenuItem Item(string text, Action action) { var item = new MenuItem { Header = text }; item.Click += (_, _) => action(); return item; }
        var menu = new Menu { ItemsSource = new[]
        {
            new MenuItem { Header = "Εφαρμογή", ItemsSource = new[] { Item("Ρυθμίσεις", () => Navigate("settings")), Item("AI Assistant", () => _assistant?.Open()), Item("Εισαγωγή από πηγές…", () => OpenSourceImport()), Item("Έλεγχος για ενημερώσεις…", ShowUpdateStatus), Item("Έξοδος", Close) } },
            new MenuItem { Header = "Εμφάνιση", ItemsSource = new[] { Item("Εμφάνιση / απόκρυψη πλοήγησης", ToggleNavigation), Item("Σύστημα", () => _services.Preferences.Set("theme", "system")), Item("Φωτεινό", () => _services.Preferences.Set("theme", "light")), Item("Σκούρο", () => _services.Preferences.Set("theme", "dark")) } }
        } };
        var toolbar = new DockPanel { Margin = new Thickness(0, 0, 0, 18), LastChildFill = false };
        DockPanel.SetDock(menu, Dock.Right); toolbar.Children.Add(menu); toolbar.Children.Add(toggle);
        return new StackPanel { Children = { toolbar, heading } };
    }
    private async void OpenSourceImport()
    {
        try { if (_ready) await new Pages.SourceImportDialog(_services).ShowAsync(); }
        catch (Exception error) { await _services.Dialogs.ErrorAsync(error.Message); }
    }
}
