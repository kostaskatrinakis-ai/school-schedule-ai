using System.Security.Cryptography;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Services;
public sealed class SchoolStore(PythonEngine engine)
{
    private const string RevisionKey = "_native_expected_revision";
    public async Task<JsonObject> LoadAsync(CancellationToken token = default)
    {
        var bytes = await File.ReadAllBytesAsync(Path.Combine(engine.RuntimeDirectory, "school_data.json"), token);
        var root = JsonNode.Parse(bytes)?.AsObject() ?? throw new InvalidDataException("Μη έγκυρο αρχείο σχολείου.");
        root[RevisionKey] = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
        return root;
    }
    public async Task SaveAsync(JsonObject school, CancellationToken token = default)
    {
        var copy = school.DeepClone().AsObject();
        var revision = copy[RevisionKey]?.ToString() ?? throw new InvalidOperationException("Φορτώστε ξανά τη φόρμα πριν αποθηκεύσετε.");
        copy.Remove(RevisionKey);
        var result = await engine.ControlAsync("commit-school-data", new() { ["school"] = copy, ["expected_revision"] = revision }, token);
        if (result["status"]?.ToString() == "error" || result["saved"]?.ToString().ToLowerInvariant() == "false")
            throw new InvalidOperationException(result["errors"]?.ToJsonString() ?? "Η αποθήκευση δεν ολοκληρώθηκε.");
        var fresh = await LoadAsync(token); school[RevisionKey] = fresh[RevisionKey]?.DeepClone();
    }
}
