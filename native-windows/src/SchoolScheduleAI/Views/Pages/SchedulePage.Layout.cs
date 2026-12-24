using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class SchedulePage
{
    private readonly ContentControl _preflight = new();
    private Button? _lockButton;
    private WrapPanel? _scheduleActions;
    protected override async Task RenderAsync()
    {
        Body.Children.Clear();
        foreach (var control in new Control[] { _preflight, _section, _group, _teacher, _day, _preview, _grid }) Ui.Detach(control);
        _candidate = Services.Session["schedule_candidate"] as JsonObject;
        _solverDiagnostics = Services.Session["schedule_solver_diagnostics"] as JsonObject;
        var workflow = await Services.Engine.ControlAsync("schedule-workflow");
        var lastImprovement = await Services.Engine.ControlAsync("last-improvement-result");
        var hasSchedule = ScheduleData.B(workflow, "has_schedule");
        _locked.IntersectWith(ScheduleData.Choices(School, "teachers").Select(t => t.Id));
        _lockButton = ScheduleAction($"Κλείδωμα καθηγητών: {_locked.Count}", "lock", TeacherLocks, hasSchedule);
        var create = ScheduleAction("Δημιουργία", "schedule", Generate, ScheduleData.B(workflow, "can_create"));
        create.Classes.Add("primary");
        ToolTip.SetTip(create, ScheduleData.B(workflow, "has_valid_schedule") ? "Υπάρχει έγκυρο πρόγραμμα — συνέχισε με Βελτίωση" : "Δημιουργία Προγράμματος");
        var actions = new List<Control>
        {
            create, ScheduleAction("Επεξεργασία", "edit", OpenEditor, hasSchedule), _lockButton,
            ScheduleAction("Βελτίωση", "assistant", Improve, ScheduleData.B(workflow, "can_improve")),
            ScheduleAction("Αναφορά", "report", Report, hasSchedule)
        };
        if (_solverDiagnostics is not null) actions.Add(ScheduleAction("Diagnostics", "validation", Diagnostics));
        actions.Add(ScheduleAction("Επαναφόρτωση", "reload", ReloadArchive));
        actions.Add(ScheduleAction("Διαγραφή", "trash", Clear, hasSchedule));
        _scheduleActions = NativeLayout.Row(actions.ToArray());
        Body.Children.Add(_scheduleActions);
        Body.Children.Add(NativeLayout.Row(ExportMenu(), Action("Λήψη HTML", () => ExportFormat("html")),
            Action("Εισαγωγή FET", ImportFet), Action("Εξαγωγή FET", () => ExportFormat("fet")),
            Action("Σύγκριση λύσεων OR-Tools και FET", CompareSolvers)));
        if (LastImprovementView.Create(lastImprovement) is { } lastImprovementCard) Body.Children.Add(lastImprovementCard);
        Body.Children.Add(Ui.Secondary("Η Βελτίωση αναζητά καλύτερη κάλυψη προτιμήσεων και ήπιων περιορισμών, με διατήρηση των υποχρεωτικών κανόνων και των κλειδωμένων τοποθετήσεων."));
        Body.Children.Add(Ui.Card("Excel Προγράμματος", new StackPanel { Spacing = 10, Children = {
            NativeLayout.Row(Action("Εξαγωγή aSc XML (UTF-8)", () => ExportFormat("asc")), Action("Εισαγωγή XML aSc", AscXml)),
            Ui.Secondary("Εξήγαγε το πρόγραμμα για επεξεργασία σε Excel ή αντάλλαξε δεδομένα με το aSc Timetables.") } }, ExcelActionsMenu.Create("schedule", () => ExportFormat("schedule"), ImportExcel)));
        Body.Children.Add(Card("Προέλεγχος Αναθέσεων", new StackPanel { Spacing = 10, Children = { NativeLayout.Row(Action("Επανέλεγχος", RefreshPreflight)), _preflight } }));
        var sectionChoices = ScheduleData.Choices(School, "sections");
        var groupIds = ScheduleData.Objects(School["sections"]).Where(s => ScheduleData.B(s, "is_teaching_group"))
            .Select(s => ScheduleData.S(s, "id")).ToHashSet();
        var showGroups = ScheduleData.IsGel(School) && groupIds.Count > 0;
        if (!showGroups && _scope == "group") _scope = "section";
        SetChoices(_section, showGroups ? sectionChoices.Where(s => !groupIds.Contains(s.Id)).ToArray() : sectionChoices);
        SetChoices(_teacher, ScheduleData.Choices(School, "teachers"));
        var scopes = new List<(string, string)> { ("section", "Ανά Τμήμα") };
        _groupActions = null;
        if (showGroups)
        {
            SetChoices(_group, sectionChoices.Where(s => groupIds.Contains(s.Id)).ToArray());
            scopes.Add(("group", "Ανά ομάδα ΓΕΛ"));
            _groupActions = NativeLayout.Row(Field("Ομάδα ΓΕΛ", _group),
                Action("PDF επιλεγμένης ομάδας", () => new ScheduleExportDialog(Services, School, "section",
                    SelectedId, "pdf", selectedOnly: true).ShowAsync()));
        }
        scopes.AddRange([("teacher", "Ανά Καθηγητή"), ("teachers", "Συνολικό Πρόγραμμα Εκπαιδευτικών"),
            ("week", "Συνολικό Εβδομάδας"), ("day", "Ανά Ημέρα")]);
        SetChoices(_day, ScheduleData.Days(School).Select(d => new EntityChoice(d, ScheduleData.DayLabel(d))).ToArray());
        var controls = new StackPanel { Spacing = 12, Children = {
            NativeLayout.Segments(scopes.ToArray(), _scope, value => { _scope = value; RenderGrid(); }),
            NativeLayout.Segments([("analytic", "Αναλυτική"), ("compact", "Συνοπτική")], _compact ? "compact" : "analytic", value => { _compact = value == "compact"; RenderGrid(); }),
            NativeLayout.Row(Field("Ημέρα", _day), Field("Τμήμα", _section), Field("Καθηγητής", _teacher)), _preview, _grid,
            Ui.Secondary("Τα χρώματα και οι ενδείξεις των μαθημάτων παραμένουν σταθερά σε όλες τις προβολές και τις εξαγωγές.") } };
        if (_groupActions != null) controls.Children.Insert(3, _groupActions);
        Body.Children.Add(Card("Πρόγραμμα", controls));
        RenderPreview(); RenderGrid(); await RefreshPreflight();
    }
    private Button ScheduleAction(string title, string icon, Func<Task> action, bool enabled = true)
    {
        var button = Action(title, action);
        var color = Avalonia.Media.Color.Parse(icon switch { "schedule" => "#FFFFFF", "assistant" => "#C77916", "report" => "#1585A3", "validation" => "#BB880C", _ => "#367DF2" });
        button.Foreground = new Avalonia.Media.SolidColorBrush(color);
        button.Content = NativeSymbols.Label(icon, title, button.Foreground);
        button.MinHeight = 50;
        button.HorizontalContentAlignment = HorizontalAlignment.Center;
        button.IsEnabled = enabled;
        button.FontSize = 16;
        button.FontWeight = Avalonia.Media.FontWeight.SemiBold;
        return button;
    }
    private static void SetChoices(ComboBox picker, EntityChoice[] choices)
    {
        var previous = (picker.SelectedItem as EntityChoice)?.Id; picker.ItemsSource = choices;
        picker.SelectedItem = choices.FirstOrDefault(c => c.Id == previous) ?? choices.FirstOrDefault();
    }
    private void RenderGrid()
    {
        _day.IsEnabled = _scope == "day"; _section.IsEnabled = _scope == "section"; _teacher.IsEnabled = _scope == "teacher";
        if (_groupActions != null) _groupActions.IsVisible = _scope == "group";
        var schedule = _candidate?["base_schedule"] ?? _candidate?["candidate"]?["base_schedule"] ?? School["base_schedule"];
        if (schedule is null) { _grid.Content = NativeLayout.Empty("Δεν υπάρχει πρόγραμμα", "Συμπλήρωσε τις αναθέσεις και επίλεξε Δημιουργία.", "schedule"); return; }
        _grid.Content = Scope is "section" or "teacher"
            ? new TimetableGrid(School, schedule, Scope, SelectedId ?? "", compact: _compact)
            : new ScheduleOverviewGrid(School, schedule, _scope, (_day.SelectedItem as EntityChoice)?.Id, _compact);
    }
    private async Task RefreshPreflight()
    {
        var result = await Services.Engine.ControlAsync("assignment-audit");
        var audit = result["assignment_audit"] ?? result; var summary = audit["summary"];
        var content = new StackPanel { Spacing = 10 };
        content.Children.Add(NativeLayout.Stats(("Αναθέσεις", ScheduleData.I(summary, "requirement_count").ToString()), ("Υπέρβαση καθηγητών", ScheduleData.I(summary, "teacher_overload_count").ToString()), ("Ελλείψεις τμημάτων", ScheduleData.I(summary, "section_under_target_count").ToString()), ("Υπερβάσεις τμημάτων", (ScheduleData.I(summary, "section_over_capacity_count") + ScheduleData.I(summary, "section_over_target_count")).ToString())));
        var issues = ScheduleData.Objects(audit["issues"]).Where(i => ScheduleData.S(i, "severity") != "info").ToArray();
        if (issues.Length == 0) content.Children.Add(Ui.Secondary("Δεν εντοπίστηκαν προβλήματα στις αναθέσεις."));
        else foreach (var issue in issues) content.Children.Add(Ui.Secondary(ScheduleData.S(issue, "message", ScheduleData.S(issue, "description"))));
        _preflight.Content = content;
    }
    private async Task TeacherLocks()
    {
        var window = new Window { Title = "Κλείδωμα καθηγητών", Width = 500, Height = 580, WindowStartupLocation = WindowStartupLocation.CenterOwner };
        var list = new StackPanel { Spacing = 7 };
        foreach (var teacher in ScheduleData.Choices(School, "teachers"))
        {
            var check = new CheckBox { Content = teacher.Name, IsChecked = _locked.Contains(teacher.Id) };
            check.IsCheckedChanged += (_, _) => { if (check.IsChecked == true) _locked.Add(teacher.Id); else _locked.Remove(teacher.Id); if (_lockButton is not null) { var title = $"Κλείδωμα καθηγητών: {_locked.Count}"; _lockButton.Content = NativeSymbols.Label("lock", title); Avalonia.Automation.AutomationProperties.SetName(_lockButton, title); } }; list.Children.Add(check);
        }
        window.Closed += (_, _) => { Services.Session["main_locked_teacher_ids"] = new JsonArray(_locked.Select(id => (JsonNode?)JsonValue.Create(id)).ToArray()); Services.SaveSession(); };
        var done = Action("Τέλος", () => { window.Close(); return Task.CompletedTask; });
        window.Content = new ScrollViewer { Content = new StackPanel { Margin = new Thickness(24), Spacing = 14, Children = { Ui.Secondary("Το πρόγραμμα των επιλεγμένων καθηγητών παραμένει σταθερό κατά τη βελτίωση."), list, Action("Ξεκλείδωμα όλων", () => { foreach (var check in list.Children.OfType<CheckBox>()) check.IsChecked = false; return Task.CompletedTask; }), done } } };
        await window.ShowFittedDialogAsync(Services.Dialogs.Owner!);
    }
    private async Task Clear()
    {
        var window = new Window { Title = "Διαγραφή προγράμματος", Width = 510, SizeToContent = SizeToContent.Height, WindowStartupLocation = WindowStartupLocation.CenterOwner };
        bool? choice = null;
        Button Option(string label, bool? value) => Action(label, () => { choice = value; window.Close(); return Task.CompletedTask; });
        window.Content = new StackPanel { Margin = new Thickness(24), Spacing = 14, Children = { Ui.Secondary("Ποια προγράμματα θέλεις να διαγράψεις; Δημιουργείται αρχείο επαναφοράς."), Option("Μόνο κανονικό πρόγραμμα", false), Option("Κανονικό και έκτακτα", true), Option("Ακύρωση", null) } };
        await window.ShowFittedDialogAsync(Services.Dialogs.Owner!);
        if (choice is null) return;
        await Command("clear-schedule", new() { ["include_emergency_plans"] = choice.Value }); await Discard(); await ReloadAsync();
    }
}
