using System.Text.Json;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Services;

public sealed class UserPreferences
{
    private readonly string _path = Path.Combine(AppPaths.DataRoot, "preferences.json");
    private readonly object _gate = new();
    private JsonObject _values = new();
    public event EventHandler? Changed;
    public UserPreferences()
    {
        if (!File.Exists(_path)) return;
        try { _values = JsonNode.Parse(File.ReadAllText(_path))?.AsObject() ?? new(); }
        catch (Exception ex) { Diagnostics.Write("Preferences", ex.Message); }
    }
    public T Get<T>(string key, T defaultValue)
    {
        lock (_gate)
        {
            try { return _values[key] is { } value ? value.Deserialize<T>() ?? defaultValue : defaultValue; }
            catch (JsonException) { return defaultValue; }
        }
    }
    public void Set<T>(string key, T value)
    {
        lock (_gate)
        {
            _values[key] = JsonSerializer.SerializeToNode(value);
            Directory.CreateDirectory(AppPaths.DataRoot);
            var temporary = _path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            File.WriteAllText(temporary, _values.ToJsonString(new() { WriteIndented = true }));
            File.Move(temporary, _path, true);
        }
        Changed?.Invoke(this, EventArgs.Empty);
    }
}
