using Avalonia.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class ExternalSchoolDialog
{
    private JsonArray? _originalCommitments;
    private JsonObject? _originalSchool;
    private bool _detailsOnly, _addingToGroup;
    private string _loadedSchoolId = "new";

    private void ClearGroup()
    {
        _originalCommitments = null; _originalSchool = null; _detailsOnly = _addingToGroup = false;
        _groupNotice.Text = ""; _groupRows.Children.Clear(); _periodEditor.IsVisible = true;
        _savePlan.Content = "Αποθήκευση σχολείου και ωρών";
    }

    private async Task ChangeSchool()
    {
        var requested = Id(_schools);
        _loading = true; Select(_schools, _loadedSchoolId); _loading = false;
        if (!await DiscardDraft()) return;
        LoadSchoolWeek(requested);
    }

    private void LoadSchoolWeek(string schoolId)
    {
        ResetEntry(); _loading = true; Select(_schools, schoolId); LoadSchoolFields();
        _loadedSchoolId = Id(_schools);
        var entries = ExternalSchoolDisplay.Commitments(_school, _teacherId).Where(c => ScheduleData.S(c, "school_id") == schoolId).ToArray();
        if (entries.Length > 0)
        {
            _originalCommitments = new JsonArray(entries.Select(c => (JsonNode?)c.DeepClone()).ToArray());
            _detailsOnly = entries.Any(c => ScheduleData.B(c, "all_day") || (c.ContainsKey("teaching_hours_known") && !ScheduleData.B(c, "teaching_hours_known")) || ExternalSchoolDisplay.Periods(c["excluded_periods"]).Length > 0 || ScheduleData.S(c, "subject_name").Length > 0 || ScheduleData.S(c, "section_name").Length > 0 || !_days.ContainsKey(ScheduleData.S(c, "day")) || ExternalSchoolDisplay.Periods(c["periods"]).Any(p => !_slots.ContainsKey((ScheduleData.S(c, "day"), p))));
            _periodEditor.IsVisible = !_detailsOnly;
            _savePlan.Content = _detailsOnly ? "Αποθήκευση στοιχείων σχολείου" : "Αποθήκευση αλλαγών σχολείου και ωρών";
            _groupNotice.Text = _detailsOnly
                ? "Οι ώρες και τα στοιχεία κάθε δήλωσης διατηρούνται. Ενημέρωσε το σχολείο ή επίλεξε «Διόρθωση δήλωσης» για συγκεκριμένες ώρες."
                : "Υπάρχουσες ώρες — άλλαξέ τες ή συμπλήρωσε το σχολείο. Η αποθήκευση ενημερώνει αυτές τις δηλώσεις χωρίς να τις προσθέτει δεύτερη φορά.";
            if (!_detailsOnly)
                foreach (var entry in entries)
                {
                    var day = ScheduleData.S(entry, "day");
                    if (_days.TryGetValue(day, out var check)) check.IsChecked = true;
                    foreach (var period in ExternalSchoolDisplay.Periods(entry["periods"]))
                        if (_slots.TryGetValue((day, period), out var slot)) slot.IsChecked = true;
                }
            else
            {
                foreach (var entry in entries)
                {
                    var saved = entry;
                    var title = ScheduleData.DayLabel(ScheduleData.S(entry, "day")) + " · " + (ScheduleData.B(entry, "all_day") ? "Ολόκληρη ημέρα" : Format(entry["periods"]));
                    _groupRows.Children.Add(NativeLayout.Row(Ui.Secondary(title), Ui.Button("Διόρθωση δήλωσης", async () => { if (await DiscardDraft()) EditEntry(saved); })));
                }
                _groupRows.Children.Add(Ui.Button("Προσθήκη ωρών σε αυτό το σχολείο", () =>
                {
                    _detailsOnly = false; _addingToGroup = true; _periodEditor.IsVisible = true;
                    _savePlan.Content = "Αποθήκευση σχολείου και νέων ωρών";
                    _groupNotice.Text = "Οι αποθηκευμένες δηλώσεις διατηρούνται. Επίλεξε μόνο τις επιπλέον ώρες που θέλεις να προσθέσεις.";
                    RefreshPlanPreview(); return Task.CompletedTask;
                }));
            }
        }
        _loading = false; _draftBaseline = Snapshot(); RefreshPlanPreview();
    }

    private JsonObject BuildWeeklyPlan()
    {
        var school = BuildSchool();
        var commitments = new JsonArray();
        if (_detailsOnly || _addingToGroup)
            foreach (var entry in _originalCommitments!) commitments.Add(entry!.DeepClone());
        if (!_detailsOnly)
        {
            var selected = _slots.Where(pair => pair.Value.IsChecked == true && _days[pair.Key.Day].IsChecked == true).Select(pair => pair.Key).ToHashSet();
            foreach (var day in _days.Where(pair => pair.Value.IsChecked == true).Select(pair => pair.Key))
                if (!selected.Any(slot => slot.Day == day)) throw new InvalidOperationException("Επίλεξε τις ώρες διδασκαλίας για " + ScheduleData.DayLabel(day) + ".");
            if (!_addingToGroup)
                foreach (var original in _originalCommitments!.OfType<JsonObject>())
                {
                    var day = ScheduleData.S(original, "day");
                    var periods = ExternalSchoolDisplay.Periods(original["periods"]).Where(p => selected.Remove((day, p))).ToArray();
                    if (periods.Length == 0) continue;
                    var updated = original.DeepClone().AsObject();
                    // Keep optional fields absent on imported rows when only the school changes.
                    if (_subjectName.Text?.Trim() is { Length: > 0 } subject) updated["subject_name"] = subject;
                    if (_sectionName.Text?.Trim() is { Length: > 0 } section) updated["section_name"] = section;
                    updated["periods"] = new JsonArray(periods.Select(p => (JsonNode?)JsonValue.Create(p)).ToArray());
                    commitments.Add(updated);
                }
            foreach (var day in selected.GroupBy(slot => slot.Day))
                commitments.Add(new JsonObject { ["id"] = "EXT_" + Guid.NewGuid().ToString("N")[..12], ["teacher_id"] = _teacherId,
                    ["school_id"] = school["id"]!.DeepClone(), ["day"] = day.Key, ["periods"] = new JsonArray(day.Select(slot => (JsonNode?)JsonValue.Create(slot.Period)).ToArray()),
                    ["all_day"] = false, ["teaching_hours_known"] = true, ["excluded_periods"] = new JsonArray(),
                    ["subject_name"] = _subjectName.Text?.Trim() ?? "", ["section_name"] = _sectionName.Text?.Trim() ?? "" });
        }
        if (commitments.Count == 0) throw new InvalidOperationException("Διατήρησε τουλάχιστον μία ώρα. Για πλήρη αφαίρεση χρησιμοποίησε «Αφαίρεση» στις αποθηκευμένες δηλώσεις.");
        var result = new JsonObject { ["school"] = school, ["commitments"] = commitments, ["original_commitments"] = _originalCommitments!.DeepClone(), ["replace_unavailability"] = _replace.IsChecked == true };
        if (_originalSchool is not null) result["original_school"] = _originalSchool.DeepClone();
        return result;
    }
}
