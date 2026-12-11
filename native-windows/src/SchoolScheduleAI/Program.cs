using Avalonia;
using SchoolScheduleAI.Services;
namespace SchoolScheduleAI;
internal static class Program
{
    [STAThread]
    public static void Main(string[] args)
    {
        if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException("Windows edition");
        using var instance = new Mutex(true, @"Local\SchoolScheduleAI.Windows", out var first);
        if (!first) return;
        AppDomain.CurrentDomain.UnhandledException += (_, e) => Diagnostics.Write("Unhandled", e.ExceptionObject.ToString() ?? "Unknown error");
        TaskScheduler.UnobservedTaskException += (_, e) => { Diagnostics.Write("Task", e.Exception.ToString()); e.SetObserved(); };
        BuildAvaloniaApp().StartWithClassicDesktopLifetime(args);
    }
    public static AppBuilder BuildAvaloniaApp() => AppBuilder.Configure<App>().UsePlatformDetect().LogToTrace();
}
