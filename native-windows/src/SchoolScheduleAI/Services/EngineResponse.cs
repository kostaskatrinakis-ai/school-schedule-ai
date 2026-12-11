using System.Text.Json;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Services;

public static class EngineResponse
{
    public const string UnexpectedReply = "Δεν ολοκληρώθηκε η ενέργεια, επειδή η υπηρεσία του προγράμματος δεν απάντησε σωστά. Κλείσε και άνοιξε ξανά την εφαρμογή. Αν το πρόβλημα συνεχιστεί, χρειάζεται έλεγχος της εγκατάστασης.";

    public static JsonObject Parse(string output, int exitCode)
    {
        JsonObject? result = TryObject(output);
        if (result is null)
            foreach (var line in output.Split('\n').Reverse())
                if (line.TrimStart().StartsWith('{') && TryObject(line) is { } parsed) { result = parsed; break; }
        if (result is null) throw new InvalidDataException(UnexpectedReply);
        if (exitCode != 0 && (result["status"]?.ToString() == "error" || result.Count == 0))
        {
            var explanation = result["errors"] is JsonArray errors
                ? string.Join("\n", errors.Select(x => x?.ToString())) : result["message"]?.ToString();
            throw new InvalidOperationException(UserMessage(explanation));
        }
        return result;
    }

    private static JsonObject? TryObject(string text)
    { try { return JsonNode.Parse(text) as JsonObject; } catch (JsonException) { return null; } }

    private static string UserMessage(string? explanation)
    {
        if (string.IsNullOrWhiteSpace(explanation) || explanation.Length > 2500) return UnexpectedReply;
        if (new[] { "usage:", "Traceback (", "argument command:", "File \"", "ModuleNotFoundError:", "SyntaxError:" }
            .Any(marker => explanation.Contains(marker, StringComparison.OrdinalIgnoreCase))) return UnexpectedReply;
        return explanation;
    }
}
