using System.Text.Json.Nodes;
using Avalonia.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private readonly ContentControl _teacherPickerHost = new();
    private readonly ContentControl _externalSchoolWorkspace = new();
    private readonly ContentControl _otherConstraintTools = new();
    private bool _teacherGridDirty, _otherGridDirty;
    private string _focusedConstraintTeacher = "";
    private Action<string>? _selectReportTeacher;

    private void RefreshConstraintTeacherWorkspace()
    {
        _teacherGridDirty = _otherGridDirty = false;
        var choices = ScheduleData.Choices(_school, "teachers");
        if (!choices.Any(c => c.Id == _focusedConstraintTeacher))
            _focusedConstraintTeacher = choices.FirstOrDefault(c => c.Id == _services.Session["availability_target"]?.ToString())?.Id ?? choices.FirstOrDefault()?.Id ?? "";
        var search = new TextBox { Watermark = "Αναζήτηση εκπαιδευτικού", MinWidth = 220 };
        var teacher = new ComboBox { ItemsSource = choices, MinWidth = 260, SelectedItem = choices.FirstOrDefault(c => c.Id == _focusedConstraintTeacher) };
        var loading = false;
        search.TextChanged += (_, _) =>
        {
            loading = true;
            teacher.ItemsSource = choices.Where(c => c.Name.Contains(search.Text ?? "", StringComparison.CurrentCultureIgnoreCase) || c.Id == _focusedConstraintTeacher).ToArray();
            teacher.SelectedItem = choices.FirstOrDefault(c => c.Id == _focusedConstraintTeacher); loading = false;
        };
        teacher.SelectionChanged += async (_, _) =>
        {
            if (loading || teacher.SelectedItem is not EntityChoice selected || selected.Id == _focusedConstraintTeacher) return;
            if (!await CanLeaveAsync()) { loading = true; teacher.SelectedItem = choices.FirstOrDefault(c => c.Id == _focusedConstraintTeacher); loading = false; return; }
            _focusedConstraintTeacher = selected.Id; _constraintEditor.Content = null; _recordDraftDirty = null; _hasAvailabilityChanges = false;
            RefreshConstraintTeacherWorkspace();
        };
        _teacherPickerHost.Content = choices.Length == 0 ? Ui.Secondary("Πρόσθεσε εκπαιδευτικούς για να δηλώσεις τη διαθεσιμότητα και τα άλλα σχολεία τους.") : NativeLayout.Row(search, teacher);
        _otherConstraintTools.Content = ConstraintTools.NativeAvailability(_services, () => _school, LoadAsync, text => _status.Text = text, dirty => { _otherGridDirty = dirty; _hasAvailabilityChanges = _teacherGridDirty || _otherGridDirty; }, editRule: id => { _ = OpenConstraintEditorAsync(id); }, initialScope: "subject", beforeSave: () => ConfirmWorkspaceGridSave(true), nonTeacherOnly: true);
        RenderTeacherContext();
    }

    private async Task<bool> ConfirmWorkspaceGridSave(bool other)
    {
        if ((other ? _teacherGridDirty : _otherGridDirty) && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένο άλλο πλέγμα", "Η αποθήκευση θα ανανεώσει τη σελίδα. Να απορριφθούν οι αλλαγές του άλλου πλέγματος;")) return false;
        return await ConfirmConstraintDraftDiscardAsync();
    }

    private void RenderTeacherContext()
    {
        _services.Session["availability_scope"] = "teacher"; _services.Session["availability_target"] = _focusedConstraintTeacher;
        _extraTools.Content = ConstraintTools.NativeAvailability(_services, () => _school, LoadAsync, text => _status.Text = text, dirty => { _teacherGridDirty = dirty; _hasAvailabilityChanges = _teacherGridDirty || _otherGridDirty; },
            id => { _ = OpenConstraintEditorAsync(id); }, initialScope: "teacher", initialTarget: _focusedConstraintTeacher, beforeSave: () => ConfirmWorkspaceGridSave(false),
            editGapRule: id => { _ = OpenTeacherGapEditorAsync(id); }, teacherOnly: true);
        _externalSchoolWorkspace.Content = BuildExternalSchoolWorkspace();
        _constraintScopeFilter.SelectedItem = _constraintScopeFilter.Items.OfType<EntityChoice>().FirstOrDefault(c => c.Id == "all");
        RefreshConstraintEntityFilter();
        _constraintEntityFilter.SelectedItem = _constraintEntityFilter.Items.OfType<EntityChoice>().FirstOrDefault(c => c.Id == "teacher:" + _focusedConstraintTeacher) ?? _constraintEntityFilter.Items[0];
        _selectReportTeacher?.Invoke(_focusedConstraintTeacher); RenderRows();
    }

    private Control BuildExternalSchoolWorkspace()
    {
        if (_focusedConstraintTeacher.Length == 0) return Ui.Secondary("Επίλεξε πρώτα εκπαιδευτικό.");
        var teacherId = _focusedConstraintTeacher;
        var body = new StackPanel { Spacing = 10 };
        async Task Open(string? commitmentId = null, string? schoolId = null)
        {
            if (!await CanLeaveAsync()) return;
            await new ExternalSchoolDialog(_services, _school, teacherId, commitmentId: commitmentId, schoolId: schoolId).ShowAsync(); await LoadAsync();
        }
        body.Children.Add(NativeLayout.Row(Ui.Button("Προσθήκη άλλου σχολείου / ωρών", () => Open()), Ui.Button("Επιπλέον χρόνος μετακίνησης", async () =>
        { if (!await CanLeaveAsync()) return; await new TeacherTravelDialog(_services, _school, teacherId).ShowAsync(); await LoadAsync(); })));
        var commitments = ExternalSchoolDisplay.Commitments(_school, teacherId);
        if (commitments.Length == 0) body.Children.Add(Ui.Secondary("Δεν έχει δηλωθεί διδασκαλία σε άλλο σχολείο για τον επιλεγμένο εκπαιδευτικό."));
        foreach (var group in commitments.GroupBy(record => Text(record["school_id"])))
        {
            var schoolId = group.Key;
            var site = ScheduleData.Objects(_school["external_schools"]).FirstOrDefault(s => Text(s["id"]) == schoolId);
            var campus = site is null || site["details_known"]?.ToString() == "false" ? "Δεν έχει δηλωθεί τοποθεσία — χρειάζεται συμπλήρωση" : Bool(site["co_located"]) ? "Ίδιο συγκρότημα · χωρίς αυτόματη μετακίνηση" : "Άλλη τοποθεσία · " + Text(site["travel_periods"]) + " ώρα/ες μετακίνησης πριν και μετά";
            var details = new StackPanel { Spacing = 8, Children = { Ui.Secondary(campus), Ui.Button("Σχολείο & ώρες", () => Open(schoolId: schoolId)) } };
            foreach (var record in group)
            {
                var entry = record;
                var hours = record["teaching_hours_known"]?.ToString() == "false" ? "Άγνωστες διδακτικές ώρες" : string.Join(", ", ExternalSchoolDisplay.TeachingPeriods(record).Select(p => p + "η"));
                details.Children.Add(NativeLayout.Row(Ui.Secondary(ScheduleData.DayLabel(Text(record["day"])) + " · " + (Bool(record["all_day"]) ? "Ολόκληρη ημέρα · " : "") + hours),
                    Ui.Button("Διόρθωση δήλωσης", () => Open(Text(entry["id"])) )));
            }
            body.Children.Add(new Expander { IsExpanded = true, Header = ExternalSchoolDisplay.SchoolName(_school, schoolId), Content = details });
        }
        var automatic = ExternalSchoolDisplay.Slots(_school, teacherId).Where(pair => pair.Value.Kind == "travel" && !pair.Value.Manual).Select(pair => pair.Key.Split(':')).Select(p => ScheduleData.DayLabel(p[0]) + " " + p[1] + "η").ToArray();
        body.Children.Add(Ui.Secondary("Αυτόματος προστατευμένος χρόνος: " + (automatic.Length == 0 ? "δεν προκύπτει" : string.Join(", ", automatic))));
        foreach (var travel in ExternalSchoolDisplay.Travel(_school, teacherId)) body.Children.Add(Ui.Secondary("Επιπλέον δηλωμένη μετακίνηση: " + ScheduleData.DayLabel(Text(travel["day"])) + " · " + string.Join(", ", ExternalSchoolDisplay.Periods(travel["periods"]).Select(p => p + "η"))));
        body.Children.Add(Ui.Secondary("Η μετακίνηση δεν μετρά ως διδασκαλία. Οι επιπλέον χειροκίνητες δηλώσεις δεν διαγράφονται όταν δύο σχολεία συστεγάζονται."));
        return body;
    }
}
