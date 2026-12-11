using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public static partial class ConstraintTools
{
    private static readonly string[] ConstraintTypes =
    [
        "unavailable", "mandatory_off", "max_continuous_hours", "min_daily_hours", "max_daily_hours", "teacher_daily_hours_target", "max_gaps_per_week", "no_gaps_daily",
        "specific_period_off", "subject_unavailable", "section_unavailable", "room_unavailable", "room_required", "lab_required", "subject_spread",
        "avoid_last_period", "avoid_first_period", "max_daily_subject_repetition", "balance_daily_load", "prefer_consecutive_lab", "min_days_between_subject",
        "teacher_day_off", "section_early_finish", "teacher_fair_distribution", "teacher_max_period", "teacher_no_gaps", "teacher_avoid_first_period",
        "teacher_consecutive_subject", "teacher_break_after_consecutive", "teacher_section_day", "teacher_desired_gaps", "teacher_max_gaps", "teacher_start_period",
        "staff_no_overlap", "school_early_finish", "lesson_adjacency", "section_subject_sequence", "subject_set_daily_limit", "teacher_time_region_days"
    ];

    private static readonly string[] SolverBoolFields =
    [
        "enforce_teacher_conflicts", "enforce_section_conflicts", "enforce_room_conflicts", "enforce_assignment_coverage", "enforce_lab_compatibility",
        "enforce_max_continuous", "avoid_student_gaps", "enforce_teacher_daily_presence", "enforce_different_days_for_short_subjects",
        "optimize_teacher_gaps", "optimize_gap_fairness", "optimize_section_gaps", "optimize_fair_distribution", "optimize_daily_load_balance", "optimize_first_last_period_distribution"
    ];

    public static Control Build(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        return new StackPanel { Spacing = 12, Children = { Ui.Button("Νέος περιορισμός", async()=> await ConstraintWizardDialog.OpenAsync(services, school, reload, status)), RuleParser(services, reload, status), RelationRules(services, school, reload, status), ConsecutiveLessonTool(services, school, reload, status), AvailabilityTools(services, school, reload, status), WeightTools(services, school, reload, status), SolverRulesEditor(services, school, status), FetConnectionTools.Build(services) } };
    }

    public static string[] AllConstraintTypes() => ConstraintTypes;

    private static Control RuleParser(AppServices services, Func<Task> reload, Action<string> status)
    {
        var prompt = Ui.Box("Ο Γιώργος Παπαδόπουλος να μην έχει μάθημα 7η ώρα και τα εργαστήρια Πληροφορικής να μπαίνουν δίωρα συνεχόμενα.", true);
        return Ui.Card("Οδηγός κανόνων από φυσική γλώσσα", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Μετατρέπει οδηγίες σε αποθηκευμένους κανόνες και προτιμήσεις επίλυσης."),
                prompt,
                Ui.Button("Ανάλυση και εφαρμογή", async()=> { status(Result(await services.Engine.ControlAsync("parse-constraints-rules", new JsonObject { ["prompt"] = prompt.Text ?? "" }))); await reload(); })
            }
        });
    }


    private static Control RelationRules(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var type = new ComboBox { ItemsSource = new[] { new EntityChoice("lesson_adjacency", "Γειτνίαση μαθημάτων"), new EntityChoice("subject_set_daily_limit", "Ημερήσιο όριο ομάδας μαθημάτων"), new EntityChoice("teacher_time_region_days", "Όριο ημερών σε χρονική περιοχή") }, SelectedIndex = 0, Width = 270 };
        var anchor = new ComboBox { MinWidth = 360 };
        var linkA = new ComboBox { MinWidth = 300 }; var orderA = new ComboBox { ItemsSource = new[] { new EntityChoice("either", "Οποιαδήποτε σειρά"), new EntityChoice("before", "Αμέσως πριν"), new EntityChoice("after", "Αμέσως μετά") }, SelectedIndex = 0, Width = 170 };
        var linkB = new ComboBox { MinWidth = 300 }; var orderB = new ComboBox { ItemsSource = orderA.ItemsSource, SelectedIndex = 0, Width = 170 };
        var maxCount = Num(0, 12, 1); var maxDays = Num(0, 5, 1); var weight = Num(1, 100, 10); var hard = new CheckBox { Content = "Υποχρεωτικός", IsChecked = true };
        var slots = SchoolStructureTools.AvailabilityGrid(school, "allowed");
        var report = new ContentControl { Content = Ui.Secondary("Οι αποθηκευμένες σχέσεις θα εμφανιστούν εδώ μετά την εφαρμογή.") };
        ChoiceCheckList subjectChecks = new(Array.Empty<EntityChoice>(), Array.Empty<string>()), sectionChecks = new(Array.Empty<EntityChoice>(), Array.Empty<string>()), teacherChecks = new(Array.Empty<EntityChoice>(), Array.Empty<string>());
        void RefreshChoices()
        {
            var reqChoices = Objects(school()["teaching_requirements"]).Select(r => new EntityChoice(S(r, "id"), RequirementLabel(school(), r))).ToArray();
            anchor.ItemsSource = new[] { new EntityChoice("", "Επιλογή ανάθεσης") }.Concat(reqChoices).ToArray(); anchor.SelectedIndex = 0;
            linkA.ItemsSource = new[] { new EntityChoice("", "Επιλογή ανάθεσης") }.Concat(reqChoices).ToArray(); linkA.SelectedIndex = 0;
            linkB.ItemsSource = new[] { new EntityChoice("", "Επιλογή ανάθεσης") }.Concat(reqChoices).ToArray(); linkB.SelectedIndex = 0;
            subjectChecks = new ChoiceCheckList(ScheduleData.Choices(school(), "subjects"));
            sectionChecks = new ChoiceCheckList(ScheduleData.Choices(school(), "sections"));
            teacherChecks = new ChoiceCheckList(ScheduleData.Choices(school(), "teachers"));
        }
        RefreshChoices();
        var body = new StackPanel { Spacing = 10 };
        void Render()
        {
            body.Children.Clear();
            body.Children.Add(Ui.Secondary("Καταχώριση για γειτνίαση αναθέσεων, κοινό ημερήσιο όριο μαθημάτων και όριο ημερών σε συγκεκριμένες ώρες."));
            body.Children.Add(Row(Field("Τύπος", type), Field("Βάρος", weight), hard));
            var selected = SelectedId(type, "lesson_adjacency");
            if (selected == "lesson_adjacency")
            {
                body.Children.Add(Field("Κεντρική ανάθεση", anchor));
                body.Children.Add(Row(Field("Συνδέεται με", linkA), Field("Σειρά", orderA)));
                body.Children.Add(Row(Field("Δεύτερη σύνδεση", linkB), Field("Σειρά", orderB)));
                body.Children.Add(Ui.Secondary("Κάθε σύνδεση χρησιμοποιεί διαφορετική εμφάνιση της κεντρικής ανάθεσης."));
            }
            else if (selected == "subject_set_daily_limit")
            {
                body.Children.Add(new TextBlock { Text = "Μαθήματα" }); body.Children.Add(subjectChecks);
                body.Children.Add(new TextBlock { Text = "Τμήματα" }); body.Children.Add(sectionChecks);
                body.Children.Add(Field("Μέγιστο πλήθος ανά ημέρα", maxCount));
            }
            else
            {
                body.Children.Add(new TextBlock { Text = "Εκπαιδευτικοί" }); body.Children.Add(teacherChecks);
                body.Children.Add(Field("Χρονικές θέσεις", slots));
                body.Children.Add(Field("Μέγιστες ημέρες", maxDays));
            }
            body.Children.Add(Ui.Button("Προσθήκη σύνθετου κανόνα", async()=>
            {
                var kind = SelectedId(type, "lesson_adjacency");
                var current = await services.Store.LoadAsync();
                var constraints = current["constraints"] as JsonArray ?? new JsonArray();
                var rule = new JsonObject { ["id"] = "CTR_" + Guid.NewGuid().ToString("N")[..10].ToUpperInvariant(), ["scope"] = "global", ["constraint_type"] = kind, ["weight"] = (int)(weight.Value ?? 10), ["is_hard"] = hard.IsChecked == true, ["is_enabled"] = true };
                if (kind == "lesson_adjacency")
                {
                    rule["anchor_requirement_id"] = SelectedId(anchor, "");
                    var links = new JsonArray();
                    AddLink(links, linkA, orderA); AddLink(links, linkB, orderB);
                    rule["adjacency_links"] = links;
                }
                else if (kind == "subject_set_daily_limit")
                {
                    rule["subject_ids"] = subjectChecks.SelectedIds(); rule["section_ids"] = sectionChecks.SelectedIds(); rule["max_count"] = (int)(maxCount.Value ?? 1);
                }
                else
                {
                    rule["teacher_ids"] = teacherChecks.SelectedIds(); rule["time_slots"] = TimeSlotsFromGrid(slots); rule["max_days"] = (int)(maxDays.Value ?? 1);
                }
                constraints.Add(rule); current["constraints"] = constraints; await services.Store.SaveAsync(current); status("Προστέθηκε ο σύνθετος κανόνας."); report.Content = ReportView.Build(rule, school: school()); services.Refresh(); await reload();
            }));
            body.Children.Add(report);
        }
        type.SelectionChanged += (_, _) => Render();
        Render();
        return Ui.Card("Σχέσεις μαθημάτων και σύνθετοι κανόνες", body);
    }

    private static Control ConsecutiveLessonTool(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var teacher = new ComboBox { MinWidth = 240 };
        var subject = new ComboBox { MinWidth = 240 };
        var section = new ComboBox { MinWidth = 240 };
        var block = Num(2, 12, 2);
        var note = Ui.Secondary("Διάλεξε καταχωρημένη ανάθεση. Θα αποθηκευτεί κανόνας συνεχόμενων ωρών για το συγκεκριμένο μάθημα και τμήμα.");
        JsonObject? SelectedRequirement() => Objects(school()["teaching_requirements"]).FirstOrDefault(r => S(r, "teacher_id") == SelectedId(teacher, "") && S(r, "subject_id") == SelectedId(subject, "") && S(r, "section_id") == SelectedId(section, ""));
        void RefreshSubjects()
        {
            var teacherId = SelectedId(teacher, "");
            var ids = Objects(school()["teaching_requirements"]).Where(r => S(r, "teacher_id") == teacherId).Select(r => S(r, "subject_id")).Distinct().ToHashSet();
            subject.ItemsSource = ScheduleData.Choices(school(), "subjects").Where(c => ids.Contains(c.Id)).ToArray(); subject.SelectedIndex = 0; RefreshSections();
        }
        void RefreshSections()
        {
            var teacherId = SelectedId(teacher, ""); var subjectId = SelectedId(subject, "");
            var ids = Objects(school()["teaching_requirements"]).Where(r => S(r, "teacher_id") == teacherId && S(r, "subject_id") == subjectId).Select(r => S(r, "section_id")).Distinct().ToHashSet();
            section.ItemsSource = ScheduleData.Choices(school(), "sections").Where(c => ids.Contains(c.Id)).ToArray(); section.SelectedIndex = 0;
            if (SelectedRequirement() is { } req) { block.Maximum = Math.Max(2, I(req, "hours_per_week", 2)); block.Value = Math.Min((int)(block.Value ?? 2), (int)block.Maximum); }
        }
        void RefreshTeachers()
        {
            var ids = Objects(school()["teaching_requirements"]).Select(r => S(r, "teacher_id")).Distinct().ToHashSet();
            teacher.ItemsSource = ScheduleData.Choices(school(), "teachers").Where(c => ids.Contains(c.Id)).ToArray(); teacher.SelectedIndex = 0; RefreshSubjects();
        }
        teacher.SelectionChanged += (_, _) => RefreshSubjects(); subject.SelectionChanged += (_, _) => RefreshSections(); RefreshTeachers();
        return Ui.Card("Συνεχόμενες ώρες μαθήματος", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                note,
                Row(Field("Εκπαιδευτικός", teacher), Field("Μάθημα", subject), Field("Τμήμα", section), Field("Συνεχόμενες ώρες", block)),
                Ui.Secondary("Ο κανόνας υπερισχύει του γενικού κανόνα διασποράς για τη συγκεκριμένη ανάθεση."),
                Ui.Button("Προσθήκη", async()=>
                {
                    var req = SelectedRequirement();
                    if (req is null) { status("Επίλεξε πρώτα υπάρχουσα ανάθεση."); return; }
                    var exists = Objects(school()["constraints"]).Any(c => S(c,"constraint_type") == "teacher_consecutive_subject" && S(c,"teacher_id") == S(req,"teacher_id") && S(c,"subject_id") == S(req,"subject_id") && S(c,"section_id") == S(req,"section_id"));
                    if (exists) { status("Υπάρχει ήδη τέτοιος κανόνας για αυτή την ανάθεση."); return; }
                    var constraint = new JsonObject { ["scope"] = "teacher", ["constraint_type"] = "teacher_consecutive_subject", ["teacher_id"] = S(req,"teacher_id"), ["subject_id"] = S(req,"subject_id"), ["section_id"] = S(req,"section_id"), ["min_consecutive_periods"] = (int)(block.Value ?? 2), ["weight"] = 100, ["is_hard"] = true };
                    var result = await services.Engine.ControlAsync("apply-intent", new JsonObject { ["assistant_text"] = "Προσθήκη συνεχόμενων ωρών από φόρμα", ["needs_clarification"] = false, ["actions"] = new JsonArray { new JsonObject { ["action_type"] = "create_constraint", ["constraint"] = constraint } } });
                    status(Result(result)); services.Refresh(); await reload();
                })
            }
        });
    }

    private static Control AvailabilityTools(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var scope = new ComboBox { ItemsSource = new[] { new EntityChoice("teacher", "Εκπαιδευτικός"), new EntityChoice("subject", "Μάθημα"), new EntityChoice("section", "Τμήμα"), new EntityChoice("room", "Αίθουσα") }, SelectedIndex = 0, Width = 170 };
        var target = new ComboBox { MinWidth = 260 };
        var hard = new CheckBox { Content = "Οι αποκλεισμένες ώρες είναι υποχρεωτικές", IsChecked = true };
        var weight = new NumericUpDown { Minimum = 1, Maximum = 100, Value = 100, Width = 120 };
        var gapMode = new ComboBox { ItemsSource = new[] { new EntityChoice("none", "Δεν με ενδιαφέρει"), new EntityChoice("no_gaps", "Χωρίς κενά"), new EntityChoice("max_gaps", "Έως N κενά/μέρα") }, SelectedIndex = 0, Width = 190 };
        var gapMax = new NumericUpDown { Minimum = 0, Maximum = 6, Value = 1, Width = 100 };
        var grid = SchoolStructureTools.AvailabilityGrid(school, null);
        void LoadSelected()
        {
            if (target.SelectedItem is EntityChoice choice)
            {
                SchoolStructureTools.LoadAvailabilityGrid(grid, school(), SelectedId(scope, "teacher"), choice.Id);
                LoadGapPreference(school(), choice.Id, gapMode, gapMax);
            }
            else SchoolStructureTools.ClearAvailabilityGrid(grid);
        }
        void RefreshTarget()
        {
            var collection = SelectedId(scope, "teacher") switch { "subject" => "subjects", "section" => "sections", "room" => "rooms", _ => "teachers" };
            target.ItemsSource = ScheduleData.Choices(school(), collection);
            target.SelectedIndex = 0;
            LoadSelected();
        }
        scope.SelectionChanged += (_, _) => RefreshTarget();
        target.SelectionChanged += (_, _) => LoadSelected();
        RefreshTarget();
        return Ui.Card("Διαθεσιμότητα κανόνων", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Φορτώνει και αποθηκεύει τις απαγορευμένες ή υπό προϋποθέσεις ώρες για εκπαιδευτικό, μάθημα, τμήμα ή αίθουσα."),
                Row(new TextBlock{Text="Πεδίο"}, scope, new TextBlock{Text="Στόχος"}, target, hard, new TextBlock{Text="Βάρος"}, weight),
                Row(new TextBlock{Text="Προτίμηση κενών εκπαιδευτικού"}, gapMode, new TextBlock{Text="Μέγιστα/μέρα"}, gapMax),
                grid,
                Row(Ui.Button("Αποθήκευση διαθεσιμότητας", async()=> await Save(false)), Ui.Button("Καθαρισμός διαθεσιμότητας", async()=> await Save(true)))
            }
        });
        async Task Save(bool clear)
        {
            if (target.SelectedItem is not EntityChoice choice || string.IsNullOrWhiteSpace(choice.Id)) return;
            var payload = new JsonObject { ["scope"] = SelectedId(scope, "teacher"), ["target_id"] = choice.Id, ["grid"] = clear ? new JsonObject() : SchoolStructureTools.ReadAvailabilityGrid(grid), ["clear"] = clear, ["is_hard"] = hard.IsChecked == true, ["weight"] = (int)(weight.Value ?? 100) };
            var result = await services.Engine.ControlAsync("set-availability-grid", payload);
            if (SelectedId(scope, "teacher") == "teacher")
                result = await services.Engine.ControlAsync("set-teacher-gap-rule", new JsonObject { ["teacher_id"] = choice.Id, ["mode"] = SelectedId(gapMode, "none"), ["max_per_day"] = (int)(gapMax.Value ?? 1) });
            status(Result(result));
            services.Refresh();
            await reload();
            LoadSelected();
        }
    }

    private static Control WeightTools(AppServices services, Func<JsonObject> school, Func<Task> reload, Action<string> status)
    {
        var constraint = new ComboBox { MinWidth = 420 };
        var weight = new NumericUpDown { Minimum = 1, Maximum = 100, Value = 10, Width = 120 };
        var updateSchedule = new CheckBox { Content = "Να ενημερωθεί και το πρόγραμμα μετά τον έλεγχο", IsChecked = false };
        var proposalsPanel = new StackPanel { Spacing = 8 };
        var report = new ContentControl { Content = Ui.Secondary("Δεν έχουν υπολογιστεί προτάσεις βαρών.") };
        JsonObject? receipt = null;
        var proposalChecks = new Dictionary<string, CheckBox>();
        void Refresh()
        {
            constraint.ItemsSource = Objects(school()["constraints"]).Select(c => new EntityChoice(S(c, "id"), $"{S(c, "id")} · {ScopeLabel(S(c, "scope"))} · {TypeLabel(S(c, "constraint_type"))}")).ToArray();
            constraint.SelectedIndex = 0;
        }
        void RenderProposals(JsonObject result)
        {
            proposalChecks.Clear();
            proposalsPanel.Children.Clear();
            receipt = result["receipt"]?.DeepClone() as JsonObject;
            if (result["proposals"] is not JsonArray proposals || proposals.Count == 0)
            {
                proposalsPanel.Children.Add(Ui.Secondary("Δεν υπάρχουν προτεινόμενες αλλαγές για επιλογή."));
                return;
            }
            foreach (var proposal in proposals.OfType<JsonObject>())
            {
                var id = S(proposal, "constraint_id");
                if (string.IsNullOrWhiteSpace(id)) continue;
                var check = new CheckBox { Content = $"{S(proposal, "label", id)} · {S(proposal, "current_weight")} → {S(proposal, "suggested_weight")}", IsChecked = true };
                proposalChecks[id] = check;
                proposalsPanel.Children.Add(Ui.Card(id, new StackPanel
                {
                    Spacing = 6,
                    Children =
                    {
                        check,
                        Ui.Secondary(S(proposal, "explanation", "Η πρόταση επαληθεύτηκε με δοκιμαστική επίλυση.")),
                        new TextBlock { Text = "Πριν: " + MetricsText(proposal["before"] as JsonObject), TextWrapping = Avalonia.Media.TextWrapping.Wrap },
                        new TextBlock { Text = "Μετά: " + MetricsText(proposal["after"] as JsonObject), TextWrapping = Avalonia.Media.TextWrapping.Wrap }
                    }
                }));
            }
        }
        Refresh();
        return Ui.Card("Βάρη περιορισμών", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Προεπισκόπηση και εφαρμογή προτεινόμενων βαρών, με επιλογή των κανόνων που θα αλλάξουν."),
                Row(
                    Ui.Button("Υπολογισμός προτάσεων", async()=>
                    {
                        var result = await services.Engine.ControlAsync("recommend-constraint-weights", new JsonObject());
                        report.Content = ReportView.Build(result, school: school());
                        RenderProposals(result);
                        status(Result(result));
                    }),
                    Ui.Button("Εφαρμογή επιλεγμένων", async()=>
                    {
                        if (receipt is null) { status("Πρώτα υπολόγισε προτάσεις βαρών."); return; }
                        var selected = proposalChecks.Where(pair => pair.Value.IsChecked == true).Select(pair => JsonValue.Create(pair.Key)).ToArray<JsonNode?>();
                        if (selected.Length == 0) { status("Επίλεξε τουλάχιστον μία πρόταση."); return; }
                        var result = await services.Engine.ControlAsync("apply-constraint-weight-recommendations", new JsonObject { ["receipt"] = receipt.DeepClone(), ["selected_constraint_ids"] = new JsonArray(selected), ["update_schedule"] = updateSchedule.IsChecked == true });
                        report.Content = ReportView.Build(result, school: school());
                        status(Result(result));
                        await reload(); Refresh();
                    })
                ),
                updateSchedule,
                proposalsPanel,
                report,
                Row(new TextBlock{Text="Κανόνας"}, constraint, new TextBlock{Text="Βάρος"}, weight, Ui.Button("Ορισμός βάρους", async()=>
                {
                    if (constraint.SelectedItem is not EntityChoice c) return;
                    var result = await services.Engine.ControlAsync("set-constraint-weight", new JsonObject { ["constraint_id"] = c.Id, ["weight"] = (int)(weight.Value ?? 10) });
                    report.Content = ReportView.Build(result, school: school());
                    status(Result(result));
                    await reload(); Refresh();
                }))
            }
        });
    }

    public static Control SolverRulesEditor(AppServices services, Func<JsonObject> school, Action<string> status)
    {
        var checks = new Dictionary<string, CheckBox>();
        var rules = school()["solver_rules"] as JsonObject ?? new JsonObject();
        var boolPanel = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var field in SolverBoolFields)
        {
            var defaultValue = field is "optimize_gap_fairness" ? false : true;
            var check = new CheckBox { Content = Label(field), IsChecked = B(rules, field, defaultValue), Width = 270, Margin = new Thickness(0, 0, 8, 6) };
            checks[field] = check; boolPanel.Children.Add(check);
        }
        var maxContinuous = Num(1, 8, I(rules, "max_continuous_hours", 3));
        var fairness = Num(1, 100, I(rules, "gap_fairness_weight", 10));
        var savedBudget = I(rules, "solver_time_budget_seconds", 180);
        if (savedBudget is < 1 or > 3600) savedBudget = 180;
        var budgets = SolverSearchSettings.TimePresets.ToList();
        if (!budgets.Any(choice => choice.Id == savedBudget.ToString())) budgets.Add(new(savedBudget.ToString(), $"Προσαρμοσμένο ({savedBudget} δευτ.)"));
        var budget = new ComboBox { ItemsSource = budgets, SelectedItem = budgets.First(choice => choice.Id == savedBudget.ToString()), MinWidth = 180 };
        var workerChoices = new[] { 1, 2, 4, 8 }.Select(count => new EntityChoice(count.ToString(), count == 1 ? "1 worker" : $"{count} workers")).ToArray();
        var workers = new ComboBox { ItemsSource = workerChoices, SelectedItem = workerChoices.First(choice => choice.Id == WorkerChoice(I(rules, "solver_workers", 1)).ToString()), MinWidth = 180 };
        Avalonia.Automation.AutomationProperties.SetAutomationId(workers, "solver-workers");
        Avalonia.Automation.AutomationProperties.SetName(workers, "Παράλληλοι workers");
        Avalonia.Automation.AutomationProperties.SetAutomationId(budget, "solver-time-budget");
        return Ui.Card("Κανόνες επίλυσης", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Ρυθμίζει τους κανόνες επίλυσης, τις προτιμήσεις βελτίωσης, τον χρόνο αναζήτησης και τις παράλληλες εργασίες."),
                boolPanel,
                Row(Field("Μέγιστες συνεχόμενες ώρες", maxContinuous), Field("Βάρος ισορροπίας κενών", fairness)),
                Row(Field("Συνολικός χρόνος αναζήτησης", budget), Field("Παράλληλοι workers", workers)),
                Ui.Secondary("Ο επιλεγμένος χρόνος είναι κοινός για όλους τους workers και όλα τα στάδια. Ισχύει μετά την αποθήκευση των κανόνων Solver."),
                Ui.Button("Αποθήκευση κανόνων επίλυσης", async()=>
                {
                    var current = await services.Store.LoadAsync();
                    var next = current["solver_rules"]?.DeepClone() as JsonObject ?? new JsonObject();
                    foreach (var pair in checks) next[pair.Key] = pair.Value.IsChecked == true;
                    next["max_continuous_hours"] = (int)(maxContinuous.Value ?? 3);
                    next["gap_fairness_weight"] = (int)(fairness.Value ?? 10);
                    next["solver_time_budget_seconds"] = int.Parse(SelectedId(budget, "180"));
                    next["solver_workers"] = int.Parse(SelectedId(workers, "1"));
                    current["solver_rules"] = next;
                    await services.Store.SaveAsync(current);
                    status("Αποθηκεύτηκαν οι κανόνες επίλυσης."); services.Refresh();
                })
            }
        });
    }


    private static void AddLink(JsonArray links, ComboBox requirement, ComboBox order)
    {
        var id = SelectedId(requirement, "");
        if (!string.IsNullOrWhiteSpace(id)) links.Add(new JsonObject { ["requirement_id"] = id, ["order"] = SelectedId(order, "either") });
    }

    private static JsonArray TimeSlotsFromGrid(Grid grid)
    {
        var slots = new JsonArray();
        foreach (var combo in grid.Children.OfType<AvailabilityCell>().Where(c => c.SelectedItem?.ToString() != "allowed"))
        {
            var parts = (combo.Tag?.ToString() ?? "").Split(':');
            if (parts.Length == 2 && int.TryParse(parts[1], out var period)) slots.Add(new JsonObject { ["day"] = parts[0], ["period"] = period });
        }
        return slots;
    }

    private static string RequirementLabel(JsonObject school, JsonObject requirement)
    {
        var teacher = ScheduleData.Name(school, "teachers", S(requirement, "teacher_id"));
        var subject = ScheduleData.Name(school, "subjects", S(requirement, "subject_id"));
        var section = ScheduleData.Name(school, "sections", S(requirement, "section_id"));
        return $"{teacher} · {subject} · {section}";
    }

    private static void LoadGapPreference(JsonObject school, string teacherId, ComboBox mode, NumericUpDown max)
    {
        mode.SelectedIndex = 0; max.Value = 1;
        foreach (var rule in Objects(school["constraints"]))
        {
            if (S(rule, "teacher_id") != teacherId) continue;
            if (S(rule, "constraint_type") == "teacher_no_gaps") { Select(mode, "no_gaps"); return; }
            if (S(rule, "constraint_type") == "teacher_max_gaps") { Select(mode, "max_gaps"); max.Value = I(rule, "desired_gaps", 1); return; }
        }
    }

    private static string SelectedId(ComboBox combo, string fallback) => combo.SelectedItem is EntityChoice choice ? choice.Id : combo.SelectedItem?.ToString() ?? fallback;
    private static void Select(ComboBox combo, string id) { foreach (var item in combo.ItemsSource?.Cast<object>() ?? []) if (item is EntityChoice c && c.Id == id) { combo.SelectedItem = item; return; } combo.SelectedIndex = 0; }
    private static string ScopeLabel(string value) => value switch { "teacher" => "Εκπαιδευτικός", "subject" => "Μάθημα", "section" => "Τμήμα", "room" => "Αίθουσα", "global" => "Γενικός", _ => value };
    private static string TypeLabel(string value) => value.Replace('_', ' ');
    private static string MetricsText(JsonObject? metrics)
    {
        if (metrics is null) return "χωρίς στοιχεία";
        var keys = new[] { "total_gaps", "gap_range", "student_shortfall", "student_load_range", "teacher_load_deviation" };
        return string.Join(" · ", keys.Where(k => metrics[k] is not null).Select(k => $"{Label(k)}: {metrics[k]}")).Trim();
    }
    private static int WorkerChoice(int value) => value <= 1 ? 1 : value <= 2 ? 2 : value <= 4 ? 4 : 8;
    private static NumericUpDown Num(int min, int max, int value) => new() { Minimum = min, Maximum = max, Value = value, Width = 120 };
    private static StackPanel Row(params Control[] controls) { var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 10 }; foreach (var c in controls) { Ui.Detach(c); row.Children.Add(c); } return row; }
    private static StackPanel Field(string label, Control input) { Ui.Detach(input); return new() { Spacing = 4, Children = { new TextBlock { Text = label }, input } }; }
    private static JsonArray Csv(string? text) => new((text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Select(x => JsonValue.Create(x)).ToArray<JsonNode?>());
    private static JsonArray AdjacencyLinks(string? text)
    {
        var array = new JsonArray();
        foreach (var token in (text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var parts = token.Split(':', 2, StringSplitOptions.TrimEntries);
            if (parts.Length > 0 && parts[0].Length > 0) array.Add(new JsonObject { ["requirement_id"] = parts[0], ["order"] = parts.Length > 1 && parts[1].Length > 0 ? parts[1] : "either" });
        }
        return array;
    }
    private static JsonArray TimeSlots(string? text)
    {
        var array = new JsonArray();
        foreach (var token in (text ?? "").Split([',', ';', '\n'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var parts = token.Split(':', 2, StringSplitOptions.TrimEntries);
            if (parts.Length == 2 && int.TryParse(parts[1], out var period)) array.Add(new JsonObject { ["day"] = parts[0], ["period"] = period });
        }
        return array;
    }
    private static IEnumerable<JsonObject> Objects(JsonNode? node) => node is JsonArray a ? a.OfType<JsonObject>() : [];
    private static string S(JsonNode? node, string key, string fallback = "") => node?[key]?.ToString() ?? fallback;
    private static int I(JsonNode? node, string key, int fallback = 0) => int.TryParse(S(node, key), out var value) ? value : fallback;
    private static bool B(JsonNode? node, string key, bool fallback) => bool.TryParse(S(node, key), out var value) ? value : fallback;
    private static string Result(JsonObject result) => WorkspacePage.ResultMessage(result).Length > 0 ? WorkspacePage.ResultMessage(result) : "Η ενέργεια ολοκληρώθηκε.";
    private static string Label(string field) => field switch
    {
        "enforce_teacher_conflicts" => "Αποφυγή σύγκρουσης εκπαιδευτικών",
        "enforce_section_conflicts" => "Αποφυγή σύγκρουσης τμημάτων",
        "enforce_room_conflicts" => "Αποφυγή σύγκρουσης αιθουσών",
        "enforce_assignment_coverage" => "Κάλυψη όλων των αναθέσεων",
        "enforce_lab_compatibility" => "Συμβατότητα εργαστηρίων",
        "enforce_max_continuous" => "Μέγιστες συνεχόμενες ώρες",
        "avoid_student_gaps" => "Αποφυγή κενών μαθητών",
        "enforce_teacher_daily_presence" => "Ημερήσια παρουσία εκπαιδευτικού",
        "enforce_different_days_for_short_subjects" => "Διασπορά μικρών μαθημάτων",
        "optimize_teacher_gaps" => "Βελτίωση κενών εκπαιδευτικών",
        "optimize_gap_fairness" => "Δίκαιη κατανομή κενών",
        "optimize_section_gaps" => "Βελτίωση κενών τμημάτων",
        "optimize_fair_distribution" => "Δίκαιη κατανομή φόρτου",
        "optimize_daily_load_balance" => "Ισορροπία ημερήσιου φόρτου",
        "optimize_first_last_period_distribution" => "Ισορροπία πρώτης/τελευταίας ώρας",
        "total_gaps" => "Σύνολο κενών",
        "gap_range" => "Εύρος κενών",
        "student_shortfall" => "Έλλειμμα μαθητών",
        "student_load_range" => "Εύρος φόρτου τμημάτων",
        "teacher_load_deviation" => "Απόκλιση φόρτου εκπαιδευτικών",
        _ => field.Replace('_', ' ')
    };
}
