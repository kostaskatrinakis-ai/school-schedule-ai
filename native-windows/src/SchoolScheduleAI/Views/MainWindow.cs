using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Styling;
using Avalonia.Platform;
using Avalonia.Threading;
using SchoolScheduleAI.Models;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Pages;
using SchoolScheduleAI.Views.Assistant;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views;

public sealed partial class MainWindow : Window
{
    private readonly AppServices _services;
    private readonly ContentControl _page = new();
    private readonly TextBlock _counts = new();
    private readonly TextBlock _schoolName = new() { FontWeight = FontWeight.SemiBold };
    private readonly Dictionary<string, Button> _navigation = new();
    private readonly Grid _root = new();
    private readonly Grid _shell = new() { ColumnDefinitions = new ColumnDefinitions("314,1,*") };
    private Control? _sidebarControl;
    private GridSplitter? _sidebarSplitter;
    private double _sidebarWidth = 314;
    private readonly Border _backdrop = new();
    private readonly CancellationTokenSource _lifetime = new();
    private AssistantHost? _assistant;
    private bool _ready;
    private bool _allowClose;
    private bool _checkingClose;
    private string _selected = "sections";

    public MainWindow(AppServices services)
    {
        _services = services;
        services.NavigationHandler = NavigateAsync;
        services.Dialogs.Owner = this;
        Title = "School Schedule AI";
        if (SchoolProfiles.Current != SchoolProfiles.Main)
            Title += " · " + SchoolProfiles.Title(SchoolProfiles.Current);
        if (OperatingSystem.IsWindows())
        {
            var signal = new EventWaitHandle(false, EventResetMode.AutoReset, SchoolProfiles.MutexName + ".Activate");
            var registration = ThreadPool.RegisterWaitForSingleObject(signal, (_, _) => Dispatcher.UIThread.Post(() =>
            {
                if (_lifetime.IsCancellationRequested) return;
                if (WindowState == WindowState.Minimized) WindowState = WindowState.Normal;
                Activate();
            }), null, Timeout.Infinite, false);
            Closed += (_, _) => { registration.Unregister(null); signal.Dispose(); };
        }
        var screen = Screens.Primary;
        var availableWidth = screen is null ? 1320 : screen.WorkingArea.Width / screen.Scaling - 32;
        var availableHeight = screen is null ? 860 : screen.WorkingArea.Height / screen.Scaling - 40;
        Width = Math.Min(1320, availableWidth); Height = Math.Min(860, availableHeight);
        MinWidth = Math.Min(900, availableWidth); MinHeight = Math.Min(560, availableHeight);
        Icon = new WindowIcon(AssetLoader.Open(new Uri("avares://SchoolScheduleAI/Assets/AppIcon.ico")));
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Background = Brushes.Transparent;
        _root.Children.Add(_backdrop);
        _page.Content = new TextBlock { Text = "Προετοιμασία εφαρμογής…", HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
        var shell = _shell;
        _sidebarControl = BuildSidebar();
        shell.Children.Add(_sidebarControl);
        var splitter = new GridSplitter { ResizeDirection = GridResizeDirection.Columns, Background = Brushes.Transparent };
        _sidebarSplitter = splitter;
        Grid.SetColumn(splitter, 1); shell.Children.Add(splitter);
        var workspace = new Grid { RowDefinitions = new RowDefinitions("Auto,*"), Margin = new Thickness(36, 28, 36, 28) };
        workspace.Children.Add(BuildWorkspaceHeader());
        Grid.SetRow(_page, 1); workspace.Children.Add(_page); Grid.SetColumn(workspace, 2); shell.Children.Add(workspace);
        _root.Children.Add(shell);
        var launcher = new Button { Content = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 9, Children = {
            AppBrandIcon.Create(30),
            new TextBlock { Text = "Timetable agent", FontWeight = FontWeight.SemiBold, VerticalAlignment = VerticalAlignment.Center }
        } }, CornerRadius = new CornerRadius(28), BorderBrush = new SolidColorBrush(Color.Parse("#99367DF2")), Padding = new Thickness(12, 9, 16, 9), HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Bottom, Margin = new Thickness(24) };
        Avalonia.Automation.AutomationProperties.SetName(launcher, "Timetable agent");
        ToolTip.SetTip(launcher,"Άνοιγμα βοηθού · Ctrl+J");launcher.Click+=(_,_)=>_assistant?.Toggle();_root.Children.Add(launcher);
        Content = _root;
        services.Preferences.Changed += PreferencesChanged;
        services.RefreshRequested += RefreshRequested;
        services.Engine.SolverOperationStarted += ShowSolverProgress;
        Opened += async (_, _) => await InitializeAsync();
        Activated += (_, _) => ApplyAppearance();
        ActualThemeVariantChanged += (_, _) => ApplyAppearance();
        KeyDown += HandleKey;
        Closing += async (_, e) =>
        {
            if (_allowClose || _page.Content is not DataCollectionPage records) { _lifetime.Cancel(); return; }
            e.Cancel = true;
            if (_checkingClose) return;
            _checkingClose = true;
            try
            {
                if (await records.CanLeaveAsync()) { _allowClose = true; Dispatcher.UIThread.Post(Close); }
            }
            catch (Exception ex) { await services.Dialogs.ErrorAsync(ex.Message); }
            finally { _checkingClose = false; }
        };
        Closed += (_, _) =>
        {
            services.Preferences.Changed -= PreferencesChanged;
            services.RefreshRequested -= RefreshRequested;
            services.Engine.SolverOperationStarted -= ShowSolverProgress;
            services.NavigationHandler = null;
            _assistant?.Dispose();
            _lifetime.Dispose();
        };
        ApplyAppearance();
        ApplyNavigationVisibility();
    }

    private void ShowSolverProgress(object? sender, SolverOperation operation) => Dispatcher.UIThread.Post(async () =>
    {
        if (_lifetime.IsCancellationRequested || operation.Snapshot().IsCompleted) return;
        try
        {
            var owner = (Window)this;
            while (owner.OwnedWindows.LastOrDefault(child => child.IsVisible) is Window child) owner = child;
            var opaque = _services.Preferences.Get("reduce_transparency", false) || WindowsAppearance.RequiresOpaque();
            await new SolverProgressDialog(operation, opaque, owner).ShowFittedDialogAsync(owner);
        }
        catch (Exception ex) { Diagnostics.Write("Solver progress window", ex.Message); }
    });

    private async Task InitializeAsync()
    {
        try
        {
            await _services.Engine.InitializeAsync(_lifetime.Token);
            _ready = true;
            if(_assistant is not null){_root.Children.Remove(_assistant);_assistant.Dispose();}
            _assistant = new AssistantHost(_services);
            _root.Children.Add(_assistant);
            Navigate(_services.Preferences.Get("selected_page", "sections"));
            await RefreshCountsAsync();
            try{await _assistant.InitializeAsync();}catch(Exception ex){Diagnostics.Write("Assistant startup",ex.Message);}
        }
        catch (OperationCanceledException) { }
        catch (Exception error)
        {
            var retry = new Button { Content = "Επανάληψη" }; retry.Click += async (_, _) => await InitializeAsync();
            var recovery = new Button { Content = "Έλεγχος αντιγράφων ασφαλείας" };
            recovery.Click += async (_, _) => await RecoverAsync();
            _page.Content = new StackPanel { Spacing = 16, VerticalAlignment = VerticalAlignment.Center, MaxWidth = 700, Children =
            { new TextBlock { Text = "Η εφαρμογή χρειάζεται προσοχή", Classes = { "heading" } }, new TextBlock { Text = error.Message, TextWrapping = TextWrapping.Wrap }, retry, recovery } };
        }
    }

    private async Task RecoverAsync()
    {
        try
        {
            var status = await _services.Engine.ControlAsync("school-recovery-status");
            var backup = status["backup"]?.ToString();
            if (string.IsNullOrEmpty(backup)) { await _services.Dialogs.InfoAsync("Αντίγραφα", "Δεν βρέθηκε έγκυρο αντίγραφο ασφαλείας."); return; }
            if (!await _services.Dialogs.ConfirmAsync("Επαναφορά", $"Να επαναφερθεί το αντίγραφο {backup}; Το τρέχον αρχείο θα διατηρηθεί ξεχωριστά.")) return;
            await _services.Engine.ControlAsync("restore-school-backup", new() { ["backup"] = backup, ["expected_revision"] = status["expected_revision"]?.DeepClone() });
            await InitializeAsync();
        }
        catch (Exception ex) { await _services.Dialogs.ErrorAsync(ex.Message); }
    }

    private async void Navigate(string key)
    {
        try { await NavigateAsync(key); }
        catch (Exception ex) { await _services.Dialogs.ErrorAsync(ex.Message); }
    }

    private async Task NavigateAsync(string key)
    {
        if (!_ready) return;
        if (_page.Content is DataCollectionPage records && !await records.CanLeaveAsync()) return;
        if (!_navigation.ContainsKey(key)) key = "sections";
        _selected = key;
        _workspaceCaption.Text = WorkspaceTitle(key);
        foreach (var item in _navigation) item.Value.Classes.Set("selected", item.Key == key);
        _page.Content = PageFactory.Create(key, _services);
        _services.Preferences.Set("selected_page", key);
    }
    private async Task RefreshCountsAsync()
    {
        try
        {
            var school = await _services.Store.LoadAsync(_lifetime.Token);
            _schoolName.Text = string.IsNullOrWhiteSpace(school["school_name"]?.ToString()) ? "School Schedule AI" : school["school_name"]!.ToString();
            var teachers = school["teachers"]?.AsArray().Count ?? 0;
            var sections = school["sections"]?.AsArray().Count ?? 0;
            if (school["school_type"]?.ToString() == "gel")
                sections = ViewModels.Pages.ScheduleData.Objects(school["sections"]).Count(row => !ViewModels.Pages.ScheduleData.B(row, "is_teaching_group"));
            _counts.Text = $"{teachers} καθηγητές · {sections} τμήματα";
            _teacherCount.Text = $"Καθηγητές:  {teachers}";
            _sectionCount.Text = $"Τμήματα:  {sections}";
        }
        catch (OperationCanceledException) { }
        catch (Exception ex) { _counts.Text = ex.Message; }
    }
    private async void RefreshRequested(object? sender, EventArgs e)
    {
        await Dispatcher.UIThread.InvokeAsync(async () => { await RefreshCountsAsync(); });
    }
    private void PreferencesChanged(object? sender, EventArgs e) => Dispatcher.UIThread.Post(() => { ApplyAppearance(); ApplyNavigationVisibility(); RefreshThemeSegments(); });

    private async void ShowUpdateStatus()
    {
        try { await _services.Dialogs.InfoAsync("Ενημερώσεις Windows", RuntimeSettingsTools.UpdateStatus); }
        catch (Exception ex) { Diagnostics.Write("Updates", ex.Message); }
    }

    private void ToggleNavigation() => _services.Preferences.Set("navigation_visible", !_services.Preferences.Get("navigation_visible", true));

    private void ApplyNavigationVisibility()
    {
        var visible = _services.Preferences.Get("navigation_visible", true);
        if (_sidebarControl is null || _sidebarSplitter is null || _sidebarControl.IsVisible == visible) return;
        if (!visible) _sidebarWidth = Math.Clamp(_shell.ColumnDefinitions[0].ActualWidth, 292, 380);
        _sidebarControl.IsVisible = _sidebarSplitter.IsVisible = visible;
        _shell.ColumnDefinitions[0].Width = new GridLength(visible ? _sidebarWidth : 0);
        _shell.ColumnDefinitions[1].Width = new GridLength(visible ? 1 : 0);
    }
    private void ApplyAppearance()
    {
        if (Application.Current is not { } app) return;
        app.RequestedThemeVariant = _services.Preferences.Get("theme", "system") switch
        { "light" => ThemeVariant.Light, "dark" => ThemeVariant.Dark, _ => ThemeVariant.Default };
        var opaque = _services.Preferences.Get("reduce_transparency", false) || WindowsAppearance.RequiresOpaque();
        TransparencyLevelHint = opaque ? [WindowTransparencyLevel.None] : [WindowTransparencyLevel.AcrylicBlur, WindowTransparencyLevel.Blur];
        var dark = ActualThemeVariant == ThemeVariant.Dark;
        _backdrop.Background = opaque ? new SolidColorBrush(Color.Parse(dark ? "#171B23" : "#F6F8FA")) : Brushes.Transparent;
        _backdrop.Child = opaque ? null : new ExperimentalAcrylicBorder
        {
            Material = new ExperimentalAcrylicMaterial
            { BackgroundSource = AcrylicBackgroundSource.Digger, TintColor = Color.Parse(dark ? "#1A1D24" : "#F7F9FC"), TintOpacity = 0.10, MaterialOpacity = 0.58 }
        };
    }
    private void HandleKey(object? sender, KeyEventArgs e)
    {
        if (!e.KeyModifiers.HasFlag(KeyModifiers.Control)) return;
        if (e.Key == Key.R) { Navigate(_selected); e.Handled = true; }
        if (e.Key == Key.J) { _assistant?.Toggle(); e.Handled = true; }
        if (e.Key == Key.B) { ToggleNavigation(); e.Handled = true; }
        if (e.Key == Key.OemComma) { Navigate("settings"); e.Handled = true; }
    }
}
