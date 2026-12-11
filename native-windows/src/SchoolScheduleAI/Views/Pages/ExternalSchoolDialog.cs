using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class ExternalSchoolDialog
{
    private readonly AppServices _services;
    private readonly string _teacherId;
    private JsonObject _school;
    private readonly Window _window = new() { Title = "Άλλο σχολείο & μετακίνηση", Width = 960, Height = 800, MinWidth = 560, MinHeight = 450, WindowStartupLocation = WindowStartupLocation.CenterOwner };
    private readonly StackPanel _summary = new() { Spacing = 10 };
    private readonly StackPanel _records = new() { Spacing = 8 };
    private readonly TextBlock _status = new() { TextWrapping = TextWrapping.Wrap };
    private readonly ComboBox _schools = new() { MinWidth = 230 };
    private readonly TextBox _schoolName = new() { Watermark = "Όνομα άλλου σχολείου" };
    private readonly TextBox _subjectName = new() { Watermark = "Μάθημα (προαιρετικό)", MaxLength = 200 };
    private readonly TextBox _sectionName = new() { Watermark = "Τμήμα / ομάδα (προαιρετικό)", MaxLength = 200 };
    private readonly ComboBox _campus = new() { ItemsSource = new[] { new EntityChoice("unknown", "Επίλεξε τοποθεσία σχολείου"), new EntityChoice("same", "Ίδιο συγκρότημα — χωρίς μετακίνηση"), new EntityChoice("other", "Άλλη τοποθεσία — χρειάζεται μετακίνηση") }, SelectedIndex = 0, MinWidth = 260 };
    private readonly ComboBox _travel = new() { ItemsSource = Enumerable.Range(1, 8).Select(periods => new EntityChoice(periods.ToString(), periods == 1 ? "1 περίοδος" : $"{periods} περίοδοι")).ToArray(), SelectedIndex = 0, MinWidth = 150 };
    private readonly TextBlock _schoolImpact = Ui.Secondary("");
    private readonly ComboBox _duration = new() { ItemsSource = new[] { new EntityChoice("periods", "Συγκεκριμένες ώρες"), new EntityChoice("all", "Ολόκληρη ημέρα") }, SelectedIndex = 0, MinWidth = 205 };
    private readonly CheckBox _known = new() { Content = "Γνωρίζω τις ώρες διδασκαλίας", IsChecked = true };
    private readonly CheckBox _replace = new() { Content = "Μετατροπή αντίστοιχων απαγορεύσεων σε μάθημα άλλου σχολείου" };
    private readonly Dictionary<string, CheckBox> _days = [];
    private readonly Dictionary<(string Day, int Period), CheckBox> _slots = [];
    private readonly TextBlock _exclusions = Ui.Secondary("");
    private readonly TextBlock _planPreview = Ui.Secondary("");
    private readonly TextBlock _groupNotice = Ui.Secondary("");
    private readonly StackPanel _periodEditor = new() { Spacing = 10 };
    private readonly StackPanel _groupRows = new() { Spacing = 8 };
    private readonly Button _savePlan;
    private int[] _excludedPeriods = [];
    private string? _editingId;
    private JsonObject? _editingOriginal;
    private string _draftBaseline = "";
    private readonly List<Func<bool>> _secondaryDirty = [];
    private readonly List<Action> _resetSecondary = [];
    private bool _allowClose, _closingPrompt, _saving, _loading;
    private readonly string? _initialDay, _initialCommitmentId, _initialSchoolId;
    private readonly int? _initialPeriod;
    public ExternalSchoolDialog(AppServices services, JsonObject school, string teacherId, string? selectedDay = null, int? selectedPeriod = null, string? commitmentId = null, string? schoolId = null)
    {
        _services = services; _school = school; _teacherId = teacherId; _initialDay = selectedDay; _initialPeriod = selectedPeriod; _initialCommitmentId = commitmentId; _initialSchoolId = schoolId;
        _savePlan = Ui.Button("Αποθήκευση σχολείου και ωρών", SaveCommitment);
        var grid = new StackPanel { Spacing = 4 };
        foreach (var day in ScheduleData.Days(school))
        {
            var dayCheck = new CheckBox { Content = ScheduleData.DayLabel(day), Width = 125 }; _days[day] = dayCheck;
            var row = new WrapPanel { Children = { dayCheck } };
            dayCheck.IsCheckedChanged += (_, _) => { if (!_loading && _editingId is not null && dayCheck.IsChecked == true) foreach (var pair in _days.Where(p => p.Key != day)) pair.Value.IsChecked = false; };
            for (var p = 1; p <= ScheduleData.Periods(school); p++)
            {
                var slot = new CheckBox { Content = $"{p}η", Margin = new Thickness(0, 0, 12, 4) }; _slots[(day, p)] = slot;
                slot.IsCheckedChanged += (_, _) => { if (!_loading && slot.IsChecked == true) dayCheck.IsChecked = true; }; row.Children.Add(slot);
            }
            grid.Children.Add(row);
        }
        void UpdatePeriods() { _known.IsVisible = Id(_duration) == "all"; if (!_known.IsVisible) _known.IsChecked = true; foreach (var c in _slots.Values) c.IsEnabled = _known.IsChecked == true; }
        _duration.SelectionChanged += (_, _) => UpdatePeriods(); _known.IsCheckedChanged += (_, _) => UpdatePeriods(); UpdatePeriods();
        var travelRow = NativeLayout.Row(Ui.Secondary("Χρόνος πριν και μετά, σε διδακτικές περιόδους:"), _travel);
        _campus.SelectionChanged += (_, _) => travelRow.IsVisible = Id(_campus) == "other"; travelRow.IsVisible = false;
        _schools.SelectionChanged += async (_, _) => { if (!_loading) await ChangeSchool(); };
        _periodEditor.Children.Add(Ui.Secondary("Πάτησε τις ώρες κάθε ημέρας. Μπορείς να δηλώσεις πολλές ημέρες με μία αποθήκευση."));
        _periodEditor.Children.Add(NativeLayout.Row(_duration, _known));
        _periodEditor.Children.Add(grid);
        _periodEditor.Children.Add(new Expander { Header = "Προαιρετικά: μάθημα και τμήμα άλλου σχολείου", Content = new StackPanel { Spacing = 8, Children = {
            _subjectName, _sectionName,
            Ui.Secondary("Αφορούν τις ώρες αυτής της δήλωσης. Για διαφορετικό μάθημα ή τμήμα, πρόσθεσε ξεχωριστή δήλωση ωρών. Δεν προστίθενται στις αναθέσεις του σχολείου μας.")
        } } });
        var edit = new StackPanel { Spacing = 10, Children = {
            Ui.Secondary("Σχολείο και τοποθεσία"), _schools, _schoolName, _campus, travelRow, _schoolImpact,
            Ui.Secondary("Στα συστεγαζόμενα σχολεία η συνολική διδασκαλία ισοκατανέμεται αυτόματα στον επόμενο υπολογισμό. Ισχύουν οι δηλωμένοι κανόνες και προτιμήσεις για τα κενά."),
            _groupNotice, _periodEditor, _groupRows,
            Ui.Secondary("Ολόκληρη ημέρα: δεν προγραμματίζονται τοπικά μαθήματα. Οι άγνωστες ώρες δεν προσμετρώνται στο διδακτικό ωράριο. Η μετακίνηση προστατεύεται αυτόματα πριν και μετά, χωρίς να μετρά ως διδασκαλία."),
            _exclusions, new Expander { Header = "Υπάρχουσες απαγορεύσεις", Content = _replace },
            Ui.Card("Τι θα δεσμευτεί", _planPreview),
            NativeLayout.Row(_savePlan, Ui.Button("Νέα καταχώριση", async () => { if (await DiscardDraft()) ResetEntry(); }), Ui.Button("Κλείσιμο", () => { _window.Close(); return Task.CompletedTask; })) } };
        _window.Content = Ui.Scroller(new StackPanel { Margin = new Thickness(22), Spacing = 16, Children = {
            NativeLayout.Intro(ScheduleData.Name(school, "teachers", teacherId), "Άλλο σχολείο & μετακίνηση"),
            Ui.Card("Σχολείο, ημέρες και ώρες", edit, collapsible: true), Ui.Card("Αποθηκευμένες δηλώσεις", _records, collapsible: true, initiallyExpanded: false),
            Ui.Card("Συνολικό ωράριο και πρόσθετες επιλογές", new StackPanel { Spacing = 12, Children = { _summary, BuildTarget(),
                NativeLayout.Row(Ui.Button("Αποθήκευση μόνο σχολείου — για εισαγωγή", SaveSchoolForImport), Ui.Button("Εισαγωγή προγράμματος…", async () => { if (await DiscardDraft()) { var selectedSchool = Id(_schools); ResetEntry(); Select(_schools, selectedSchool); _draftBaseline = Snapshot(); await Import(); } }), Ui.Button("Επιπλέον μετακίνηση…", async () => { if (!await DiscardDraft()) return; ResetEntry(); await new TeacherTravelDialog(_services, _school, _teacherId).ShowAsync(); await Reload(); }), Ui.Button("Ενιαίο πρόγραμμα", ShowTimetable), Ui.Button("Διαγραφή επιλεγμένου σχολείου", DeleteSelectedSchool)) } }, collapsible: true, initiallyExpanded: false), _status } });
        foreach (var check in _days.Values.Concat(_slots.Values)) check.IsCheckedChanged += (_, _) => RefreshPlanPreview();
        _campus.SelectionChanged += (_, _) => RefreshPlanPreview();
        _duration.SelectionChanged += (_, _) => RefreshPlanPreview();
        _known.IsCheckedChanged += (_, _) => RefreshPlanPreview();
        _travel.SelectionChanged += (_, _) => RefreshPlanPreview();
        RefreshPlanPreview();
        _window.Closing += async (_, e) => { if (_allowClose) return; if (_saving) { e.Cancel = true; return; } if (!IsDirty()) return; e.Cancel = true; if (_closingPrompt) return; _closingPrompt = true; try { if (await DiscardDraft()) { _allowClose = true; _window.Close(); } } finally { _closingPrompt = false; } };
    }
    public async Task ShowAsync()
    {
        await Reload(); ResetEntry();
        var existing = ExternalSchoolDisplay.Commitments(_school, _teacherId).FirstOrDefault(c => _initialCommitmentId is not null ? ScheduleData.S(c, "id") == _initialCommitmentId : ScheduleData.S(c, "day") == _initialDay && _initialPeriod.HasValue && (ScheduleData.B(c, "all_day") || ExternalSchoolDisplay.Periods(c["periods"]).Contains(_initialPeriod.Value)));
        if (_initialSchoolId is not null) LoadSchoolWeek(_initialSchoolId);
        else if (existing is not null) EditEntry(existing);
        else { if (_initialDay is not null && _days.TryGetValue(_initialDay, out var day)) day.IsChecked = true; if (_initialDay is not null && _initialPeriod.HasValue && _slots.TryGetValue((_initialDay, _initialPeriod.Value), out var slot)) slot.IsChecked = true; _draftBaseline = Snapshot(); }
        await _window.ShowFittedDialogAsync(_services.Dialogs.Owner!);
    }
    private async Task Reload()
    {
        _school = await _services.Store.LoadAsync();
        if (_schools.ItemsSource is null) PopulateSchools();
        var response = await _services.Engine.ControlAsync("external-school-overview", new() { ["teacher_id"] = _teacherId });
        Ensure(response); var teacher = ScheduleData.Objects(response["overview"]?["teachers"]).FirstOrDefault(t => ScheduleData.S(t, "teacher_id") == _teacherId);
        var totals = ExternalSchoolDisplay.Totals(_school, _school["base_schedule"], _teacherId);
        _summary.Children.Clear(); _summary.Children.Add(NativeLayout.Stats(("Ώρες στο σχολείο μας", totals.Local.ToString()), ("Ώρες σε άλλα σχολεία", totals.External.ToString()), ("Συνολικές ώρες διδασκαλίας", (totals.Local + totals.External) + (totals.Complete ? "" : " + άγνωστες"))));
        var assigned = ScheduleData.Objects(_school["teachers"]).FirstOrDefault(t => ScheduleData.S(t, "id") == _teacherId);
        _summary.Children.Add(Ui.Secondary($"Δηλωμένο ωράριο στο σχολείο μας: {ScheduleData.I(assigned, "max_weekly_hours")} ώρες. Οι εξωτερικές ώρες δεν αυξάνουν τις τοπικές αναθέσεις ή τα μαθήματα των τμημάτων."));
        if (teacher?["automatic_balance"] is JsonObject automatic)
            _summary.Children.Add(Ui.Secondary(ScheduleData.S(automatic, "message")));
        foreach (var warning in response["warnings"] as JsonArray ?? []) _summary.Children.Add(new Border { Classes = { "inset" }, BorderBrush = Brushes.DarkOrange, BorderThickness = new Thickness(3, 0, 0, 0), Padding = new Thickness(10), Child = Ui.Secondary("Χρειάζεται έλεγχος: " + warning) });
        if (!totals.Complete) _summary.Children.Add(Ui.Secondary("Το συνολικό διδακτικό ωράριο δεν είναι πλήρες: δήλωσε τις συγκεκριμένες εξωτερικές ώρες πριν ζητήσεις ακριβή ισοκατανομή."));
        if (teacher is not null) foreach (var day in ScheduleData.Objects(teacher["days"]))
            _summary.Children.Add(Ui.Secondary($"{ScheduleData.DayLabel(ScheduleData.S(day, "day"))}: σχολείο μας {Format(day["local_periods"])} · άλλα σχολεία {Format(day["external_periods"])} · μετακίνηση {Format(day["travel_periods"])}"));
        _records.Children.Clear();
        foreach (var commitment in ExternalSchoolDisplay.Commitments(_school, _teacherId))
        {
            var row = commitment;
            var detail = $"{ScheduleData.DayLabel(ScheduleData.S(row, "day"))} · {ExternalSchoolDisplay.SchoolName(_school, ScheduleData.S(row, "school_id"))} · " + (ScheduleData.B(row, "all_day") ? "Ολόκληρη ημέρα · " : "") + ((!row.ContainsKey("teaching_hours_known") || ScheduleData.B(row, "teaching_hours_known")) ? string.Join(", ", ExternalSchoolDisplay.TeachingPeriods(row).Select(p => p + "η")) : "Ώρες διδασκαλίας άγνωστες");
            if (ExternalSchoolDisplay.Periods(row["excluded_periods"]).Length > 0) detail += " · Εξαιρούνται: " + Format(row["excluded_periods"]);
            _records.Children.Add(new StackPanel { Spacing = 4, Children = { Ui.Secondary(detail), NativeLayout.Row(Ui.Button("Επεξεργασία", async () => { if (await DiscardDraft()) EditEntry(row); }), Ui.Button("Αφαίρεση", async () => { if (await DiscardDraft() && await _services.Dialogs.ConfirmAsync("Αφαίρεση δέσμευσης", detail)) await Mutate("delete-external-teaching", new() { ["id"] = ScheduleData.S(row, "id") }, ResetEntry); })) } });
        }
        if (_records.Children.Count == 0) _records.Children.Add(Ui.Secondary("Δεν έχουν καταχωριστεί εξωτερικά μαθήματα."));
    }
    private static void Ensure(JsonObject response) { if (ScheduleData.S(response, "status") == "error" || response["errors"] is JsonArray { Count: > 0 }) throw new InvalidOperationException(WorkspacePage.ResultMessage(response)); }
    private static string Id(ComboBox box) => (box.SelectedItem as EntityChoice)?.Id ?? "";
    private static void Select(ComboBox box, string id) { if (box.ItemsSource is IEnumerable<EntityChoice> values && values.FirstOrDefault(x => x.Id == id) is { } value) box.SelectedItem = value; }
    private static string Format(JsonNode? value) { var p = ExternalSchoolDisplay.Periods(value); return p.Length == 0 ? "—" : string.Join(", ", p.Select(x => x + "η")); }
}
