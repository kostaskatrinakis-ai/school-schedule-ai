using Avalonia.Controls;
namespace SchoolScheduleAI;

public static class WindowSizing
{
    public static Task ShowFittedDialogAsync(this Window window, Window owner)
    {
        Fit(window, owner); return window.ShowDialog(owner);
    }
    public static Task<T> ShowFittedDialogAsync<T>(this Window window, Window owner)
    {
        Fit(window, owner); return window.ShowDialog<T>(owner);
    }
    private static void Fit(Window window, Window owner)
    {
        var screen = owner.Screens.ScreenFromWindow(owner) ?? owner.Screens.Primary;
        if (screen is null) return;
        var width = Math.Max(300, screen.WorkingArea.Width / screen.Scaling - 36);
        var height = Math.Max(260, screen.WorkingArea.Height / screen.Scaling - 60);
        window.MinWidth = Math.Min(window.MinWidth, width); window.MinHeight = Math.Min(window.MinHeight, height);
        window.MaxWidth = Math.Min(window.MaxWidth, width); window.MaxHeight = Math.Min(window.MaxHeight, height);
        if (!double.IsNaN(window.Width)) window.Width = Math.Min(window.Width, width);
        if (!double.IsNaN(window.Height)) window.Height = Math.Min(window.Height, height);
        window.WindowStartupLocation = WindowStartupLocation.CenterOwner;
    }
}
