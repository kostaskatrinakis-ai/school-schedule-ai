namespace SchoolScheduleAI.ViewModels.Pages;

public static class SolverSearchSettings
{
    public static IReadOnlyList<EntityChoice> TimePresets { get; } = new EntityChoice[]
    {
        new("120", "2 λεπτά"),
        new("180", "3 λεπτά"),
        new("300", "5 λεπτά"),
        new("600", "10 λεπτά"),
        new("1200", "20 λεπτά"),
        new("3600", "60 λεπτά")
    };

    // Legacy plans can have arbitrary seconds values. Round up to a menu option
    // so reopening a plan never shortens its budget (within the supported limit).
    public static EntityChoice EmergencyBudgetChoice(double savedSeconds)
    {
        var seconds = double.IsFinite(savedSeconds) ? savedSeconds : 180;
        return TimePresets.FirstOrDefault(choice => int.Parse(choice.Id) >= seconds)
            ?? TimePresets[^1];
    }
}
