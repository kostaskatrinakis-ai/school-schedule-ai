using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Layout;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
namespace SchoolScheduleAI.Views.Pages;

public sealed partial class ScheduleEditorDialog
{
    private readonly ComboBox _overallAxis = new() { ItemsSource = new[] { "Εκπαιδευτικοί", "Τμήματα" }, SelectedIndex = 0, MinWidth = 170 };
    private readonly ContentControl _selectionBar = new();
    private readonly TextBlock _changeStatus = Ui.Secondary("");
    private Button _undoButton = null!, _redoButton = null!, _saveButton = null!, _previousDay = null!, _nextDay = null!;
    private Lesson? _selectedLesson;
    private Control Build()
    {
        _undoButton = Button("Αναίρεση", Undo); _redoButton = Button("Επανάληψη", Redo); _saveButton = Button("Αποθήκευση", Save); _saveButton.Classes.Add("primary");
        var actions = NativeLayout.Row(_undoButton, _redoButton, Button("Ακύρωση", Discard), Button("Excel", Export), _saveButton, Button("Διακοπή", () => { _job?.Cancel(); return Task.CompletedTask; }));
        _previousDay = Button("‹", () => { if (_day.SelectedIndex > 0) _day.SelectedIndex--; return Task.CompletedTask; });
        _nextDay = Button("›", () => { if (_day.SelectedIndex < _day.ItemCount - 1) _day.SelectedIndex++; return Task.CompletedTask; });
        Avalonia.Automation.AutomationProperties.SetName(_previousDay, "Προηγούμενη ημέρα"); Avalonia.Automation.AutomationProperties.SetName(_nextDay, "Επόμενη ημέρα");
        _search.Watermark = "Αναζήτηση μαθήματος, τμήματος, εκπαιδευτικού ή αίθουσας";
        var toolbar = Ui.Card("Επεξεργασία προγράμματος", new StackPanel { Spacing = 8, Children = { Ui.Secondary(_planId is null ? "Κανονικό εβδομαδιαίο πρόγραμμα" : "Έκτακτο πρόγραμμα"), actions, NativeLayout.Row(_scope, _previousDay, _day, _nextDay, _changeStatus) } });
        var filters = new StackPanel { Spacing = 8, Children = {
            NativeLayout.Row(_view, _overallAxis, _entity, _compact),
            NativeLayout.Row(_search, Button("Καθαρισμός αναζήτησης", () => { _search.Text = ""; return Task.CompletedTask; })) } };
        Avalonia.Automation.AutomationProperties.SetName(_view, "Προβολή επεξεργαστή"); Avalonia.Automation.AutomationProperties.SetAutomationId(_view, "editor-view");
        Avalonia.Automation.AutomationProperties.SetName(_entity, "Τμήμα ή εκπαιδευτικός"); Avalonia.Automation.AutomationProperties.SetAutomationId(_entity, "editor-entity");
        Avalonia.Automation.AutomationProperties.SetAutomationId(_automatic, "editor-auto-adjust");
        _overallAxis.SelectionChanged += (_, _) => UpdateEntities();
        var locks = new WrapPanel();
        foreach (var teacher in ScheduleData.Choices(_source, "teachers")) { var check = new CheckBox { Content = teacher.Name, IsChecked = _locked.Contains(teacher.Id), Margin = new Thickness(0, 0, 12, 5) }; check.IsCheckedChanged += (_, _) => { if (check.IsChecked == true) _locked.Add(teacher.Id); else _locked.Remove(teacher.Id); }; locks.Children.Add(check); }
        var options = new StackPanel { Spacing = 8, Children = { NativeLayout.Row(_automatic, _lockMode, Button("Βελτιστοποίηση ολόκληρης εβδομάδας", Optimize)), new Expander { Header = "Κλείδωμα εκπαιδευτικών", Content = locks }, _status } };
        var header = new StackPanel { Spacing = 10, Children = { toolbar, filters, options, _selectionBar } };
        var layout = new Grid { Margin = new Thickness(12), RowDefinitions = new RowDefinitions("Auto,*,Auto"), RowSpacing = 8 };
        layout.Children.Add(new ScrollViewer { Content = header, MaxHeight = 310 });
        Put(layout, new ScrollViewer { Content = _grid, HorizontalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto }, 1);
        Put(layout, new Expander { Header = "Ώρες εκτός πλέγματος", Content = new ScrollViewer { Content = _unplaced, MaxHeight = 150 } }, 2);
        _window.KeyDown += async (_, e) =>
        {
            if (!e.KeyModifiers.HasFlag(KeyModifiers.Control)) return;
            try { if (e.Key == Key.Z) { if (e.KeyModifiers.HasFlag(KeyModifiers.Shift)) await Redo(); else await Undo(); } else if (e.Key == Key.S) await Save(); else if (e.Key == Key.E && e.KeyModifiers.HasFlag(KeyModifiers.Shift)) await Export(); else if (e.Key == Key.M && _selectedLesson is Lesson lesson) await Edit(lesson); else return; e.Handled = true; }
            catch (Exception ex) { _status.Text = ex.Message; await _services.Dialogs.ErrorAsync(ex.Message); }
        };
        return layout;
    }
    private void SelectLesson(Lesson? lesson)
    {
        _selectedLesson = lesson; _selectionBar.IsVisible = lesson is not null;
        if (lesson is null) { _selectionBar.Content = null; return; }
        _selectionBar.Content = NativeLayout.Row(Ui.Secondary(ScheduleData.Name(_source, "subjects", lesson.SubjectId) + " · " + ScheduleData.Name(_source, "sections", lesson.SectionId) + " · " + ScheduleData.DayLabel(lesson.Day) + $" {lesson.Period}η"), Button("Μετακίνηση με πληκτρολόγιο", () => Edit(lesson)), Button("Καθαρισμός επιλογής", () => { SelectLesson(null); return Task.CompletedTask; }));
    }
    private async Task SafeMove(Lesson lesson, string day, int period)
    {
        try
        {
            if (_job is not null || lesson.Day == day && lesson.Period == period) return;
            var occupants = ScheduleData.Lessons(_schedule).Count(l => l.Day == day && l.Period == period && (l.TeacherId == lesson.TeacherId || l.SectionId == lesson.SectionId));
            var message = ScheduleData.Name(_source, "subjects", lesson.SubjectId) + " → " + ScheduleData.DayLabel(day) + $" {period}η ώρα.\n" + (occupants > 0 ? "Η θέση έχει διδασκαλία· θα ελεγχθεί η δυνατότητα ανταλλαγής.\n" : "") + "Οι αλλαγές παραμένουν σε προσχέδιο μέχρι την αποθήκευση.";
            if (await _services.Dialogs.ConfirmAsync("Μετακίνηση μαθήματος;", message)) await Move(lesson, day, period);
        }
        catch (Exception ex) { _status.Text = ex.Message; await _services.Dialogs.ErrorAsync(ex.Message); }
    }
}
