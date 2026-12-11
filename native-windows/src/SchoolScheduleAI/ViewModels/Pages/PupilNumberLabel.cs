namespace SchoolScheduleAI.ViewModels.Pages;

internal static class PupilNumberLabel
{
    public static string Format(IEnumerable<int> numbers)
    {
        var ranges = new List<List<int>>();
        foreach (var number in numbers.Distinct().Order())
            if (ranges.Count > 0 && number == ranges[^1][^1] + 1) ranges[^1].Add(number);
            else ranges.Add([number]);
        return string.Join(", ", ranges.Select(r => r.Count == 1 ? r[0].ToString() : $"{r[0]}–{r[^1]}"));
    }
}
