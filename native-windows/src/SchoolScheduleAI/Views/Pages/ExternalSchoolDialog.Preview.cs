using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class ExternalSchoolDialog
{
    private void RefreshPlanPreview() => _planPreview.Text = PlanPreview();

    private string PlanPreview()
    {
        if (_detailsOnly) return "Οι αποθηκευμένες ημέρες, οι ώρες και οι εξαιρέσεις παραμένουν όπως είναι. " + (Id(_campus) == "same" ? "Ίδιο συγκρότημα: χωρίς αυτόματη μετακίνηση." : Id(_campus) == "other" ? $"Η μετακίνηση θα υπολογιστεί με {TravelPeriods()} περίοδο/ους πριν και μετά τις γνωστές ώρες διδασκαλίας." : "Επίλεξε τοποθεσία σχολείου.");
        var replacedIds = _addingToGroup ? new HashSet<string>() : (_originalCommitments?.OfType<System.Text.Json.Nodes.JsonObject>().Select(c => ScheduleData.S(c, "id")).ToHashSet() ?? []);
        var days = _days.Where(pair => pair.Value.IsChecked == true).Select(pair => pair.Key).ToArray();
        if (days.Length == 0) return "Επίλεξε ημέρες και ώρες για να δεις τι θα δεσμευτεί πριν από την αποθήκευση.";
        var allDay = Id(_duration) == "all";
        var known = _known.IsChecked == true;
        var frame = Enumerable.Range(1, ScheduleData.Periods(_school)).ToArray();
        var excluded = _excludedPeriods;
        static string Hours(IEnumerable<int> periods) => string.Join(", ", periods.Distinct().Order().Select(p => p + "η"));
        var lines = new List<string>();
        foreach (var day in days)
        {
            var teaching = known ? _slots.Where(pair => pair.Key.Day == day && pair.Value.IsChecked == true).Select(pair => pair.Key.Period).Except(excluded).ToArray() : [];
            var lessonText = known ? teaching.Length > 0 ? "διδασκαλία " + Hours(teaching) : "επίλεξε ώρες διδασκαλίας" : "άγνωστες ώρες διδασκαλίας — δεν προστίθενται υποθετικές ώρες";
            var prefix = ScheduleData.DayLabel(day) + ": " + (allDay ? "δέσμευση ολόκληρης ημέρας (" + Hours(frame.Except(excluded)) + "). " : "") + lessonText;
            if (excluded.Length > 0) lines.Add((allDay ? "Εξαιρούνται από τη δέσμευση ημέρας: " : "Εξαιρούνται από τη διδασκαλία: ") + Hours(excluded) + ".");
            var campus = Id(_campus);
            if (campus == "unknown") { lines.Add(prefix + ". Επίλεξε τοποθεσία για τον υπολογισμό μετακίνησης."); continue; }
            if (campus == "same") { lines.Add(prefix + ". Ίδιο συγκρότημα: χωρίς αυτόματη μετακίνηση."); continue; }
            var occupiedExternal = ExternalSchoolDisplay.Commitments(_school, _teacherId)
                .Where(c => ScheduleData.S(c, "day") == day && ScheduleData.S(c, "id") != _editingId && !replacedIds.Contains(ScheduleData.S(c, "id")))
                .SelectMany(c => (ScheduleData.B(c, "all_day") ? frame : ExternalSchoolDisplay.TeachingPeriods(c)).Except(ExternalSchoolDisplay.Periods(c["excluded_periods"])))
                .Concat(allDay ? frame.Except(excluded) : teaching).ToHashSet();
            var travel = teaching.SelectMany(p => Enumerable.Range(1, TravelPeriods()).SelectMany(offset => new[] { p - offset, p + offset }))
                .Where(p => frame.Contains(p) && !occupiedExternal.Contains(p)).Distinct().Order().ToArray();
            lines.Add(prefix + ". Μετακίνηση: " + (travel.Length > 0 ? Hours(travel) : "καμία επιπλέον ώρα μέσα στο σχολικό ωράριο") + ".");
            var reblocked = travel.Intersect(excluded).ToArray();
            if (reblocked.Length > 0) lines.Add("Προσοχή: οι εξαιρούμενες ώρες " + Hours(reblocked) + " δεσμεύονται ξανά για αυτόματη μετακίνηση.");
        }
        lines.Add("Η μετακίνηση προστατεύει χρόνο πριν και μετά από τη διδασκαλία στο άλλο σχολείο· δεν μετρά ως διδασκαλία. Οι επιπλέον χειροκίνητες μετακινήσεις παραμένουν.");
        return string.Join("\n", lines);
    }
}
