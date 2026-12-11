using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class ConstraintWizardDialog : Window
{
    private static readonly EntityChoice[] Scenarios =
    [
        new("avoidHours", "Να αποφεύγει συγκεκριμένες ώρες"),
        new("earlyDeparture", "Να φεύγει νωρίς"),
        new("startTeaching", "Να αρχίζει συγκεκριμένη ώρα"),
        new("dailyHours", "Ώρες διδασκαλίας σε μία ημέρα"),
        new("staff", "Δύο εκπαιδευτικοί να μη διδάσκουν μαζί"),
        new("commonFinish", "Κοινή ώρα λήξης σχολείου"),
        new("adjacency", "Διαδοχή μαθημάτων"),
        new("subjectRoom", "Μάθημα σε συγκεκριμένη αίθουσα"),
        new("advanced", "Άλλος κανόνας διαθεσιμότητας")
    ];

    private readonly AppServices _services;
    private readonly Func<JsonObject> _school;
    private readonly Func<Task> _reload;
    private readonly Action<string> _status;
    private readonly StackPanel _content = new() { Spacing = 12 };
    private readonly TextBlock _stepText = Ui.Secondary("");
    private readonly ProgressBar _progress = new() { Minimum = 0, Maximum = 4, Height = 8 };
    private readonly Button _back = new() { Content = "Πίσω", MinWidth = 100 };
    private readonly Button _next = new() { Content = "Συνέχεια", MinWidth = 110 };
    private readonly Button _save = new() { Content = "Αποθήκευση περιορισμού", MinWidth = 120 };
    private readonly ComboBox _scenario = new() { ItemsSource = Scenarios, SelectedIndex = 0, MinWidth = 320 };
    private readonly ComboBox _teacher = new() { MinWidth = 260 };
    private readonly ComboBox _teacher2 = new() { MinWidth = 260 };
    private readonly ComboBox _subject = new() { MinWidth = 260 };
    private readonly ComboBox _section = new() { MinWidth = 260 };
    private readonly ComboBox _room = new() { MinWidth = 260 };
    private readonly ComboBox _day = new() { MinWidth = 180 };
    private readonly ComboBox _scope = new() { ItemsSource = new[] { new EntityChoice("teacher", "Εκπαιδευτικός"), new EntityChoice("subject", "Μάθημα"), new EntityChoice("section", "Τμήμα"), new EntityChoice("room", "Αίθουσα") }, SelectedIndex = 0, MinWidth = 180 };
    private readonly ComboBox _type = new() { MinWidth = 260 };
    private readonly NumericUpDown _period = Num(1, 12, 1);
    private readonly NumericUpDown _maxPeriod = Num(1, 12, 6);
    private readonly NumericUpDown _minDays = Num(0, 5, 0);
    private readonly NumericUpDown _minDaily = Num(1, 12, 5);
    private readonly NumericUpDown _targetHours = Num(1, 12, 5);
    private readonly NumericUpDown _weight = Num(1, 100, 100);
    private readonly CheckBox _hard = new() { Content = "Υποχρεωτικός", IsChecked = true };
    private readonly CheckBox _enabled = new() { Content = "Ενεργός", IsChecked = true };
    private readonly CheckBox _useLeadership = new() { Content = "Χρήση ρόλων διεύθυνσης", IsChecked = true };
    private readonly ComboBox _anchor = new() { MinWidth = 340 };
    private AdjacencyLinksEditor _adjacency = null!;
    private readonly CheckBox _createSubject = new() { Content = "Νέο μάθημα" };
    private readonly TextBox _newSubjectName = Ui.Box();
    private readonly CheckBox _subjectLab = new() { Content = "Εργαστηριακό μάθημα" };
    private readonly CheckBox _createRoom = new() { Content = "Νέα αίθουσα" };
    private readonly TextBox _newRoomName = Ui.Box();
    private readonly NumericUpDown _capacity = Num(0, 1000, 25);
    private readonly CheckBox _roomEnabled = new() { Content = "Ενεργή διαθεσιμότητα αίθουσας", IsChecked = true };
    private readonly Grid _roomGrid;
    private readonly WrapPanel _periodChecks = new() { Orientation = Orientation.Horizontal };
    private ChoiceCheckList _subjectChecks = new(Array.Empty<EntityChoice>(), Array.Empty<string>());
    private ChoiceCheckList _sectionChecks = new(Array.Empty<EntityChoice>(), Array.Empty<string>());
    private ChoiceCheckList _teacherChecks = new(Array.Empty<EntityChoice>(), Array.Empty<string>());
    private JsonObject? _roomBaseline;
    private JsonObject? _subjectBaseline;
    private string _roomBaselineId = "";
    private string _subjectBaselineId = "";
    private int _step;
    private bool _saved;
    private bool _saving;

    private ConstraintWizardDialog(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        _services = services;
        _school = school;
        _reload = reload;
        _status = status;
        _roomGrid = SchoolStructureTools.AvailabilityGrid(school, "allowed");
        Title = "Νέος περιορισμός";
        Width = 860;
        Height = 740;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        RefreshChoices();
        _scenario.SelectionChanged += (_, _) => { ResetScenarioDefaults(); if (_step > 0) _step = 1; Render(); };
        _scope.SelectionChanged += (_, _) => RefreshAdvancedTarget();
        _room.SelectionChanged += (_, _) => LoadSelectedRoomForSubjectRoom();
        _subject.SelectionChanged += (_, _) => RememberSubjectBaseline();
        _createRoom.IsCheckedChanged += (_, _) => { if (_createRoom.IsChecked == true) { SchoolStructureTools.ClearAvailabilityGrid(_roomGrid); _roomEnabled.IsChecked = true; _roomBaseline = null; _roomBaselineId = ""; } else LoadSelectedRoomForSubjectRoom(); };
        _createSubject.IsCheckedChanged += (_, _) => { if (_createSubject.IsChecked == true) { _subjectBaseline = null; _subjectBaselineId = ""; } else RememberSubjectBaseline(); };
        _back.Click += (_, _) => { if (_step > 0) { _step--; Render(); } };
        _next.Click += async (_, _) => { try { if (_step > 0) ValidateBeforeSave(); if (_step < 4) { _step++; Render(); } } catch (Exception ex) { await _services.Dialogs.ErrorAsync(ex.Message); } };
        _save.Click += async (_, _) => await SaveAsync();
        Closing += async (_, e) =>
        {
            if (_saving) { e.Cancel = true; return; }
            if (_saved) return;
            if (_step == 0) return;
            e.Cancel = true;
            if (await _services.Dialogs.ConfirmAsync("Υπάρχει προσχέδιο περιορισμού", "Να απορριφθεί το προσχέδιο περιορισμού;")) { _saved = true; Close(); }
        };
        Content = BuildShell();
        Render();
    }

    public static async Task OpenAsync(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var dialog = new ConstraintWizardDialog(services, school, reload, status);
        await dialog.ShowFittedDialogAsync(services.Dialogs.Owner!);
    }

    private void Render()
    {
        _content.Children.Clear();
        _step = 1;
        _stepText.Text = "Επίλεξε πρόσωπο, ημέρα και ώρες στην ίδια φόρμα.";
        _progress.IsVisible = false;
        _back.IsVisible = _next.IsVisible = false;
        _save.IsVisible = true;
        _content.Children.Add(Field("Τι θέλεις να ισχύει;", _scenario));
        WhoStep();
        WhenStep();
        if (ScenarioId != "subjectRoom") StrictnessStep();

    }

    private string StepTitle() => _step switch { 0 => "Σενάριο", 1 => "Ποιος / τι", 2 => "Πότε", 3 => "Αυστηρότητα", _ => "Έλεγχος & αποθήκευση" };
    private string ScenarioId => SelectedId(_scenario, "avoidHours");

    private void ScenarioStep()
    {
        _content.Children.Add(Ui.Secondary("Διάλεξε το σενάριο που ταιριάζει. Τα επόμενα βήματα εμφανίζουν μόνο τα σχετικά πεδία."));
        _content.Children.Add(Field("Σενάριο", _scenario));
        _content.Children.Add(Ui.Secondary(ScenarioId switch
        {
            "avoidHours" => "Π.χ. να αποφεύγει την Παρασκευή την 7η ώρα.",
            "earlyDeparture" => "Π.χ. έως την 5η ώρα κάθε ημέρα ή με ελάχιστες ημέρες.",
            "startTeaching" => "Π.χ. πρώτη διδασκαλία στην 1η ώρα όταν εργάζεται.",
            "dailyHours" => "Π.χ. ακριβώς 5 ώρες την Τρίτη ή σε τουλάχιστον μία ημέρα που θα επιλέξει ο αλγόριθμος.",
            "staff" => "Π.χ. διευθυντής και υποδιευθυντής να μη διδάσκουν ταυτόχρονα.",
            "commonFinish" => "Π.χ. κοινή εξάωρη ημέρα με ελάχιστο ημερήσιο φόρτο.",
            "adjacency" => "Π.χ. μία ώρα ενός μαθήματος δίπλα σε άλλη ανάθεση.",
            "subjectRoom" => "Π.χ. Μουσική μόνο στο αμφιθέατρο και με διαθέσιμες ώρες αίθουσας.",
            _ => "Φόρμα για επιπλέον κανόνες διαθεσιμότητας που έχουν πλήρη πεδία σε αυτόν τον οδηγό."
        }));
    }

    private void WhoStep()
    {
        switch (ScenarioId)
        {
            case "staff":
                _content.Children.Add(_useLeadership);
                _content.Children.Add(Row(Field("Πρώτος εκπαιδευτικός", _teacher), Field("Δεύτερος εκπαιδευτικός", _teacher2)));
                break;
            case "adjacency":
                _content.Children.Add(Field("Κεντρική ανάθεση", _anchor));
                Ui.Detach(_adjacency); _content.Children.Add(_adjacency);
                break;
            case "subjectRoom":
                _content.Children.Add(_createSubject); _content.Children.Add(Field("Μάθημα", _subject)); _content.Children.Add(Field("Όνομα νέου μαθήματος", _newSubjectName)); _content.Children.Add(_subjectLab);
                _content.Children.Add(_createRoom); _content.Children.Add(Field("Αίθουσα", _room)); _content.Children.Add(Field("Όνομα νέας αίθουσας", _newRoomName)); _content.Children.Add(Field("Χωρητικότητα", _capacity));
                break;
            case "commonFinish":
                _content.Children.Add(new TextBlock { Text = "Τμήματα" }); _content.Children.Add(_sectionChecks);
                break;
            case "advanced":
                RefreshAdvancedTarget();
                _content.Children.Add(Row(Field("Πεδίο", _scope), Field("Τύπος", _type)));
                _content.Children.Add(Row(Field("Εκπαιδευτικός", _teacher), Field("Μάθημα", _subject), Field("Τμήμα", _section), Field("Αίθουσα", _room)));
                break;
            default:
                _content.Children.Add(Field("Εκπαιδευτικός", _teacher));
                if (ScenarioId == "avoidHours") _content.Children.Add(Row(Field("Μάθημα", _subject), Field("Τμήμα", _section)));
                break;
        }
    }

    private void WhenStep()
    {
        if (ScenarioId == "staff") { _content.Children.Add(Ui.Secondary("Ο κανόνας ελέγχεται σε όλες τις ώρες του εβδομαδιαίου προγράμματος.")); return; }
        if (ScenarioId == "subjectRoom") { _content.Children.Add(_roomEnabled); _content.Children.Add(Ui.Secondary("Σημείωσε τις ώρες που η αίθουσα δεν είναι διαθέσιμη.")); _content.Children.Add(_roomGrid); return; }
        if (ScenarioId == "adjacency") { _content.Children.Add(Ui.Secondary("Οι ώρες επιλέγονται αυτόματα κατά τη δημιουργία προγράμματος.")); return; }
        _content.Children.Add(Field("Ημέρα", _day));
        if (ScenarioId == "dailyHours")
        {
            _content.Children.Add(Field("Ακριβείς διδακτικές ώρες", _targetHours));
            _content.Children.Add(Ui.Secondary("Συγκεκριμένη ημέρα: ακριβώς τόσες ώρες εκείνη την ημέρα. Οποιαδήποτε ημέρα: τουλάχιστον μία ημέρα με ακριβώς τόσες ώρες, με επιλογή του αλγορίθμου. Μετρούν και οι δηλωμένες ώρες διδασκαλίας σε άλλα σχολεία. Το εβδομαδιαίο σύνολο διατηρείται· οι ώρες δεν χρειάζεται να είναι συνεχόμενες."));
        }
        if (ScenarioId is "avoidHours" or "advanced") { _content.Children.Add(new TextBlock { Text = "Ώρες" }); _content.Children.Add(_periodChecks); }
        if (ScenarioId == "earlyDeparture") _content.Children.Add(Row(Field("Λήξη έως ώρα", _maxPeriod), Field("Ελάχιστες ημέρες", _minDays)));
        if (ScenarioId == "commonFinish") { if ((_minDays.Value ?? 0) < 1) _minDays.Value = 1; _content.Children.Add(Field("Λήξη έως ώρα", _maxPeriod)); }
        if (ScenarioId == "startTeaching") _content.Children.Add(Field("Έναρξη στην ώρα", _period));
        if (ScenarioId == "commonFinish") _content.Children.Add(Row(Field("Ελάχιστες ημέρες", _minDays), Field("Ελάχιστες ώρες/ημέρα", _minDaily)));
    }

    private void StrictnessStep()
    {
        _content.Children.Add(Ui.Secondary("Υποχρεωτικός κανόνας σημαίνει ότι ο solver δεν πρέπει να τον παραβιάσει. Προτίμηση με βάρος επιτρέπει παραβίαση μόνο αν χρειαστεί."));
        _content.Children.Add(Row(_hard, _enabled, Field("Βάρος", _weight)));
    }

    private void ReviewStep()
    {
        _content.Children.Add(Ui.Secondary("Έλεγξε τι θα αποθηκευτεί. Αν υπάρχει λάθος, γύρνα πίσω και διόρθωσέ το."));
        _content.Children.Add(ReportView.Build(Preview()));
    }

    private async Task SaveAsync()
    {
        if (_saving) return;
        _saving = true;
        _save.IsEnabled = false;
        try
        {
            ValidateBeforeSave();
            var current = await _services.Store.LoadAsync();
            if (ScenarioId == "subjectRoom") await SaveSubjectRoomAsync(current);
            else
            {
                var constraints = current["constraints"] as JsonArray ?? new JsonArray();
                var rule = BuildConstraint();
                ConstraintEntryValidation.Validate(current, rule);
                if (!constraints.OfType<JsonObject>().Any(existing => SameRule(existing, rule))) constraints.Add(rule);
                current["constraints"] = constraints;
                await _services.Store.SaveAsync(current);
            }
            _saved = true;
            _status("Ο περιορισμός αποθηκεύτηκε.");
            _services.Refresh();
            await _reload();
            ShowReceipt();
        }
        catch (Exception ex) { await _services.Dialogs.ErrorAsync(ex.Message); }
        finally { _saving = false; _save.IsEnabled = true; }
    }

    private void ValidateBeforeSave()
    {
        switch (ScenarioId)
        {
            case "avoidHours" or "earlyDeparture" or "startTeaching" or "dailyHours":
                if (string.IsNullOrWhiteSpace(SelectedId(_teacher, ""))) throw new InvalidOperationException("Επίλεξε εκπαιδευτικό.");
                if (ScenarioId == "avoidHours" && SelectedPeriods().Count == 0) throw new InvalidOperationException("Επίλεξε τουλάχιστον μία ώρα.");
                if (ScenarioId == "earlyDeparture" && !string.IsNullOrWhiteSpace(SelectedId(_day, "")) && (int)(_minDays.Value ?? 0) > 1) throw new InvalidOperationException("Για συγκεκριμένη ημέρα, οι ελάχιστες ημέρες πρέπει να μείνουν κενές ή μία.");
                break;
            case "staff":
                if (_useLeadership.IsChecked != true && SelectedTeachersPair().Count < 2) throw new InvalidOperationException("Επίλεξε δύο εκπαιδευτικούς ή ενεργοποίησε τους ρόλους διεύθυνσης.");
                break;
            case "adjacency":
                if (string.IsNullOrWhiteSpace(SelectedId(_anchor, ""))) throw new InvalidOperationException("Επίλεξε κεντρική ανάθεση.");
                if (_adjacency.Value().Count == 0) throw new InvalidOperationException("Επίλεξε τουλάχιστον μία συνδεδεμένη ανάθεση.");
                break;
            case "commonFinish":
                if ((int)(_minDaily.Value ?? 1) > (int)(_maxPeriod.Value ?? 1)) throw new InvalidOperationException("Οι ελάχιστες ώρες ανά ημέρα δεν μπορούν να ξεπερνούν την ώρα λήξης.");
                break;
            case "advanced":
                var scope = SelectedId(_scope, "teacher");
                if (!HasAdvancedTarget(scope)) throw new InvalidOperationException("Επίλεξε το αντίστοιχο πρόσωπο ή στοιχείο για τον κανόνα.");
                break;
            case "subjectRoom":
                if (_createSubject.IsChecked == true && string.IsNullOrWhiteSpace(_newSubjectName.Text)) throw new InvalidOperationException("Συμπλήρωσε όνομα νέου μαθήματος.");
                if (_createRoom.IsChecked == true && string.IsNullOrWhiteSpace(_newRoomName.Text)) throw new InvalidOperationException("Συμπλήρωσε όνομα νέας αίθουσας.");
                if (_createSubject.IsChecked == true && NameExists("subjects", _newSubjectName.Text)) throw new InvalidOperationException("Το μάθημα υπάρχει ήδη· επίλεξέ το από τη λίστα.");
                if (_createRoom.IsChecked == true && NameExists("rooms", _newRoomName.Text)) throw new InvalidOperationException("Η αίθουσα υπάρχει ήδη· επίλεξέ την από τη λίστα.");
                if (_createRoom.IsChecked == true && (int)(_capacity.Value ?? 0) < 1) throw new InvalidOperationException("Η χωρητικότητα πρέπει να είναι θετική.");
                if (_roomEnabled.IsChecked == true && BlockedSlots().Count >= Math.Max(1, ScheduleData.Days(_school()).Length * ScheduleData.Periods(_school()))) throw new InvalidOperationException("Άφησε τουλάχιστον μία διαθέσιμη ώρα για την αίθουσα.");
                if (_createSubject.IsChecked != true && string.IsNullOrWhiteSpace(SelectedId(_subject, ""))) throw new InvalidOperationException("Επίλεξε μάθημα.");
                if (_createRoom.IsChecked != true && string.IsNullOrWhiteSpace(SelectedId(_room, ""))) throw new InvalidOperationException("Επίλεξε αίθουσα.");
                break;
        }
    }

    private bool HasAdvancedTarget(string scope) => scope switch
    {
        "teacher" => !string.IsNullOrWhiteSpace(SelectedId(_teacher, "")),
        "subject" => !string.IsNullOrWhiteSpace(SelectedId(_subject, "")),
        "section" => !string.IsNullOrWhiteSpace(SelectedId(_section, "")),
        "room" => !string.IsNullOrWhiteSpace(SelectedId(_room, "")),
        _ => true
    };

    private JsonObject BuildConstraint()
    {
        var rule = BaseRule(ScenarioId switch
        {
            "staff" or "commonFinish" or "adjacency" => "global",
            "advanced" => SelectedId(_scope, "teacher"),
            _ => "teacher"
        }, ScenarioId switch
        {
            "avoidHours" => "unavailable",
            "earlyDeparture" => "teacher_max_period",
            "startTeaching" => "teacher_start_period",
            "dailyHours" => "teacher_daily_hours_target",
            "staff" => "staff_no_overlap",
            "commonFinish" => "school_early_finish",
            "adjacency" => "lesson_adjacency",
            "advanced" => SelectedId(_type, "unavailable"),
            _ => "unavailable"
        });
        switch (ScenarioId)
        {
            case "avoidHours": rule["teacher_id"] = SelectedId(_teacher, ""); OptionalTarget(rule); rule["periods"] = SelectedPeriods(); PutDay(rule); break;
            case "earlyDeparture": rule["teacher_id"] = SelectedId(_teacher, ""); rule["max_period"] = (int)(_maxPeriod.Value ?? 6); PutDay(rule); PutMinDays(rule); break;
            case "startTeaching": rule["teacher_id"] = SelectedId(_teacher, ""); rule["period"] = (int)(_period.Value ?? 1); PutDay(rule); break;
            case "dailyHours":
                rule["teacher_id"] = SelectedId(_teacher, "");
                rule["target_hours"] = _targetHours.Value is decimal hours
                    ? hours == decimal.Truncate(hours) ? JsonValue.Create((int)hours) : JsonValue.Create(hours)
                    : null;
                PutDay(rule);
                break;
            case "staff": rule["use_school_leadership"] = _useLeadership.IsChecked == true; rule["teacher_ids"] = SelectedTeachersPair(); break;
            case "commonFinish": rule["max_period"] = (int)(_maxPeriod.Value ?? 6); PutMinDays(rule); rule["min_daily_periods"] = (int)(_minDaily.Value ?? 5); rule["section_ids"] = _sectionChecks.SelectedIds(); break;
            case "adjacency": rule["anchor_requirement_id"] = SelectedId(_anchor, ""); rule["adjacency_links"] = _adjacency.Value(); break;
            case "advanced": AdvancedTargets(rule); PutDay(rule); rule["periods"] = SelectedPeriods(); break;
        }
        return rule;
    }

    private JsonObject BaseRule(string scope, string type) => new() { ["id"] = "CTR_" + Guid.NewGuid().ToString("N")[..10].ToUpperInvariant(), ["scope"] = scope, ["constraint_type"] = type, ["weight"] = (int)(_weight.Value ?? 100), ["is_hard"] = _hard.IsChecked == true, ["is_enabled"] = _enabled.IsChecked == true };

    private async Task SaveSubjectRoomAsync(JsonObject current)
    {
        var subjects = current["subjects"] as JsonArray ?? new JsonArray();
        var rooms = current["rooms"] as JsonArray ?? new JsonArray();
        var subjectId = _createSubject.IsChecked == true ? "SUB_" + Guid.NewGuid().ToString("N")[..8].ToUpperInvariant() : SelectedId(_subject, "");
        var roomId = _createRoom.IsChecked == true ? "ROOM_" + Guid.NewGuid().ToString("N")[..8].ToUpperInvariant() : SelectedId(_room, "");
        if (string.IsNullOrWhiteSpace(subjectId) || string.IsNullOrWhiteSpace(roomId)) throw new InvalidOperationException("Επίλεξε μάθημα και αίθουσα.");
        if (_createSubject.IsChecked == true) subjects.Add(new JsonObject { ["id"] = subjectId, ["name"] = (_newSubjectName.Text ?? "").Trim(), ["is_lab"] = _subjectLab.IsChecked == true, ["required_room_id"] = roomId });
        else if (Find(subjects, subjectId) is { } subject) { EnsureUnchanged("subject", subjectId, _subjectBaseline, subject); subject["required_room_id"] = roomId; }
        if (_createRoom.IsChecked == true) rooms.Add(new JsonObject { ["id"] = roomId, ["name"] = (_newRoomName.Text ?? "").Trim(), ["room_type"] = "classroom", ["usage_mode"] = "subject_specific", ["capacity"] = (int)(_capacity.Value ?? 0), ["is_lab"] = _subjectLab.IsChecked == true, ["supported_subject_ids"] = new JsonArray(JsonValue.Create(subjectId)), ["unavailable_slots"] = BlockedSlots(), ["availability_enabled"] = _roomEnabled.IsChecked == true });
        else if (Find(rooms, roomId) is { } room) { EnsureUnchanged("room", roomId, _roomBaseline, room); room["unavailable_slots"] = BlockedSlots(); room["availability_enabled"] = _roomEnabled.IsChecked == true; }
        current["subjects"] = subjects; current["rooms"] = rooms;
        await _services.Store.SaveAsync(current);
    }

    private JsonObject Preview() => ScenarioId == "subjectRoom" ? new JsonObject { ["scenario"] = "Μάθημα σε συγκεκριμένη αίθουσα", ["subject"] = _createSubject.IsChecked == true ? _newSubjectName.Text : EntityName("subjects", SelectedId(_subject, "")), ["room"] = _createRoom.IsChecked == true ? _newRoomName.Text : EntityName("rooms", SelectedId(_room, "")), ["blocked_slots"] = BlockedSlots() } : BuildConstraint();

    private void RefreshChoices()
    {
        var school = _school();
        _teacher.ItemsSource = ScheduleData.Choices(school, "teachers"); _teacher.SelectedIndex = 0;
        _teacher2.ItemsSource = ScheduleData.Choices(school, "teachers", true); _teacher2.SelectedIndex = 0;
        _subject.ItemsSource = ChoicesWithBlank(school, "subjects"); _subject.SelectedIndex = 0;
        _section.ItemsSource = ChoicesWithBlank(school, "sections"); _section.SelectedIndex = 0;
        _room.ItemsSource = ChoicesWithBlank(school, "rooms"); _room.SelectedIndex = 0;
        _day.ItemsSource = new[] { new EntityChoice("", "Κάθε σχολική ημέρα") }.Concat(ScheduleData.Days(school).Select(d => new EntityChoice(d, ScheduleData.DayLabel(d)))).ToArray(); _day.SelectedIndex = 0;
        var reqs = ScheduleData.Objects(school["teaching_requirements"]).Select(r => new EntityChoice(S(r, "id"), RequirementLabel(school, r))).ToArray();
        _anchor.ItemsSource = new[] { new EntityChoice("", "Επιλογή") }.Concat(reqs).ToArray(); _anchor.SelectedIndex = 0;
        _adjacency = new AdjacencyLinksEditor(school) { MaximumLinks = () => ScheduleData.Objects(_school()["teaching_requirements"]).FirstOrDefault(r => S(r, "id") == SelectedId(_anchor, ""))?["hours_per_week"]?.GetValue<int>() ?? 1 };
        _anchor.SelectionChanged += (_, _) => _adjacency.Refresh();
        _subjectChecks = new ChoiceCheckList(ScheduleData.Choices(school, "subjects"));
        _sectionChecks = new ChoiceCheckList(ScheduleData.Choices(school, "sections"));
        _teacherChecks = new ChoiceCheckList(ScheduleData.Choices(school, "teachers"));
        _periodChecks.Children.Clear();
        for (var p = 1; p <= ScheduleData.Periods(school); p++) _periodChecks.Children.Add(new CheckBox { Content = p + "η ώρα", Tag = p, Width = 100, IsChecked = p == 1 });
        _period.Maximum = _maxPeriod.Maximum = _minDaily.Maximum = _targetHours.Maximum = ScheduleData.Periods(school); _minDays.Maximum = ScheduleData.Days(school).Length;
        _targetHours.Value = Math.Min(5, ScheduleData.Periods(school));
        RefreshAdvancedTarget();
        RememberSubjectBaseline();
        LoadSelectedRoomForSubjectRoom();
    }

    private void ResetScenarioDefaults()
    {
        _minDays.Value = ScenarioId == "commonFinish" ? 1 : 0;
        _maxPeriod.Value = Math.Min(6, ScheduleData.Periods(_school()));
        _period.Value = 1;
        _hard.IsChecked = true;
        _enabled.IsChecked = true;
        _weight.Value = 100;
        _day.ItemsSource = new[] { new EntityChoice("", ScenarioId == "dailyHours" ? "Οποιαδήποτε ημέρα (επιλογή αλγορίθμου)" : "Κάθε σχολική ημέρα") }
            .Concat(ScheduleData.Days(_school()).Select(d => new EntityChoice(d, ScheduleData.DayLabel(d)))).ToArray();
        _day.SelectedIndex = 0;
        _targetHours.Value = Math.Min(5, ScheduleData.Periods(_school()));
        foreach (var check in _periodChecks.Children.OfType<CheckBox>()) check.IsChecked = check.Tag is int p && p == 1;
        if (ScenarioId == "subjectRoom") LoadSelectedRoomForSubjectRoom();
        RefreshAdvancedTarget();
    }

    private void RefreshAdvancedTarget()
    {
        var scope = SelectedId(_scope, "teacher");
        _teacher.IsEnabled = scope == "teacher";
        _subject.IsEnabled = scope == "subject";
        _section.IsEnabled = scope == "section";
        _room.IsEnabled = scope == "room";
        var types = AdvancedTypes(scope);
        var current = SelectedId(_type, "");
        _type.ItemsSource = types;
        _type.SelectedItem = types.FirstOrDefault(x => x.Id == current) ?? types.FirstOrDefault();
    }
    private void OptionalTarget(JsonObject rule) { if (SelectedId(_subject, "").Length > 0) rule["subject_id"] = SelectedId(_subject, ""); if (SelectedId(_section, "").Length > 0) rule["section_id"] = SelectedId(_section, ""); }
    private void AdvancedTargets(JsonObject rule) { var scope = SelectedId(_scope, "teacher"); if (scope == "teacher") rule["teacher_id"] = SelectedId(_teacher, ""); if (scope == "subject") rule["subject_id"] = SelectedId(_subject, ""); if (scope == "section") rule["section_id"] = SelectedId(_section, ""); if (scope == "room") rule["room_id"] = SelectedId(_room, ""); }
    private void PutDay(JsonObject rule) { var day = SelectedId(_day, ""); if (!string.IsNullOrWhiteSpace(day)) rule["day"] = day; }
    private void PutMinDays(JsonObject rule) { if ((int)(_minDays.Value ?? 0) > 0) rule["min_days"] = (int)(_minDays.Value ?? 0); }
    private JsonArray SelectedPeriods() => new(_periodChecks.Children.OfType<CheckBox>().Where(c => c.IsChecked == true && c.Tag is int).Select(c => JsonValue.Create((int)c.Tag!)).ToArray<JsonNode?>());
    private JsonArray SelectedTeachersPair() => new(new[] { SelectedId(_teacher, ""), SelectedId(_teacher2, "") }.Where(x => !string.IsNullOrWhiteSpace(x)).Distinct().Select(x => JsonValue.Create(x)).ToArray<JsonNode?>());
    private JsonArray BlockedSlots() => new(_roomGrid.Children.OfType<AvailabilityCell>().Where(c => c.SelectedItem?.ToString() == "blocked").Select(c => { var parts = (c.Tag?.ToString() ?? "").Split(':'); return parts.Length == 2 && int.TryParse(parts[1], out var period) ? new JsonObject { ["day"] = parts[0], ["period"] = period } : null; }).Where(x => x is not null).ToArray<JsonNode?>());

    private JsonArray Collection(string name) => _school()[name] as JsonArray ?? new JsonArray();
    private static EntityChoice[] ChoicesWithBlank(JsonObject school, string collection) => new[] { new EntityChoice("", "Χωρίς επιλογή") }.Concat(ScheduleData.Choices(school, collection)).ToArray();
    private static JsonObject? Find(JsonArray rows, string id) => rows.OfType<JsonObject>().FirstOrDefault(o => S(o, "id") == id);
    private static EntityChoice[] AdvancedTypes(string scope) => scope switch
    {
        "subject" => [new("subject_unavailable", "Μη διαθέσιμες ώρες μαθήματος")],
        "section" => [new("section_unavailable", "Μη διαθέσιμες ώρες τμήματος")],
        "room" => [new("room_unavailable", "Μη διαθέσιμες ώρες αίθουσας")],
        _ => [new("unavailable", "Μη διαθέσιμες ώρες"), new("mandatory_off", "Απουσία από επιλεγμένες ώρες"), new("specific_period_off", "Αποφυγή συγκεκριμένων ωρών")]
    };
    private void RememberSubjectBaseline()
    {
        if (_createSubject.IsChecked == true) return;
        var id = SelectedId(_subject, "");
        _subjectBaselineId = id;
        _subjectBaseline = string.IsNullOrWhiteSpace(id) ? null : Find(Collection("subjects"), id)?.DeepClone() as JsonObject;
    }
    private void LoadSelectedRoomForSubjectRoom()
    {
        if (_createRoom.IsChecked == true) return;
        var id = SelectedId(_room, "");
        _roomBaselineId = id;
        _roomBaseline = string.IsNullOrWhiteSpace(id) ? null : Find(Collection("rooms"), id)?.DeepClone() as JsonObject;
        SchoolStructureTools.ClearAvailabilityGrid(_roomGrid);
        if (_roomBaseline is null) { _roomEnabled.IsChecked = true; return; }
        _roomEnabled.IsChecked = !_roomBaseline.ContainsKey("availability_enabled") || ScheduleData.B(_roomBaseline, "availability_enabled");
        foreach (var slot in ScheduleData.Objects(_roomBaseline["unavailable_slots"]))
        {
            var tag = S(slot, "day") + ":" + ScheduleData.I(slot, "period");
            foreach (var combo in _roomGrid.Children.OfType<AvailabilityCell>().Where(c => c.Tag?.ToString() == tag)) combo.SelectedItem = "blocked";
        }
    }
    private bool NameExists(string collection, string? name)
    {
        var value = (name ?? "").Trim();
        return value.Length > 0 && ScheduleData.Objects(_school()[collection]).Any(x => string.Equals(S(x, "name").Trim(), value, StringComparison.OrdinalIgnoreCase));
    }

    private static void EnsureUnchanged(string kind, string id, JsonObject? baseline, JsonObject current)
    {
        if (baseline is null || S(baseline, "id") != id) throw new InvalidOperationException(kind == "room" ? "Επίλεξε ξανά την αίθουσα πριν την αποθήκευση." : "Επίλεξε ξανά το μάθημα πριν την αποθήκευση.");
        if (!JsonNode.DeepEquals(baseline, current)) throw new InvalidOperationException(kind == "room" ? "Η αίθουσα άλλαξε όσο συμπλήρωνες τη φόρμα. Επίλεξέ την ξανά." : "Το μάθημα άλλαξε όσο συμπλήρωνες τη φόρμα. Επίλεξέ το ξανά.");
    }
    private static void AddLink(JsonArray links, ComboBox requirement, ComboBox order) { var id = SelectedId(requirement, ""); if (id.Length > 0) links.Add(new JsonObject { ["requirement_id"] = id, ["order"] = SelectedId(order, "either") }); }
    private static ComboBox OrderBox() => new() { ItemsSource = new[] { new EntityChoice("either", "Οποιαδήποτε σειρά"), new EntityChoice("before", "Αμέσως πριν"), new EntityChoice("after", "Αμέσως μετά") }, SelectedIndex = 0, Width = 170 };
    private static NumericUpDown Num(int min, int max, int value) => new() { Minimum = min, Maximum = max, Value = value, Width = 120 };
    private static WrapPanel Row(params Control[] controls) { var row = new WrapPanel { Orientation = Orientation.Horizontal }; foreach (var c in controls) { Ui.Detach(c); c.Margin = new Thickness(0, 0, 10, 8); row.Children.Add(c); } return row; }
    private static StackPanel Field(string label, Control input) { Ui.Detach(input); Avalonia.Automation.AutomationProperties.SetName(input, label); return new StackPanel { Spacing = 4, Children = { new TextBlock { Text = label }, input } }; }
    private static string SelectedId(ComboBox combo, string fallback) => combo.SelectedItem is EntityChoice choice ? choice.Id : combo.SelectedItem?.ToString() ?? fallback;
    private static string S(JsonNode? node, string key, string fallback = "") => node?[key]?.ToString() ?? fallback;
    private string EntityName(string collection, string id) => ScheduleData.Name(_school(), collection, id);
    private static string RequirementLabel(JsonObject school, JsonObject r) => $"{ScheduleData.Name(school, "teachers", S(r, "teacher_id"))} · {ScheduleData.Name(school, "subjects", S(r, "subject_id"))} · {ScheduleData.Name(school, "sections", S(r, "section_id"))}";
}
