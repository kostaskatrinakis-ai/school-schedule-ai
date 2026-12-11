using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class EmergencyPage
{
    private string? _loadedCandidateId;

    // A proposal created from chat must show its own day and absences in the form.
    private void SyncCandidateInputs(EntityChoice[] days)
    {
        if (_candidate?["emergency_plan"] is not JsonObject plan) { _loadedCandidateId = null; return; }
        var id = ScheduleData.S(plan, "id");
        if (_loadedCandidateId == id) return;
        _loadedCandidateId = id;
        _day.SelectedItem = days.FirstOrDefault(day => day.Id == ScheduleData.S(plan, "day"));
        void Copy(string key, HashSet<string> target)
        {
            target.Clear();
            foreach (var value in plan[key] as JsonArray ?? []) if (value is not null) target.Add(value.ToString());
        }
        Copy("absent_teacher_ids", _teachers);
        Copy("absent_section_ids", _sections);
        Copy("unavailable_room_ids", _rooms);
        _teacherPeriods.Clear();
        foreach (var pair in plan["absent_teacher_periods"] as JsonObject ?? new())
            _teacherPeriods[pair.Key] = (pair.Value as JsonArray ?? []).Select(value => (int)value!).ToHashSet();
        _allowDayExtension = ScheduleData.B(plan, "allow_day_extension");
        _workers = ScheduleData.I(plan, "solver_workers", 2);
        SelectEmergencyBudget(plan);
        _note.Text = (plan["feedback_history"] as JsonArray)?.LastOrDefault()?.ToString() ?? "";
    }
}
