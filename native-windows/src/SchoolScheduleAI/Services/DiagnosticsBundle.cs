using System.Text.Json;
using System.Text.Json.Nodes;
using System.Runtime.InteropServices;

namespace SchoolScheduleAI.Services;

public static class DiagnosticsBundle
{
    public static async Task ExportAsync(AppServices services, string output)
    {
        var status = await services.Engine.ControlAsync("status");
        var validation = await services.Engine.ControlAsync("validation-report");
        var files = new JsonObject();
        foreach (var name in new[] { "school_data.json", "app_data.sqlite3", "assistant_history.json", "telegram_conversations.json", "requirements-release.lock" })
        {
            var path = Path.Combine(services.RuntimeDirectory, name);
            var file = new FileInfo(path);
            files[name] = new JsonObject { ["path"] = path, ["exists"] = file.Exists,
                ["size_bytes"] = file.Exists ? file.Length : null };
        }
        var payload = new JsonObject
        {
            ["generated_at"] = DateTimeOffset.UtcNow.ToString("O"),
            ["application_version"] = typeof(AppServices).Assembly.GetName().Version?.ToString(),
            ["os"] = RuntimeInformation.OSDescription,
            ["architecture"] = RuntimeInformation.ProcessArchitecture.ToString(),
            ["runtime"] = new JsonObject { ["data_root"] = AppPaths.DataRoot, ["engine_root"] = services.RuntimeDirectory,
                ["dotnet"] = RuntimeInformation.FrameworkDescription, ["install_directory"] = AppContext.BaseDirectory },
            ["status"] = status, ["validation"] = validation, ["files"] = files
        };
        RemoveSecrets(payload);
        var temporary = output + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            await File.WriteAllTextAsync(temporary, payload.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
            File.Move(temporary, output, true);
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }

    private static void RemoveSecrets(JsonNode? node)
    {
        if (node is JsonObject obj)
            foreach (var key in obj.Select(x => x.Key).ToArray())
            {
                if (key.Contains("token", StringComparison.OrdinalIgnoreCase) || key.Contains("secret", StringComparison.OrdinalIgnoreCase)
                    || key.Contains("password", StringComparison.OrdinalIgnoreCase) || key.Contains("api_key", StringComparison.OrdinalIgnoreCase)) obj.Remove(key);
                else RemoveSecrets(obj[key]);
            }
        else if (node is JsonArray array) foreach (var child in array) RemoveSecrets(child);
    }
}
