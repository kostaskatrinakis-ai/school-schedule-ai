using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using static SchoolScheduleAI.ViewModels.Pages.ScheduleData;

namespace SchoolScheduleAI.Views.Pages;

/// <summary>One entry per pupil path. The engine constructs and validates all linked groups.</summary>
public sealed class GelGroupsDialog : Window
{
    private sealed record Plan(string Grade, string Kind, string Label, JsonObject? Data = null)
    {
        public override string ToString() => Label;
    }
    private sealed record Row(ComboBox Track, TextBox Name, TextBox Shared, Dictionary<string, TextBox> Members);
    private readonly JsonObject _school;
    private readonly Dictionary<string, HashSet<string>> _used = [];
    private readonly string _revision;
    private readonly Func<JsonObject, Task<JsonObject>> _execute;
    private readonly Func<string, string, Task<bool>> _confirm;
    private readonly ComboBox _plan = new() { HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly WrapPanel _sections = new();
    private readonly StackPanel _rows = new() { Spacing = 12 };
    private readonly TextBlock _hint = Ui.Secondary("");
    private readonly TextBlock _status = Ui.Secondary("");
    private readonly Dictionary<string, CheckBox> _checks = [];
    private readonly List<Row> _groups = [];
    private readonly StackPanel _body = new() { Spacing = 12 };
    private readonly Button _save, _preview, _remove, _add;
    private Plan Active => (Plan)_plan.SelectedItem!;
    private bool _busy, _closing, _asking;
    private string? _reviewed, _baseline;
    private bool Dirty => _baseline != null && _baseline != Payload().ToJsonString();

    public static Control GroupsCard(AppServices services, JsonObject school, Func<Task> reload, Func<Task<bool>> mayReload)
    {
        var button = Ui.Button("Διαχείριση ομάδων ΓΕΛ", async () =>
        {
            if (!await mayReload()) return;
            if (await ShowAsync(services, school)) await reload();
        });
        var bases = Objects(school["sections"]).Count(x => !B(x, "is_teaching_group"));
        button.IsEnabled = bases > 0;
        return Ui.Card("Ομάδες ΓΕΛ", new StackPanel { Spacing = 9, Children =
        {
            Ui.Secondary(bases == 0 ? "Πρόσθεσε πρώτα βασικά τμήματα και πλήθος μαθητών. Έπειτα όρισε τις ομάδες."
                : "Χώρισε μαθητές ενός ή περισσότερων τμημάτων ανά προσανατολισμό, ξένη γλώσσα ή Θρησκευτικά / Ηθική. Οι παράλληλες ώρες συνδέονται αυτόματα."),
            button
        } });
    }

    public static async Task<bool> ShowAsync(AppServices services, JsonObject school, JsonObject? selected = null)
    {
        var data = await services.Engine.ControlAsync("gel-plans", new());
        if (S(data, "status") != "ok" || data["plans"] is not JsonArray)
            throw new InvalidOperationException(WorkspacePage.ResultMessage(data));
        var revision = S(data, "expected_revision", S(school, "_native_expected_revision"));
        if (revision != S(school, "_native_expected_revision"))
            throw new InvalidOperationException("Άλλαξαν τα τμήματα. Άνοιξε ξανά τη σελίδα «Τμήματα & Δομή».");
        var dialog = new GelGroupsDialog(school, data, p => services.Engine.ControlAsync("gel-groups", p), services.Dialogs.ConfirmAsync, selected);
        if (!await dialog.ShowFittedDialogAsync<bool>(services.Dialogs.Owner!)) return false;
        services.Refresh();
        return true;
    }

    public GelGroupsDialog(JsonObject school, JsonObject plans, Func<JsonObject, Task<JsonObject>> execute,
        Func<string, string, Task<bool>> confirm, JsonObject? selected = null)
    {
        _school = school;
        _revision = S(plans, "expected_revision", S(school, "_native_expected_revision"));
        _execute = execute;
        _confirm = confirm;
        Title = "Ομάδες Γενικού Λυκείου";
        Width = 980;
        Height = 800;
        MinWidth = 480;
        MinHeight = 440;
        _preview = Ui.Button("Έλεγχος και προεπισκόπηση", () => SubmitAsync(true));
        _save = Ui.Button("Αποθήκευση ομάδων", () => SubmitAsync(false));
        _save.Classes.Add("primary");
        _remove = Ui.Button("Διαγραφή κατανομής", DeleteAsync);
        _add = Ui.Button("Προσθήκη ομάδας", () => { AddRow(); return Task.CompletedTask; });
        var reset = Ui.Button("Αναίρεση αλλαγών", async () =>
        {
            if (!Dirty || await _confirm("Αναίρεση", "Να επανέλθει η αρχική κατανομή;")) LoadPlan();
        });
        var choices = PlanChoices().ToArray();
        if (choices.Length == 0)
            throw new InvalidOperationException("Χρειάζονται βασικά τμήματα με τάξη Α΄, Β΄ ή Γ΄.");
        _plan.ItemsSource = choices;
        _plan.SelectedItem = selected == null ? choices[0] : choices.FirstOrDefault(c =>
            c.Data != null && S(selected, "id").StartsWith($"GEL_{c.Kind}_", StringComparison.Ordinal) &&
            (c.Data["section_ids"] as JsonArray ?? []).Select(id => id?.ToString()).ToHashSet()
                .SetEquals((selected["member_section_ids"] as JsonArray ?? []).Select(id => id?.ToString())))
            ?? throw new InvalidOperationException("Η σύνθεση της ομάδας έχει αλλάξει. Έλεγξε τις αποθηκευμένες κατανομές.");
        AutomationProperties.SetAutomationId(_plan, "gel-plan");
        _plan.SelectionChanged += (_, _) => LoadPlan();
        _body.Children.Add(NativeLayout.Intro("Κατανομή μαθητών", "Επίλεξε αποθηκευμένη ή νέα κατανομή. Χρησιμοποίησε τους ίδιους ανώνυμους αριθμούς μαθητών σε όλες τις ομάδες κάθε τμήματος."));
        _body.Children.Add(_plan);
        _body.Children.Add(_hint);
        _body.Children.Add(_sections);
        _body.Children.Add(Ui.Secondary("Δήλωσε κάθε μαθητή μία φορά ανά τμήμα, π.χ. 1-8, 12, 15. Άφησε κενό όπου κανένας μαθητής δεν συμμετέχει. Αφαίρεσε τις ομάδες που δεν λειτουργούν."));
        _body.Children.Add(_rows);
        _body.Children.Add(NativeLayout.Row(_add, reset, _remove));
        var cancel = Ui.Button("Κλείσιμο", () => { Close(false); return Task.CompletedTask; });
        var footer = new StackPanel { Spacing = 8, Children =
        {
            new ScrollViewer { MaxHeight = 115, Content = _status },
            NativeLayout.Row(cancel, _preview, _save)
        } };
        Grid.SetRow(footer, 1);
        Content = new Grid { Margin = new Thickness(22), RowDefinitions = new RowDefinitions("*,Auto"),
            RowSpacing = 12, Children = { Ui.Scroller(_body), footer } };
        Closing += async (_, e) =>
        {
            if (_closing) return;
            if (_busy || _asking) { e.Cancel = true; return; }
            if (!Dirty) return;
            e.Cancel = true;
            _asking = true;
            try
            {
                if (await _confirm("Μη αποθηκευμένη κατανομή", "Να απορριφθούν οι αλλαγές στις ομάδες;"))
                {
                    _closing = true;
                    Close(false);
                }
            }
            finally { _asking = false; }
        };
        LoadPlan();

        IEnumerable<Plan> PlanChoices()
        {
            var choices = new[] {
                new Plan("2","orientation","Β΄ · Προσανατολισμός"),
                new Plan("3","orientation","Γ΄ · Προσανατολισμός"),
                new Plan("1","language","Α΄ · Δεύτερη ξένη γλώσσα"),
                new Plan("2","language","Β΄ · Δεύτερη ξένη γλώσσα"),
                new Plan("1","religion","Α΄ · Θρησκευτικά / Ηθική"),
                new Plan("2","religion","Β΄ · Θρησκευτικά / Ηθική"),
                new Plan("3","religion","Γ΄ · Θρησκευτικά / Ηθική")
            };
            foreach (var plan in Objects(plans["plans"]))
            {
                var choice = choices.FirstOrDefault(x => x.Grade == S(plan, "grade") && x.Kind == S(plan, "kind"));
                if (choice == null) continue;
                var ids = (plan["section_ids"] as JsonArray ?? []).Select(id => id!.ToString()).ToArray();
                if (!_used.TryGetValue(choice.Kind, out var used)) _used[choice.Kind] = used = [];
                used.UnionWith(ids);
                var names = ids.Select(id => ScheduleData.Name(school, "sections", id));
                yield return choice with { Label = choice.Label + " · " + string.Join(", ", names), Data = plan };
            }
            foreach (var choice in choices.Where(c => Bases(c.Grade).Any(s => Available(c, s))))
                yield return choice with { Label = "Νέα · " + choice.Label };
        }
    }

    private bool Available(Plan plan, JsonObject section) =>
        !_used.TryGetValue(plan.Kind, out var used) || !used.Contains(S(section, "id"));

    private IEnumerable<JsonObject> Bases(string grade) => Objects(_school["sections"]).Where(s =>
        !B(s, "is_teaching_group") && (S(s, "grade").Trim().ToUpperInvariant().TrimEnd('΄', '’', '\'', 'ʹ') switch
        {
            "Α" or "A" => "1", "Β" or "B" => "2", "Γ" or "C" or "G" => "3", var x => x
        }) == grade);

    private EntityChoice[] Tracks() => Active.Kind switch
    {
        "language" => [new("french", "Γαλλικά"), new("german", "Γερμανικά")],
        "religion" => [new("religion", "Θρησκευτικά"), new("ethics", "Ηθική")],
        _ when Active.Grade == "2" => [new("humanities", "Ανθρωπιστικών"), new("science", "Θετικών")],
        _ => [new("humanities", "Ανθρωπιστικών"), new("science", "Θετικών"),
            new("health", "Υγείας"), new("economics", "Οικονομίας και Πληροφορικής")]
    };

    private void LoadPlan()
    {
        _baseline = null;
        _reviewed = null;
        _checks.Clear();
        _sections.Children.Clear();
        _rows.Children.Clear();
        _groups.Clear();
        _hint.Text = Active.Kind switch
        {
            "language" => Active.Grade == "1" ? "2 ώρες την εβδομάδα" : "1 ώρα την εβδομάδα",
            "religion" => Active.Grade == "3" ? "1 ώρα την εβδομάδα" : "2 ώρες την εβδομάδα",
            _ when Active.Grade == "2" => "5 ώρες ανά ομάδα προσανατολισμού.",
            _ => "18 ώρες προσανατολισμού και 2 ώρες Ιστορίας ή Μαθηματικών γενικής παιδείας. Για κοινή Φυσική, Χημεία και Ιστορία ΓΠ, συμπλήρωσε το ίδιο όνομα στο πεδίο «Κοινή διδασκαλία» των ομάδων Θετικών και Υγείας."
        };
        var existing = Active.Data;
        var ids = (existing?["section_ids"] as JsonArray ?? []).Select(id => id?.ToString()).ToHashSet();
        foreach (var section in Bases(Active.Grade))
        {
            var id = S(section, "id");
            if (existing == null ? !Available(Active, section) : !ids.Contains(id)) continue;
            var check = new CheckBox { Content = $"{S(section, "name")} · {I(section, "count")} μαθητές",
                Margin = new Thickness(0, 0, 18, 0), IsChecked = true, IsEnabled = existing == null };
            _checks[id] = check;
            check.IsCheckedChanged += (_, _) =>
            {
                foreach (var group in _groups) ((Control)group.Members[id].Parent!).IsVisible = check.IsChecked == true;
                Changed();
            };
            _sections.Children.Add(check);
        }
        if (existing == null)
            foreach (var track in Tracks()) AddRow(null, track.Id);
        else
            foreach (var group in Objects(existing["groups"])) AddRow(group);
        _remove.IsVisible = existing != null;
        _baseline = Payload().ToJsonString();
        Changed();
    }

    private static StackPanel Field(string title, Control input)
    {
        AutomationProperties.SetName(input, title);
        return new StackPanel { Spacing = 4, Children = { Ui.Secondary(title), input } };
    }

    private void AddRow(JsonObject? existing = null, string? initial = null)
    {
        var choices = Tracks();
        var track = new ComboBox { ItemsSource = choices, Width = 240,
            SelectedItem = choices.FirstOrDefault(x => x.Id == (initial ?? S(existing, "track"))) ?? choices.First() };
        var title = Active.Grade switch { "1" => "Α΄", "2" => "Β΄", _ => "Γ΄" };
        string DefaultName()
        {
            var prefix = title + " " + track.SelectedItem + " ";
            var used = Objects(_school["sections"]).Select(s => S(s, "name"))
                .Concat(_groups.Select(g => g.Name.Text)).ToHashSet(StringComparer.OrdinalIgnoreCase);
            var index = 1;
            while (used.Contains(prefix + index)) index++;
            return prefix + index;
        }
        var automatic = DefaultName();
        var name = Ui.Box(S(existing, "name", automatic));
        name.Width = 265;
        var shared = Ui.Box(S(existing, "shared"));
        shared.Width = 160;
        var sharedField = Field("Κοινή διδασκαλία", shared);
        void Shared() => sharedField.IsVisible = Active.Grade == "3" && Active.Kind == "orientation" &&
            (track.SelectedItem as EntityChoice)?.Id is "science" or "health";
        Shared();
        var members = new Dictionary<string, TextBox>();
        var row = new Row(track, name, shared, members);
        var body = new StackPanel { Spacing = 4 };
        var remove = Ui.Button("Αφαίρεση", () =>
        {
            _groups.Remove(row);
            _rows.Children.Remove(body);
            Changed();
            return Task.CompletedTask;
        });
        body.Children.Add(NativeLayout.Row(Field("Κατηγορία", track), Field("Όνομα ομάδας", name), sharedField, remove));
        var boxes = new List<Control>();
        foreach (var (id, check) in _checks)
        {
            var input = Ui.Box(existing?["members"]?[id]?.ToString() ?? "");
            input.Width = 175;
            input.Watermark = "π.χ. 1-6, 8";
            input.TextChanged += (_, _) => Changed();
            members[id] = input;
            var box = Field(ScheduleData.Name(_school, "sections", id), input);
            box.IsVisible = check.IsChecked == true;
            boxes.Add(box);
        }
        body.Children.Add(NativeLayout.Row(boxes.ToArray()));
        body.Children.Add(new Separator());
        name.TextChanged += (_, _) => Changed();
        shared.TextChanged += (_, _) => Changed();
        track.SelectionChanged += (_, _) =>
        {
            if (existing == null && name.Text == automatic) name.Text = automatic = DefaultName();
            Shared();
            Changed();
        };
        _groups.Add(row);
        _rows.Children.Add(body);
        Changed();
    }

    private JsonObject Payload()
    {
        var ids = _checks.Where(pair => pair.Value.IsChecked == true).Select(pair => pair.Key).ToArray();
        var groups = new JsonArray();
        foreach (var row in _groups)
        {
            var members = new JsonObject();
            foreach (var id in ids) members[id] = row.Members[id].Text?.Trim() ?? "";
            groups.Add(new JsonObject { ["name"] = row.Name.Text?.Trim(),
                ["track"] = (row.Track.SelectedItem as EntityChoice)?.Id,
                ["members"] = members, ["shared"] = row.Shared.Parent is Control { IsVisible: true } ? row.Shared.Text?.Trim() : "" });
        }
        return new JsonObject { ["kind"] = Active.Kind, ["grade"] = Active.Grade,
            ["section_ids"] = new JsonArray(ids.Select(id => (JsonNode?)JsonValue.Create(id)).ToArray()),
            ["groups"] = groups, ["expected_revision"] = _revision };
    }

    private void Changed()
    {
        if (_baseline == null || _busy) return;
        var json = Payload().ToJsonString();
        if (json != _reviewed)
        {
            _reviewed = null;
            _status.Text = json == _baseline ? "" : "Έλεγξε την κατανομή πριν από την αποθήκευση. Για αλλαγή σχεδίου επίλεξε αναίρεση.";
        }
        _plan.IsEnabled = json == _baseline;
        _preview.IsEnabled = _groups.Count > 0 && _checks.Values.Any(c => c.IsChecked == true);
        _save.IsEnabled = _reviewed != null;
        _remove.IsEnabled = json == _baseline;
    }

    private async Task SubmitAsync(bool preview)
    {
        if (_busy) return;
        var payload = Payload();
        var submitted = payload.ToJsonString();
        if (!preview && _reviewed != submitted) return;
        if (preview) payload["preview"] = true;
        await RequestAsync(payload, preview ? submitted : null);
    }

    private async Task DeleteAsync()
    {
        if (_busy || Dirty || Active.Data == null ||
            !await _confirm("Διαγραφή κατανομής", $"Να αφαιρεθούν οι ομάδες της κατανομής «{Active.Label}»; Η διαγραφή επιτρέπεται μόνο χωρίς αναθέσεις.")) return;
        var payload = Payload();
        payload["remove"] = true;
        await RequestAsync(payload, null);
    }

    private async Task RequestAsync(JsonObject payload, string? review)
    {
        _busy = true;
        _body.IsEnabled = _save.IsEnabled = _preview.IsEnabled = false;
        _status.Text = review == null ? "Αποθήκευση…" : "Έλεγχος κατανομής…";
        _reviewed = null;
        var saved = false;
        try
        {
            var result = await _execute(payload);
            if (S(result, "status") != "ok" || result["errors"] is JsonArray { Count: > 0 })
                throw new InvalidOperationException(WorkspacePage.ResultMessage(result));
            if (review != null)
            {
                if (result["group_names"] is not JsonArray { Count: > 0 } names)
                    throw new InvalidOperationException("Δεν επιστράφηκαν ομάδες για προεπισκόπηση.");
                _status.Text = "Ομάδες που θα δημιουργηθούν\n" + string.Join(" · ", names.Select(n => n?.ToString()));
                _reviewed = review;
            }
            else if (B(result, "saved")) saved = true;
            else throw new InvalidOperationException("Η αποθήκευση δεν ολοκληρώθηκε.");
        }
        catch (Exception ex) { _status.Text = ex.Message; }
        finally
        {
            _busy = false;
            _body.IsEnabled = _preview.IsEnabled = true;
            _save.IsEnabled = _reviewed != null;
        }
        if (saved) { _closing = true; Close(true); }
    }
}
