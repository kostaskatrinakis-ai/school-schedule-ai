using System.Text.RegularExpressions;

namespace SchoolScheduleAI.Views.Assistant;

internal static partial class AssistantTextFormatter
{
    public static string NaturalReply(string text)
    {
        var normalized = text.Replace("\r\n", "\n").Replace('\r', '\n');
        var cleaned = CodeFenceRegex().Replace(normalized, "");
        cleaned = cleaned.Replace("```", "").Replace("`", "");
        cleaned = AsteriskRegex().Replace(cleaned, "");

        var lines = new List<string>();
        var previousWasBlank = false;
        foreach (var raw in cleaned.Split('\n'))
        {
            var line = raw.Trim();
            if (HorizontalRuleRegex().IsMatch(line))
                continue;

            line = HeadingQuoteRegex().Replace(line, "");
            line = BulletRegex().Replace(line, "");
            line = NumberedListRegex().Replace(line, "");
            line = EmDashRegex().Replace(line, ", ");
            line = HyphenSeparatorRegex().Replace(line, ", ");
            line = MultiSpaceRegex().Replace(line, " ").Trim();

            if (line.Length == 0)
            {
                if (!previousWasBlank && lines.Count > 0)
                    lines.Add("");
                previousWasBlank = true;
                continue;
            }

            lines.Add(line);
            previousWasBlank = false;
        }

        var result = string.Join("\n", lines).Trim();
        return result.Length == 0 ? text.Trim() : result;
    }

    [GeneratedRegex("```[A-Za-z0-9_-]*\\s*")]
    private static partial Regex CodeFenceRegex();

    [GeneratedRegex("\\*+")]
    private static partial Regex AsteriskRegex();

    [GeneratedRegex("^[-*_]{3,}$")]
    private static partial Regex HorizontalRuleRegex();

    [GeneratedRegex("^[#>]+\\s*")]
    private static partial Regex HeadingQuoteRegex();

    [GeneratedRegex("^[\\-•—–]\\s+")]
    private static partial Regex BulletRegex();

    [GeneratedRegex("^\\d+[\\.)]\\s+")]
    private static partial Regex NumberedListRegex();

    [GeneratedRegex("\\s+[—–]\\s+")]
    private static partial Regex EmDashRegex();

    [GeneratedRegex("\\s+-\\s+")]
    private static partial Regex HyphenSeparatorRegex();

    [GeneratedRegex("\\s{2,}")]
    private static partial Regex MultiSpaceRegex();
}
