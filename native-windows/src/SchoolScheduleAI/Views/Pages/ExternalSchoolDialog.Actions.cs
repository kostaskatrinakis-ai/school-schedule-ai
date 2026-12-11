using Avalonia;
using Avalonia.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class ExternalSchoolDialog
{
    private Control BuildTarget()
    {
        var existing = ScheduleData.Objects(_school["teacher_workload_targets"]).FirstOrDefault(t => ScheduleData.S(t, "teacher_id") == _teacherId);
        var enabled = new CheckBox { Content = "Ημερήσιος στόχος συνολικής διδασκαλίας", IsChecked = existing is not null };
        var hours = new NumericUpDown { Minimum = 1, Maximum = 12, Value = ScheduleData.I(existing, "daily_hours", 4), Width = 100 };
        var strict = new ComboBox { ItemsSource = new[] { new EntityChoice("soft", "Προτίμηση"), new EntityChoice("hard", "Υποχρεωτικό") }, SelectedIndex = ScheduleData.B(existing, "hard") ? 1 : 0, MinWidth = 170 };
        var weight = new NumericUpDown { Minimum = 1, Maximum = 100, Value = ScheduleData.I(existing, "weight", 100), Width = 100 };
        string TargetSnapshot() => $"{enabled.IsChecked}/{hours.Value}/{strict.SelectedIndex}/{weight.Value}";
        var targetBaseline = TargetSnapshot();
        var savedEnabled = enabled.IsChecked; var savedHours = hours.Value; var savedStrict = strict.SelectedIndex; var savedWeight = weight.Value;
        _secondaryDirty.Add(() => TargetSnapshot() != targetBaseline);
        _resetSecondary.Add(() => { enabled.IsChecked = savedEnabled; hours.Value = savedHours; strict.SelectedIndex = savedStrict; weight.Value = savedWeight; });
        var options = NativeLayout.Row(hours, Ui.Secondary("ώρες / ημέρα"), strict, Ui.Secondary("Βάρος"), weight);
        void Update() { options.IsEnabled = enabled.IsChecked == true; weight.IsEnabled = Id(strict) == "soft"; }
        enabled.IsCheckedChanged += (_, _) => Update(); strict.SelectionChanged += (_, _) => Update(); Update();
        return Ui.Card("Συνολικό διδακτικό ωράριο εκπαιδευτικού", new StackPanel { Spacing = 10, Children = { enabled, options,
            Ui.Secondary("Προαιρετικός χειροκίνητος στόχος. Στα συστεγαζόμενα σχολεία η ισοκατανομή υπολογίζεται αυτόματα από τις γνωστές διδακτικές ώρες. Ο χειροκίνητος στόχος υπερισχύει."),
            Ui.Secondary("Συνυπολογίζει μόνο τις γνωστές ώρες διδασκαλίας στο σχολείο μας και στα άλλα σχολεία. Δεν αλλάζει τις ώρες των τοπικών αναθέσεων. Η μετακίνηση δεν είναι διδασκαλία."),
            Ui.Button("Αποθήκευση ημερήσιου στόχου", async () =>
            {
                var submittedEnabled = enabled.IsChecked; var submittedHours = hours.Value;
                var submittedStrict = strict.SelectedIndex; var submittedWeight = weight.Value;
                var submittedSnapshot = TargetSnapshot();
                await Mutate("set-teacher-workload-target", new() { ["target"] = new JsonObject { ["teacher_id"] = _teacherId,
                    ["daily_hours"] = submittedEnabled == true ? JsonValue.Create((int)(submittedHours ?? 4)) : null,
                    ["hard"] = Id(strict) == "hard", ["weight"] = (int)(submittedWeight ?? 100) } }, () =>
                {
                    savedEnabled = submittedEnabled; savedHours = submittedHours;
                    savedStrict = submittedStrict; savedWeight = submittedWeight; targetBaseline = submittedSnapshot;
                });
            }) } }, collapsible: true);
    }
    private async Task ShowTimetable()
    {
        var window = new Window { Title = "Ενιαίο πρόγραμμα · " + ScheduleData.Name(_school, "teachers", _teacherId), Width = 1040, Height = 700, WindowStartupLocation = WindowStartupLocation.CenterOwner };
        var layout = new Grid { Margin = new Thickness(18), RowDefinitions = new RowDefinitions("Auto,*,Auto"), RowSpacing = 12 };
        layout.Children.Add(Ui.Secondary("Τοπικά μαθήματα · Μάθημα σε άλλο σχολείο · Προστατευμένη μετακίνηση"));
        var timetable = new TimetableGrid(_school, _school["base_schedule"], "teacher", _teacherId); Grid.SetRow(timetable, 1); layout.Children.Add(timetable);
        var close = Ui.Button("Κλείσιμο", () => { window.Close(); return Task.CompletedTask; }); Grid.SetRow(close, 2); layout.Children.Add(close);
        window.Content = layout;
        await window.ShowFittedDialogAsync(_window);
    }
    private async Task SaveSchoolForImport()
    {
        if (_saving) return;
        if (_originalSchool?["details_known"]?.ToString() == "false" && ScheduleData.Objects(_school["external_teaching"]).Any(c => ScheduleData.S(c, "school_id") == Id(_schools)))
            throw new InvalidOperationException("Για να συμπληρώσεις το άγνωστο σχολείο των υπαρχουσών ωρών, χρησιμοποίησε την κύρια αποθήκευση σχολείου και ωρών.");
        var school = BuildSchool();
        await Mutate("save-external-school", new() { ["school"] = school }, () =>
        {
            PopulateSchools(); _loading = true; Select(_schools, ScheduleData.S(school, "id")); LoadSchoolFields(); _loadedSchoolId = Id(_schools); _loading = false;
            // Hours remain a draft; never mark them as saved by saving only a school.
            if (_editingId is null && !_days.Values.Any(c => c.IsChecked == true)) _draftBaseline = Snapshot();
            _status.Text = "Το σχολείο αποθηκεύτηκε. Μπορείς τώρα να εισαγάγεις πρόγραμμα. Τυχόν επιλεγμένες ώρες χρειάζονται ξεχωριστά «Αποθήκευση σχολείου και ωρών».";
        });
    }
    private async Task DeleteSelectedSchool()
    {
        var id = Id(_schools);
        if (id is "new" or "") throw new InvalidOperationException("Επίλεξε πρώτα ένα αποθηκευμένο σχολείο.");
        if (!await DiscardDraft() || !await new SchoolScheduleAI.Services.DialogService { Owner = _window }.ConfirmAsync("Διαγραφή σχολείου", "Να διαγραφεί το επιλεγμένο σχολείο; Πρέπει πρώτα να έχουν αφαιρεθεί όλες οι δηλώσεις διδασκαλίας που το χρησιμοποιούν.")) return;
        await Mutate("delete-external-school", new() { ["id"] = id }, ResetEntry);
    }
    private async Task Import()
    {
        var schoolId = Id(_schools);
        await new ExternalScheduleImportDialog(_services, _school, _teacherId, schoolId == "new" ? "" : schoolId).ShowAsync(_window);
        await Reload(); LoadSchoolWeek(schoolId);
    }
}
