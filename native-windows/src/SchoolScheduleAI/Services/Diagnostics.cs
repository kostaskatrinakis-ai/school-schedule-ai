namespace SchoolScheduleAI.Services;

public static class Diagnostics
{
    private static readonly object Gate = new();
    public static void Write(string category, string message)
    {
        try
        {
            lock (Gate)
            {
                var folder = Path.Combine(AppPaths.DataRoot, "logs");
                Directory.CreateDirectory(folder);
                File.AppendAllText(Path.Combine(folder, DateTime.Today.ToString("yyyy-MM-dd") + ".log"),
                    $"{DateTimeOffset.Now:O} [{category}] {message}{Environment.NewLine}");
            }
        }
        catch (IOException) { System.Diagnostics.Trace.WriteLine(message); }
        catch (UnauthorizedAccessException) { System.Diagnostics.Trace.WriteLine(message); }
    }
}
