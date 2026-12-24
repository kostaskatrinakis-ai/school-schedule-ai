using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class EmergencyPage : WorkspacePage
{
    private readonly ComboBox _day = new();
    private int _workers = 2;
    private readonly ComboBox _budget = new() { ItemsSource = SolverSearchSettings.TimePresets, SelectedIndex = 1, MinWidth = 180 };
    private int EmergencyBudgetSeconds => _budget.SelectedItem is EntityChoice choice ? int.Parse(choice.Id) : 180;
    private void SelectEmergencyBudget(JsonObject plan)
    {
        var parsed = double.TryParse(ScheduleData.S(plan, "time_budget_seconds"),
            System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var seconds);
        _budget.SelectedItem = SolverSearchSettings.EmergencyBudgetChoice(parsed ? seconds : 180);
    }
    private readonly TextBox _note = new() { Watermark = "Προαιρετική σημείωση για το έκτακτο", AcceptsReturn = true, MinHeight = 50 };
    private readonly HashSet<string> _teachers = [], _sections = [], _rooms = [];
    private readonly ContentControl _pending = new(), _saved = new();
    private JsonObject? _candidate, _editing;
    private string _selectedPlan = "", _viewScope = "section";
    private bool _compact;
    private Button? _generate;
    public EmergencyPage(AppServices services) : base(services, "Έκτακτο Ημερήσιο Πρόγραμμα", "Διάλεξε ημέρα και απουσίες. Το έκτακτο επαναϋπολογίζει μόνο τη συγκεκριμένη ημέρα, χωρίς να αλλάζει το εβδομαδιαίο πρόγραμμα.")
    {
        Avalonia.Automation.AutomationProperties.SetAutomationId(_budget, "emergency-time-budget");
        Avalonia.Automation.AutomationProperties.SetName(_budget, "Χρονικό όριο έκτακτου σε λεπτά");
        ToolTip.SetTip(_budget, "Επίλεξε από 2 έως 60 λεπτά. Η αναζήτηση μπορεί να ολοκληρωθεί νωρίτερα.");
    }
    protected override Task RenderAsync()
    {
        Body.Children.Clear(); Ui.Detach(_pending); Ui.Detach(_saved); Ui.Detach(_note); Ui.Detach(_budget);
        var days = ScheduleData.Days(School).Select(x => new EntityChoice(x, ScheduleData.DayLabel(x))).ToArray(); var previous = (_day.SelectedItem as EntityChoice)?.Id;
        _day.ItemsSource = days; _day.SelectedItem = days.FirstOrDefault(x => x.Id == previous) ?? days.FirstOrDefault();
        _candidate = Services.Session["emergency_candidate"] as JsonObject;
        SyncCandidateInputs(days);
        if (_editing is not null) Body.Children.Add(NativeLayout.Row(Ui.Secondary("Διόρθωση έκτακτου · " + ScheduleData.DayLabel(ScheduleData.S(_editing, "day"))), Action("Ακύρωση επεξεργασίας", async () => { _editing = null; _teachers.Clear();_teacherPeriods.Clear(); _sections.Clear(); _rooms.Clear(); _note.Text = ""; await Discard(); await ReloadAsync(); })));
        _generate = Action(_editing is null ? "Πρόταση" : "Ενημέρωση πρότασης", Generate); _generate.Classes.Add("primary");
        var generator = new StackPanel { Spacing = 14, Children = {
            NativeLayout.Segments(days.Select(d => (d.Id,d.Name)).ToArray(),(_day.SelectedItem as EntityChoice)?.Id??"Monday",id=>_day.SelectedItem=days.First(d=>d.Id==id)),
            Field("Απουσίες εκπαιδευτικών", TeacherAbsences()),
            Field("Απόντα τμήματα (π.χ. εκδρομή)",new StackPanel{Spacing=8,Children={Ui.Secondary("Μπορούν να επιλεγούν μαζί με απόντες εκπαιδευτικούς. Στις μικτές ομάδες διατηρούνται τα μαθήματα των παρόντων μαθητών."),Selection("sections",_sections)}}),
            EmergencySolverControls(),
            Field("Κοινό χρονικό όριο",_budget),
            new Expander{Header="Μη διαθέσιμες αίθουσες (προαιρετικό)",Content=Selection("rooms",_rooms),IsVisible=ScheduleData.Choices(School,"rooms").Any()},_note,
            NativeLayout.Row(_generate,Action("Καθαρισμός επιλογών",async()=>{_teachers.Clear();_teacherPeriods.Clear();_sections.Clear();_rooms.Clear();_note.Text="";await ReloadAsync();})),
            Ui.Secondary("Ανακατανέμονται τα υπάρχοντα μαθήματα της επιλεγμένης ημέρας. Στην ωριαία απουσία διατηρούνται οι ώρες του εκπαιδευτικού και αναζητούνται διαθέσιμες θέσεις. Αν δεν υπάρχει εφικτή λύση, εμφανίζεται εξήγηση. Το έκτακτο αποθηκεύεται ξεχωριστά μετά την αποδοχή.") } };
        Body.Children.Add(Card("Δημιουργία Έκτακτου", generator)); Body.Children.Add(_pending); Body.Children.Add(_saved);
        UpdateGenerate(); RenderPending(); RenderSaved(); return Task.CompletedTask;
    }
    private Control Selection(string key, HashSet<string> selected)
    {
        var choices = ScheduleData.Choices(School, key);
        if (key == "sections") { var groups = ScheduleData.Objects(School["sections"]).Where(s => ScheduleData.B(s, "is_teaching_group")).Select(s => ScheduleData.S(s, "id")).ToHashSet(); choices = choices.Where(c => !groups.Contains(c.Id)).ToArray(); }
        selected.IntersectWith(choices.Select(c => c.Id)); var panel = new WrapPanel();
        foreach (var choice in choices) { var check = new CheckBox { Content = choice.Name, IsChecked = selected.Contains(choice.Id), Width = 210, Margin = new Thickness(0, 0, 8, 8) }; check.IsCheckedChanged += (_, _) => { if (check.IsChecked == true) selected.Add(choice.Id); else selected.Remove(choice.Id); UpdateGenerate(); }; panel.Children.Add(check); }
        if (panel.Children.Count == 0) panel.Children.Add(Ui.Secondary("Δεν υπάρχουν καταχωρημένες εγγραφές.")); return panel;
    }
    private void UpdateGenerate() { if (_generate is not null) _generate.IsEnabled = ScheduleData.Lessons(School["base_schedule"]).Any() && (_editing is not null || _teachers.Count + _teacherPeriods.Count + _sections.Count + _rooms.Count > 0) && _teacherPeriods.Values.All(p => p.Count > 0); }
    private static JsonArray Ids(HashSet<string> values) => new(values.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
    private async Task Generate()
    {
        if (_day.SelectedItem is not EntityChoice day) return;
        await Retain(await Command("generate-emergency-schedule-candidate", EmergencyRequest(day)));
    }
    private JsonObject EmergencyRequest(EntityChoice day)
    {
        var sourcePlan = _editing ?? _candidate?["emergency_plan"] as JsonObject;
        var request = new JsonObject
        {
            ["day"] = day.Id, ["absent_teacher_ids"] = Ids(_teachers),
            ["absent_teacher_periods"] = PeriodAbsencePayload(), ["allow_day_extension"] = _allowDayExtension,
            ["target_date"] = ScheduleData.S(sourcePlan, "day") == day.Id ? sourcePlan?["target_date"]?.DeepClone() : null,
            ["absent_section_ids"] = Ids(_sections), ["unavailable_room_ids"] = Ids(_rooms),
            ["solver_workers"] = _emergencyEngine == "fet" ? 1 : _workers,
            ["time_budget_seconds"] = (double)EmergencyBudgetSeconds, ["note"] = _note.Text ?? ""
        };
        if (_emergencyEngine is not null) request["solver_engine"] = _emergencyEngine;
        return request;
    }
    private async Task Retain(JsonObject result)
    {
        if (result["emergency_plan"] is JsonObject)
        {
            var original = _editing ?? _candidate?["original_plan"] as JsonObject;
            if (original is not null) result["original_plan"] = original.DeepClone();
            Services.Session["emergency_candidate"] = result.DeepClone(); _candidate = Services.Session["emergency_candidate"]!.AsObject(); Services.SaveSession(); RenderPending(); _pending.BringIntoView();
        }
        else if (result["relaxation_proposal"] is JsonObject proposal)
            _pending.Content = RelaxationReview(proposal);
        else _pending.Content = Card("Αποτέλεσμα ελέγχου έκτακτου", ReportView.Build(result));
        await Task.CompletedTask;
    }
    private Task Discard() { Services.Session.Remove("emergency_candidate"); Services.SaveSession(); _candidate = null; RenderPending(); return Task.CompletedTask; }
    private async Task Accept()
    {
        if (_candidate?["emergency_plan"] is not JsonObject plan) return;
        var result = await Command("accept-emergency-schedule-candidate", new() { ["emergency_plan"] = plan.DeepClone(), ["original_plan"] = _candidate["original_plan"]?.DeepClone() });
        if (ScheduleData.B(result, "saved")) { _selectedPlan = ScheduleData.S(plan, "id"); _editing = null; await Discard(); await ReloadAsync(); }
    }
    private async Task Export(JsonObject plan)
    {
        var path = await Services.Dialogs.SaveFileAsync("Εξαγωγή επιλεγμένου έκτακτου", "emergency-" + ScheduleData.S(plan, "day") + ".xlsx", ["*.xlsx"]);
        if (path is not null) await Command("export-excel", new() { ["kind"] = "emergency", ["output_path"] = path, ["emergency_plan"] = plan.DeepClone() });
    }
}
