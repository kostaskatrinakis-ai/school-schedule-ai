using System.Diagnostics;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Services;

/// <summary>Keep the existing school at the original root. Additional profiles own
/// their entire runtime, drafts, history, backups, preferences and credentials.</summary>
internal static class SchoolProfiles
{
    private const string Prefix = "--school-profile=";
    public const string Main = "main";
    public static string Current { get; private set; } = Main;
    public static string Title(string id) => id switch
    {
        "gel" => "ΓΕΛ",
        "gymnasium" => "Γυμνάσιο",
        _ => "Βασικό προφίλ"
    };
    public static void Configure(string[] args)
    {
        var argument = args.FirstOrDefault(a => a.StartsWith(Prefix, StringComparison.Ordinal));
        Current = argument is null ? Main : argument[Prefix.Length..];
        if (Current is not (Main or "gymnasium" or "gel")) throw new ArgumentException("Άγνωστο προφίλ σχολείου.");
    }

    internal static string DirectoryFor(string root, string profile) => profile switch
    {
        Main => root,
        "gymnasium" or "gel" => Path.Combine(root, "SchoolProfiles", profile),
        _ => throw new ArgumentException("Άγνωστο προφίλ σχολείου.")
    };

    private static string MutexFor(string profile) => @"Local\SchoolScheduleAI.Windows" +
        (profile == Main ? "" : "." + profile);
    public static string MutexName => MutexFor(Current);

    public static void Open(string profile)
    {
        if (profile is not (Main or "gymnasium" or "gel") || profile == Current) return;
        if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException("Windows edition");
        if (EventWaitHandle.TryOpenExisting(MutexFor(profile) + ".Activate", out var signal))
        {
            using (signal) signal.Set();
            return;
        }
        var path = Environment.ProcessPath ?? throw new InvalidOperationException("Δεν βρέθηκε η εφαρμογή.");
        var start = new ProcessStartInfo(path) { UseShellExecute = false };
        if (Path.GetFileNameWithoutExtension(path).Equals("dotnet", StringComparison.OrdinalIgnoreCase))
            start.ArgumentList.Add(typeof(SchoolProfiles).Assembly.Location);
        start.ArgumentList.Add(Prefix + profile);
        using var process = Process.Start(start) ?? throw new InvalidOperationException("Δεν άνοιξε το προφίλ.");
    }

    public static async Task InitializeNewAsync(PythonEngine engine, JsonObject initialized, CancellationToken token)
    {
        if (Current == Main || initialized["saved"]?.GetValue<bool>() != true) return;
        var result = await engine.ControlAsync("school-type", new()
        {
            ["school_type"] = Current, ["expected_revision"] = initialized["revision"]?.DeepClone()
        }, token);
        if (result["status"]?.ToString() != "ok")
            throw new InvalidOperationException(result["message"]?.ToString() ?? "Δεν φορτώθηκαν τα μαθήματα του νέου προφίλ.");
    }
}
