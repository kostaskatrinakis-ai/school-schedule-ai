using Avalonia.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Services;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class ExternalSchoolDialog
{
    private void PopulateSchools()
    {
        _loading = true;
        _schools.ItemsSource = new[] { new EntityChoice("new", "＋ Νέο σχολείο") }.Concat(ScheduleData.Objects(_school["external_schools"]).Select(s => new EntityChoice(ScheduleData.S(s, "id"), ScheduleData.S(s, "name")))).ToArray();
        _schools.SelectedIndex = 0; _loadedSchoolId = "new"; _loading = false; LoadSchoolFields();
    }
    private void LoadSchoolFields()
    {
        var current = ScheduleData.Objects(_school["external_schools"]).FirstOrDefault(s => ScheduleData.S(s, "id") == Id(_schools));
        _originalSchool = current?.DeepClone().AsObject();
        _schoolName.Text = ScheduleData.S(current, "name");
        Select(_campus, current is null || (current.ContainsKey("details_known") && !ScheduleData.B(current, "details_known")) ? "unknown" : ScheduleData.B(current, "co_located") ? "same" : "other");
        Select(_travel, Math.Clamp(ScheduleData.I(current, "travel_periods", 1), 1, 8).ToString());
        _schoolImpact.Text = current is not null && current["details_known"]?.ToString() == "false" ? "Συμπλήρωσε το πραγματικό σχολείο. Η ενημέρωση αφορά τις δηλώσεις του επιλεγμένου εκπαιδευτικού· οι άλλοι εκπαιδευτικοί διατηρούνται." : current is null ? "Το νέο σχολείο θα δημιουργηθεί μαζί με τις ώρες, σε μία αποθήκευση." : "Η αλλαγή ονόματος ή τοποθεσίας ισχύει για όλους τους εκπαιδευτικούς που χρησιμοποιούν αυτό το σχολείο. Οι επιπλέον χειροκίνητες μετακινήσεις διατηρούνται.";
    }
    private string Snapshot() => string.Join("|", Id(_schools), _schoolName.Text, _subjectName.Text, _sectionName.Text, Id(_campus), Id(_travel), Id(_duration), _known.IsChecked, _replace.IsChecked, _editingId, _detailsOnly, _addingToGroup,
        string.Join(",", _days.Where(p => p.Value.IsChecked == true).Select(p => p.Key)), string.Join(",", _slots.Where(p => p.Value.IsChecked == true).Select(p => p.Key)));
    private bool IsDirty() => (_draftBaseline.Length > 0 && Snapshot() != _draftBaseline) || _secondaryDirty.Any(check => check());
    private async Task<bool> DiscardDraft()
    {
        if (!IsDirty()) return true;
        if (!await new DialogService { Owner = _window }.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθούν οι αλλαγές σχολείου, τοποθεσίας, ωρών και ημερήσιου στόχου;")) return false;
        foreach (var reset in _resetSecondary) reset();
        return true;
    }
    private void ResetEntry()
    {
        _loading = true; ClearGroup(); _editingId = null; _editingOriginal = null; _excludedPeriods = []; _exclusions.Text = "";
        _duration.SelectedIndex = 0; _known.IsChecked = true; _replace.IsChecked = false;
        _subjectName.Text = ""; _sectionName.Text = "";
        foreach (var c in _days.Values.Concat(_slots.Values)) c.IsChecked = false;
        _loading = false; PopulateSchools(); _draftBaseline = Snapshot(); RefreshPlanPreview();
    }
    private void EditEntry(JsonObject entry)
    {
        ResetEntry(); _loading = true; _editingId = ScheduleData.S(entry, "id"); _editingOriginal = (JsonObject)entry.DeepClone();
        _subjectName.Text = ScheduleData.S(entry, "subject_name"); _sectionName.Text = ScheduleData.S(entry, "section_name");
        Select(_schools, ScheduleData.S(entry, "school_id")); LoadSchoolFields();
        var day = ScheduleData.S(entry, "day"); if (_days.TryGetValue(day, out var check)) check.IsChecked = true;
        _duration.SelectedIndex = ScheduleData.B(entry, "all_day") ? 1 : 0;
        _known.IsChecked = !entry.ContainsKey("teaching_hours_known") || ScheduleData.B(entry, "teaching_hours_known");
        _excludedPeriods = ExternalSchoolDisplay.Periods(entry["excluded_periods"]);
        _exclusions.Text = _excludedPeriods.Length == 0 ? "" : "Εξαιρέσεις διαθεσιμότητας που διατηρούνται: " + string.Join(", ", _excludedPeriods.Select(p => p + "η"));
        foreach (var pair in _slots) pair.Value.IsChecked = pair.Key.Day == day && ExternalSchoolDisplay.Periods(entry["periods"]).Contains(pair.Key.Period);
        _loadedSchoolId = Id(_schools); _loading = false; _draftBaseline = Snapshot(); RefreshPlanPreview(); _schools.BringIntoView();
    }
    private JsonObject BuildSchool()
    {
        if (string.IsNullOrWhiteSpace(_schoolName.Text)) throw new InvalidOperationException("Συμπλήρωσε το όνομα του άλλου σχολείου.");
        if (Id(_campus) is not ("same" or "other")) throw new InvalidOperationException("Επίλεξε αν το άλλο σχολείο βρίσκεται στο ίδιο συγκρότημα ή σε άλλη τοποθεσία.");
        var existing = ScheduleData.Objects(_school["external_schools"]).FirstOrDefault(s => ScheduleData.S(s, "id") == Id(_schools));
        var school = existing?.DeepClone().AsObject() ?? new JsonObject { ["id"] = "SCH_" + Guid.NewGuid().ToString("N")[..12] };
        school["name"] = _schoolName.Text.Trim(); school["co_located"] = Id(_campus) == "same"; school["travel_periods"] = Id(_campus) == "same" ? 0 : TravelPeriods(); school["details_known"] = true;
        return school;
    }
    private JsonObject BuildPlan()
    {
        if (string.IsNullOrWhiteSpace(_schoolName.Text)) throw new InvalidOperationException("Συμπλήρωσε το όνομα του άλλου σχολείου.");
        if (Id(_campus) is not ("same" or "other")) throw new InvalidOperationException("Επίλεξε αν το άλλο σχολείο βρίσκεται στο ίδιο συγκρότημα ή σε άλλη τοποθεσία.");
        if (_originalCommitments is not null && (_detailsOnly || Id(_duration) == "periods")) return BuildWeeklyPlan();
        var days = _days.Where(p => p.Value.IsChecked == true).Select(p => p.Key).ToArray();
        if (days.Length == 0) throw new InvalidOperationException("Επίλεξε τουλάχιστον μία ημέρα και τις ώρες της.");
        if (_editingId is not null && days.Length != 1) throw new InvalidOperationException("Η επεξεργασία αφορά μία αποθηκευμένη ημέρα. Για επιπλέον ημέρες επίλεξε Νέα καταχώριση.");
        var school = BuildSchool();
        var commitments = new JsonArray();
        foreach (var day in days)
        {
            var periods = _known.IsChecked == true ? _slots.Where(p => p.Key.Day == day && p.Value.IsChecked == true).Select(p => p.Key.Period).ToArray() : [];
            if (_known.IsChecked == true && periods.Length == 0) throw new InvalidOperationException("Επίλεξε τις ώρες διδασκαλίας για " + ScheduleData.DayLabel(day) + ".");
            var record = _editingOriginal?.DeepClone().AsObject() ?? (!_addingToGroup ? _originalCommitments?.OfType<JsonObject>().FirstOrDefault(c => ScheduleData.S(c, "day") == day)?.DeepClone().AsObject() : null) ?? new JsonObject();
            record["id"] = _editingId ?? (ScheduleData.S(record, "id") is { Length: > 0 } existingId ? existingId : "EXT_" + Guid.NewGuid().ToString("N")[..12]); record["teacher_id"] = _teacherId; record["school_id"] = school["id"]!.DeepClone(); record["day"] = day;
            record["periods"] = new JsonArray(periods.Select(p => (JsonNode?)JsonValue.Create(p)).ToArray()); record["all_day"] = Id(_duration) == "all"; record["teaching_hours_known"] = _known.IsChecked == true;
            record["excluded_periods"] = new JsonArray(_excludedPeriods.Select(p => (JsonNode?)JsonValue.Create(p)).ToArray());
            record["subject_name"] = _subjectName.Text?.Trim() ?? ""; record["section_name"] = _sectionName.Text?.Trim() ?? "";
            commitments.Add(record);
        }
        if (_addingToGroup && _originalCommitments is not null)
            foreach (var original in _originalCommitments) commitments.Add(original!.DeepClone());
        var plan = new JsonObject { ["school"] = school, ["commitments"] = commitments, ["replace_unavailability"] = _replace.IsChecked == true };
        if (_originalCommitments is not null) plan["original_commitments"] = _originalCommitments.DeepClone();
        if (_originalSchool is not null) plan["original_school"] = _originalSchool.DeepClone();
        return plan;
    }
    private async Task SaveCommitment()
    {
        if (_saving) return;
        var payload = BuildPlan();
        await Mutate("save-external-teaching-plan", payload, () =>
        {
            var firstSavedId = ScheduleData.S(payload["commitments"]?[0] as JsonObject, "id");
            var saved = ExternalSchoolDisplay.Commitments(_school, _teacherId).FirstOrDefault(c => ScheduleData.S(c, "id") == firstSavedId);
            if (saved is not null) LoadSchoolWeek(ScheduleData.S(saved, "school_id")); else ResetEntry();
        });
    }
    private int TravelPeriods() => int.TryParse(Id(_travel), out var periods) && periods is >= 1 and <= 8
        ? periods : throw new InvalidOperationException("Επίλεξε τον χρόνο μετακίνησης σε ολόκληρες διδακτικές περιόδους.");
}
