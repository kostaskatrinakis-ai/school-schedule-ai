using System.Security.Cryptography;
namespace SchoolScheduleAI.Services;
public static class AppPaths
{
    public const string RuntimeFolderName = "runtime";
    public static string MainRoot => Environment.GetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR") is { Length: > 0 } directory
        ? Path.GetFullPath(Environment.ExpandEnvironmentVariables(directory))
        : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SchoolScheduleAI");
    public static string DataRoot => SchoolProfiles.DirectoryFor(MainRoot, SchoolProfiles.Current);
    public static string RuntimeRoot => Path.Combine(DataRoot, RuntimeFolderName);
    public static string BundledRuntime
    {
        get
        {
            var candidates = new List<string>
            {
                Path.Combine(AppContext.BaseDirectory, "runtime"),
                Path.Combine(AppContext.BaseDirectory, "runtime", "school-week-programm")
            };
            var folder = new DirectoryInfo(AppContext.BaseDirectory);
            while (folder is not null)
            {
                candidates.Add(Path.Combine(folder.FullName, "runtime"));
                candidates.Add(Path.Combine(folder.FullName, "native-windows", "runtime"));
                folder = folder.Parent;
            }
            return candidates.FirstOrDefault(path => File.Exists(Path.Combine(path, "scripts", "timetable_agent_control.py")))
                ?? candidates[0];
        }
    }
    public static string SchoolDataPath => Path.Combine(RuntimeRoot, "school_data.json");
    public static string AssistantHistoryPath => Path.Combine(RuntimeRoot, "assistant_history.json");
    public static string TelegramConversationsPath => Path.Combine(RuntimeRoot, "telegram_conversations.json");
    public static string ExportsRoot => Path.Combine(DataRoot, "exports");
    public static void EnsureRuntime()
    {
        if (!File.Exists(Path.Combine(BundledRuntime, "scripts", "timetable_agent_control.py"))) throw new DirectoryNotFoundException("Λείπει ο φάκελος runtime. Εκτελέστε το scripts/Prepare-Runtime.ps1 και δημιουργήστε το πακέτο Windows.");
        Directory.CreateDirectory(RuntimeRoot);
        foreach (var name in new[] { "src", "scripts", "agent_skills", ".python" })
        {
            var source = Path.Combine(BundledRuntime, name);
            if (Directory.Exists(source)) CopyTree(source, Path.Combine(RuntimeRoot, name));
        }
        foreach (var name in new[] { "agent.md", "requirements.txt", "requirements-release.lock", "requirements-windows.txt", "runtime-manifest.json" })
        {
            var source = Path.Combine(BundledRuntime, name);
            var destination = Path.Combine(RuntimeRoot, name);
            if (File.Exists(source))
                CopyChanged(source, destination);
        }
    }
    private static void CopyTree(string source, string destination)
    {
        Directory.CreateDirectory(destination);
        foreach (var file in Directory.EnumerateFiles(source)) CopyChanged(file, Path.Combine(destination, Path.GetFileName(file)));
        foreach (var folder in Directory.EnumerateDirectories(source))
        {
            if (Path.GetFileName(folder) == "__pycache__" || (File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0) continue;
            CopyTree(folder, Path.Combine(destination, Path.GetFileName(folder)));
        }
    }
    private static void CopyChanged(string source, string destination)
    {
        if (File.Exists(destination))
        {
            var original = new FileInfo(source); var existing = new FileInfo(destination);
            if (original.Length == existing.Length && original.LastWriteTimeUtc == existing.LastWriteTimeUtc) return;
            using var a = File.OpenRead(source); using var b = File.OpenRead(destination);
            if (SHA256.HashData(a).AsSpan().SequenceEqual(SHA256.HashData(b))) return;
        }
        var temporary = destination + "." + Guid.NewGuid().ToString("N") + ".tmp";
        File.Copy(source, temporary, true); File.Move(temporary, destination, true);
    }
}
