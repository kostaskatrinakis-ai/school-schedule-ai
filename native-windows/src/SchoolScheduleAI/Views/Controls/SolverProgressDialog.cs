using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Styling;
using Avalonia.Threading;
using SchoolScheduleAI.Services;

namespace SchoolScheduleAI.Views.Controls;

/// <summary>A modal progress window for a single engine operation, including calls from the assistant.</summary>
public sealed class SolverProgressDialog : Window
{
    private readonly SolverOperation _operation;
    private readonly DispatcherTimer _timer = new() { Interval = TimeSpan.FromSeconds(1) };
    private readonly TextBlock _activity = new() { TextWrapping = TextWrapping.Wrap, TextAlignment = TextAlignment.Center };
    private readonly TextBlock _elapsed = new() { FontSize = 16, TextAlignment = TextAlignment.Center };
    private readonly TextBlock _budget = new() { TextAlignment = TextAlignment.Center, Classes = { "secondary" } };
    private readonly Button _cancel = new() { Content = "Ακύρωση", MinWidth = 132, MinHeight = 40, HorizontalAlignment = HorizontalAlignment.Center };
    private bool _allowClose;
    private bool _closed;

    public SolverProgressDialog(SolverOperation operation, bool opaque, Window owner)
    {
        _operation = operation;
        Title = operation.Title;
        Width = 580;
        MaxWidth = 650;
        SizeToContent = SizeToContent.Height;
        CanResize = false;
        ShowInTaskbar = false;
        SystemDecorations = SystemDecorations.None;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        Background = Brushes.Transparent;
        Icon = owner.Icon;
        RequestedThemeVariant = owner.ActualThemeVariant;
        TransparencyLevelHint = opaque ? [WindowTransparencyLevel.None]
            : [WindowTransparencyLevel.AcrylicBlur, WindowTransparencyLevel.Blur];
        var panel = new StackPanel
        {
            Spacing = 20,
            Children =
            {
                new ProgressBar { IsIndeterminate = true, Width = 220, Height = 5, HorizontalAlignment = HorizontalAlignment.Center },
                new TextBlock { Text = operation.Title, FontSize = 22, FontWeight = FontWeight.SemiBold,
                    TextWrapping = TextWrapping.Wrap, TextAlignment = TextAlignment.Center },
                _activity,
                new StackPanel { Spacing = 7, Children = { _elapsed, _budget } },
                new TextBlock { Text = "Η αναζήτηση μπορεί να συνεχιστεί για βελτίωση αφού βρεθεί έγκυρη λύση. Η πρόταση εμφανίζεται στο τέλος.",
                    TextWrapping = TextWrapping.Wrap, TextAlignment = TextAlignment.Center, Classes = { "secondary" } },
                _cancel
            }
        };
        var surface = new Border { CornerRadius = new CornerRadius(24), Padding = new Thickness(32),
            BorderThickness = new Thickness(1), Child = panel };
        surface.Bind(Border.BackgroundProperty, this.GetResourceObservable(opaque ? "OpaqueCanvasBrush" : "GlassPanelBrush"));
        surface.Bind(Border.BorderBrushProperty, this.GetResourceObservable("GlassBorderBrush"));
        var layers = new Grid { ClipToBounds = true };
        if (!opaque)
        {
            var dark = ActualThemeVariant == ThemeVariant.Dark;
            layers.Children.Add(new ExperimentalAcrylicBorder
            {
                CornerRadius = new CornerRadius(24),
                Material = new ExperimentalAcrylicMaterial { BackgroundSource = AcrylicBackgroundSource.Digger,
                    TintColor = Color.Parse(dark ? "#1A1D24" : "#F7F9FC"), TintOpacity = 0.10, MaterialOpacity = 0.58 }
            });
        }
        layers.Children.Add(surface);
        Content = layers;
        Avalonia.Automation.AutomationProperties.SetName(this, operation.Title);
        Avalonia.Automation.AutomationProperties.SetName(_cancel, "Ακύρωση αναζήτησης προγράμματος");
        _cancel.Click += (_, _) => _operation.RequestCancellation();
        KeyDown += (_, e) => { if (e.Key == Key.Escape) { _operation.RequestCancellation(); e.Handled = true; } };
        Closing += (_, e) =>
        {
            if (_allowClose || _operation.Snapshot().IsCompleted) return;
            _operation.RequestCancellation();
            e.Cancel = e.CloseReason is not (WindowCloseReason.OwnerWindowClosing or
                WindowCloseReason.ApplicationShutdown or WindowCloseReason.OSShutdown);
        };
        Opened += (_, _) => { _timer.Start(); Update(); if (IsVisible) _cancel.Focus(); };
        Closed += (_, _) => { _closed = true; _timer.Stop(); _operation.Changed -= OperationChanged; owner.Closed -= OwnerClosed; };
        owner.Closed += OwnerClosed;
        _timer.Tick += (_, _) => Update();
        _operation.Changed += OperationChanged;
        Update();
    }

    private void OperationChanged(object? sender, EventArgs e)
    {
        // Close before the caller opens its result/error dialog; that dialog must
        // never become a child of a progress window that is about to disappear.
        if (Dispatcher.UIThread.CheckAccess()) Update();
        else Dispatcher.UIThread.Post(Update, DispatcherPriority.Send);
    }

    private void OwnerClosed(object? sender, EventArgs e)
    {
        _operation.RequestCancellation();
        _allowClose = true;
        Close();
    }

    private void Update()
    {
        if (_closed) return;
        var value = _operation.Snapshot();
        if (value.IsCompleted) { _allowClose = true; if (IsVisible) Close(); return; }
        _activity.Text = value.IsCancelling ? "Ακύρωση της αναζήτησης… Περιμένετε να ολοκληρωθεί η διακοπή." : value.Activity;
        _elapsed.Text = $"Χρόνος εκτέλεσης: {Duration(value.Elapsed)}";
        _budget.Text = $"Επιλεγμένο όριο αναζήτησης: {Duration(TimeSpan.FromSeconds(value.BudgetSeconds))}";
        _cancel.IsEnabled = !value.IsCancelling;
        _cancel.Content = value.IsCancelling ? "Ακυρώνεται…" : "Ακύρωση";
    }

    private static string Duration(TimeSpan duration) => duration.TotalHours >= 1
        ? $"{(int)duration.TotalHours:00}:{duration.Minutes:00}:{duration.Seconds:00}"
        : $"{(int)duration.TotalMinutes:00}:{duration.Seconds:00}";
}
