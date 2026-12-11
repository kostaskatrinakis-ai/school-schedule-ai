using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DutiesPage : WorkspacePage
{
    private readonly SemaphoreSlim _exclusionSave = new(1, 1);
    private readonly ContentControl _postForm = new();
    public DutiesPage(AppServices services) : base(services, "Εφημερίες", "Όρισε πόστα, πόσοι καθηγητές χρειάζονται και αν σπάει η μέρα στη μέση. Ο solver αναθέτει δίκαια όσους είναι στο σχολείο κάθε μέρα.") { }
    protected override async Task RenderAsync()
    {
        Body.Children.Clear(); Ui.Detach(_postForm); _postForm.Content = PostForm(null);
        Body.Children.Add(Ui.Card("Excel Εφημεριών", new StackPanel(), ExcelActionsMenu.Create("duties", Export, Import)));
        var posts = new StackPanel { Spacing = 10, Children = { _postForm, new Separator() } };
        foreach (var post in ScheduleData.Objects(School["duty_posts"]))
        {
            posts.Children.Add(NativeLayout.Row(Action($"{ScheduleData.S(post, "name")} · {ScheduleData.I(post, "required_teachers", 1)} καθηγητές", () => { _postForm.Content = PostForm(post); _postForm.BringIntoView(); return Task.CompletedTask; }), Action("Αφαίρεση πόστου", async () =>
            {
                if (!await Services.Dialogs.ConfirmAsync("Αφαίρεση πόστου", "Να αφαιρεθεί το πόστο και οι εφημερίες του;")) return;
                await SavePosts(new JsonArray(ScheduleData.Objects(School["duty_posts"]).Where(p => ScheduleData.S(p, "id") != ScheduleData.S(post, "id")).Select(p => p.DeepClone()).ToArray()));
            })));
        }
        if (!ScheduleData.Objects(School["duty_posts"]).Any()) posts.Children.Add(Ui.Secondary("Δεν έχουν οριστεί πόστα. Πρόσθεσε π.χ. «Αυλή», «Είσοδος», «Κυλικείο»."));
        posts.Children.Add(Action("Εκκαθάριση πόστων", async () => { if (await Services.Dialogs.ConfirmAsync("Εκκαθάριση πόστων", "Να διαγραφούν όλα τα πόστα και το πρόγραμμα εφημεριών;")) await SavePosts([]); }));
        Body.Children.Add(Card("Πόστα Εφημερίας", posts));
        var excluded = (School["duty_excluded_teacher_ids"] as JsonArray ?? []).Select(x => x!.ToString()).ToHashSet();
        var exclusions = new WrapPanel();
        foreach (var teacher in ScheduleData.Choices(School, "teachers"))
        {
            var check = new CheckBox { Content = teacher.Name, IsChecked = excluded.Contains(teacher.Id), Width = 240, Margin = new Thickness(0, 0, 10, 8) };
            check.IsCheckedChanged += async (_, _) => { if (check.IsChecked == true) excluded.Add(teacher.Id); else excluded.Remove(teacher.Id); check.IsEnabled = false; try { await _exclusionSave.WaitAsync(); try { var result = await Services.Engine.ControlAsync("set-duty-exclusions", new() { ["excluded_teacher_ids"] = new JsonArray(excluded.Select(id => JsonValue.Create(id)).ToArray<JsonNode?>()) }); if (result["status"]?.ToString() == "error") throw new InvalidOperationException(result["message"]?.ToString() ?? "Η αποθήκευση απέτυχε."); Services.Refresh(); } finally { _exclusionSave.Release(); } } catch (Exception ex) { await Services.Dialogs.ErrorAsync(ex.Message); } finally { check.IsEnabled = true; } };
            exclusions.Children.Add(check);
        }
        Body.Children.Add(Card("Εξαιρέσεις από Εφημερίες", new StackPanel { Spacing = 10, Children = { Ui.Secondary("Όσοι καθηγητές εξαιρεθούν δεν υπολογίζονται καθόλου στις εφημερίες."), Action("Εκκαθάριση εξαιρέσεων", async () => { if (await Services.Dialogs.ConfirmAsync("Εκκαθάριση εξαιρέσεων", "Να διαγραφούν όλες οι εξαιρέσεις εφημεριών;")) { await Command("set-duty-exclusions", new() { ["excluded_teacher_ids"] = new JsonArray() }); await ReloadAsync(); } }), exclusions } }));
        var generate = Action("Δημιουργία εφημεριών", async () => { await Command("generate-duties"); await ReloadAsync(); }); generate.IsEnabled = ScheduleData.Objects(School["duty_posts"]).Any(); generate.Classes.Add("primary");
        Body.Children.Add(Card("Ανάθεση", new StackPanel { Spacing = 10, Children = { NativeLayout.Row(generate, Action("Καθαρισμός", async () => { if (await Services.Dialogs.ConfirmAsync("Διαγραφή εφημεριών", "Να διαγραφούν όλες οι εφημερίες;")) { await Command("clear-duties"); await ReloadAsync(); } })), Ui.Secondary("Διαθέσιμοι θεωρούνται όσοι καθηγητές έχουν μάθημα εκείνη τη μέρα. Η ανάθεση μοιράζεται δίκαια· μετά μπορείς να αλλάξεις χειροκίνητα.") } }));
        var summary = (await Services.Engine.ControlAsync("duty-summary"))["duty_summary"] as JsonObject;
        if (summary is not null)
        {
            var loads = new WrapPanel();
            foreach (var row in ScheduleData.Objects(summary["per_teacher"])) loads.Children.Add(new Border { Classes = { "inset" }, Padding = new Thickness(10, 6), Margin = new Thickness(0, 0, 8, 6), CornerRadius = new CornerRadius(9), Child = NativeLayout.Cell(ScheduleData.S(row, "teacher_name") + " · " + ScheduleData.S(row, "count")) });
            Body.Children.Add(Card("Φόρτος Εφημεριών", new StackPanel { Spacing = 12, Children = { NativeLayout.Stats(("Εφημερίες ανά καθηγητή", ScheduleData.S(summary, "weekly_target_per_teacher")), ("Διαθέσιμοι καθηγητές", ScheduleData.S(summary, "eligible_teacher_count")), ("Ακάλυπτες θέσεις", ScheduleData.S(summary, "uncovered_positions"))), Ui.Secondary("Κατανομή ανά καθηγητή"), loads } }));
        }
        if (ScheduleData.Objects(School["duty_assignments"]).Any()) { Body.Children.Add(Card("Πρόγραμμα Εφημεριών", DutyTable(false))); Body.Children.Add(Card("Εφημερίες ανά Καθηγητή", DutyTable(true))); }
    }
    private Control PostForm(JsonObject? original)
    {
        var name = Ui.Box(ScheduleData.S(original, "name")); name.Watermark = "Όνομα πόστου"; name.Width = 260; Avalonia.Automation.AutomationProperties.SetAutomationId(name, "duty-post-name"); Avalonia.Automation.AutomationProperties.SetName(name, "Όνομα πόστου");
        var count = new NumericUpDown { Minimum = 1, Maximum = 20, Value = ScheduleData.I(original, "required_teachers", 1), Width = 110 };
        var split = new ToggleSwitch { Content = "Σπάσιμο στη μέση", IsChecked = ScheduleData.B(original, "split_enabled") };
        var period = new NumericUpDown { Minimum = 1, Maximum = Math.Max(1, ScheduleData.Periods(School) - 1), Value = ScheduleData.I(original, "split_after_period", 3), Width = 110 };
        var splitLabel = Ui.Secondary("");
        void Update() { period.IsVisible = splitLabel.IsVisible = split.IsChecked == true; splitLabel.Text = $"1η βάρδια: ώρες 1–{period.Value} · 2η: {period.Value + 1}–{ScheduleData.Periods(School)}"; }
        split.IsCheckedChanged += (_, _) => Update(); period.ValueChanged += (_, _) => Update(); Update();
        var save = Action(original is null ? "Προσθήκη" : "Αποθήκευση αλλαγών", async () =>
        {
            var id = ScheduleData.S(original, "id", "DUTY_" + Guid.NewGuid().ToString("N")[..10]);
            var posts = new JsonArray(ScheduleData.Objects(School["duty_posts"]).Where(p => ScheduleData.S(p, "id") != id).Select(p => p.DeepClone()).ToArray());
            posts.Add(new JsonObject { ["id"] = id, ["name"] = name.Text?.Trim(), ["required_teachers"] = (int)(count.Value ?? 1), ["split_enabled"] = split.IsChecked == true, ["split_after_period"] = (int)(period.Value ?? 3) }); await SavePosts(posts);
        });
        save.Classes.Add("primary"); name.TextChanged += (_, _) => save.IsEnabled = !string.IsNullOrWhiteSpace(name.Text); save.IsEnabled = !string.IsNullOrWhiteSpace(name.Text);
        var body = new StackPanel { Spacing = 10, Children = { NativeLayout.Row(name, Field("Καθηγητές", count)), NativeLayout.Row(split, period, splitLabel), save } };
        if (original is not null) body.Children.Add(Action("Ακύρωση επεξεργασίας", () => { _postForm.Content = PostForm(null); return Task.CompletedTask; })); return body;
    }
    private async Task SavePosts(JsonArray posts) { var result = await Command("bulk-save-duty-posts", new() { ["duty_posts"] = posts, ["expected_revision"] = School["_native_expected_revision"]?.DeepClone() }); if (ScheduleData.S(result, "status") == "error") throw new InvalidOperationException(ResultMessage(result)); await ReloadAsync(); }
    private async Task Export() { var path = await Services.Dialogs.SaveFileAsync("Εξαγωγή εφημεριών", "duties.xlsx", ["*.xlsx"]); if (path is not null) await Command("export-excel", new() { ["kind"] = "duties", ["output_path"] = path }); }
    private async Task Import() { var path = await Services.Dialogs.OpenFileAsync("Εισαγωγή Πόστων Εφημερίας από Excel", ["*.xlsx"]); if (path is not null) { await Command("import-excel", new() { ["kind"] = "duties", ["input_path"] = path }); await ReloadAsync(); } }
}
