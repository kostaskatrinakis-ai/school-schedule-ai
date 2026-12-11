using Avalonia.Controls;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed class CodexSettingsControl : UserControl
{
    private readonly AppServices _services;
    private readonly TextBlock _status = Ui.Secondary("Έλεγχος σύνδεσης…");
    private readonly ComboBox _model = new() { MinWidth = 220 };
    private readonly ComboBox _effort = new() { MinWidth = 160 };
    private readonly ComboBox _tier = new() { MinWidth = 160 };
    private readonly TextBlock _creditNote = Ui.Secondary("Η γρήγορη εκτέλεση καταναλώνει περισσότερα credits του λογαριασμού σου.");
    private readonly Button _login, _logout, _refreshModels;
    private JsonObject[] _models = [];
    private bool _loading, _authenticated;
    public CodexSettingsControl(AppServices services)
    {
        _services = services;
        _login = Ui.Button("Σύνδεση OpenAI", () => Account("login")); _logout = Ui.Button("Αποσύνδεση από το School Schedule AI", () => Account("logout"));
        _refreshModels = Ui.Button("Ανανέωση διαθέσιμων μοντέλων", Models);
        Content = new StackPanel { Spacing = 12, Children = { _status, NativeLayout.Row(_login, Ui.Button("Έλεγχος σύνδεσης", () => Account("status")), _logout), new Separator(), NativeLayout.Row(Field("Μοντέλο", _model), _refreshModels), NativeLayout.Row(Field("Συλλογισμός", _effort), Field("Ταχύτητα", _tier)), _creditNote } };
        _model.SelectionChanged += (_, _) => { if (_loading) return; Save("model", _model); Options(); };
        _effort.SelectionChanged += (_, _) => { if (!_loading) Save("reasoning_effort", _effort); };
        _tier.SelectionChanged += (_, _) => { if (!_loading) Save("service_tier", _tier); _creditNote.IsVisible = Selected(_tier) is "fast" or "priority"; };
        Defaults(); AttachedToVisualTree += async (_, _) => { try { await Account("status"); } catch (Exception ex) { _status.Text = ex.Message; } };
    }
    private static Control Field(string label, Control input) { Avalonia.Automation.AutomationProperties.SetName(input, label); return new StackPanel { Spacing = 5, Children = { new TextBlock { Text = label }, input } }; }
    private static string Selected(ComboBox box) => (box.SelectedItem as EntityChoice)?.Id ?? "";
    private void Save(string key, ComboBox box) => _services.Preferences.Set("assistant." + key, Selected(box));
    private void Set(ComboBox box, IEnumerable<EntityChoice> choices, string key)
    {
        var saved = _services.Preferences.Get("assistant." + key, ""); var items = choices.DistinctBy(c => c.Id).ToList();
        if (saved.Length > 0 && items.All(c => c.Id != saved)) items.Add(new(saved, saved + " · Μη διαθέσιμο"));
        box.ItemsSource = items; box.SelectedItem = items.FirstOrDefault(c => c.Id == saved) ?? items.First();
    }
    private void Defaults() { _loading = true; Set(_model, [new("", "Αυτόματο")], "model"); Set(_effort, [new("", "Αυτόματος")], "reasoning_effort"); Set(_tier, [new("", "Κανονική")], "service_tier"); _loading = false; _creditNote.IsVisible = Selected(_tier) is "fast" or "priority"; Enable(); }
    private void Enable() { _login.IsEnabled = !_authenticated; _logout.IsEnabled = _model.IsEnabled = _effort.IsEnabled = _refreshModels.IsEnabled = _authenticated; _tier.IsEnabled = _authenticated && (_tier.ItemsSource?.Cast<object>().Count() ?? 0) > 1; }
    private async Task Account(string command)
    {
        var result = await _services.Engine.CodexAsync(command); _authenticated = ScheduleData.B(result, "authenticated");
        _status.Text = (_authenticated ? "Συνδεδεμένο" : "Δεν υπάρχει ενεργή σύνδεση") + "\n" + WorkspacePage.ResultMessage(result); Enable();
        if (_authenticated) await Models();
    }
    private async Task Models()
    {
        var result = await _services.Engine.CodexAsync("models"); _models = ScheduleData.Objects(result["models"] ?? result["data"]).ToArray();
        _loading = true; Set(_model, new[] { new EntityChoice("", "Αυτόματο") }.Concat(_models.Select(m => new EntityChoice(ScheduleData.S(m, "id", ScheduleData.S(m, "model")), ScheduleData.S(m, "display_name", ScheduleData.S(m, "id"))))), "model"); _loading = false; Options();
        var message = WorkspacePage.ResultMessage(result); if (message.Length > 0) _status.Text = message;
    }
    private void Options()
    {
        var selected = _models.FirstOrDefault(m => ScheduleData.S(m, "id") == Selected(_model)) ?? _models.FirstOrDefault(m => ScheduleData.B(m, "is_default"));
        _loading = true;
        Set(_effort, new[] { new EntityChoice("", "Αυτόματος") }.Concat((selected?["supported_reasoning_efforts"] as JsonArray ?? []).Select(e => new EntityChoice(e?.ToString() ?? "", e?.ToString() ?? ""))), "reasoning_effort");
        Set(_tier, new[] { new EntityChoice("", "Κανονική") }.Concat((selected?["service_tiers"] as JsonArray ?? []).Select(t => t is JsonObject obj ? new EntityChoice(ScheduleData.S(obj, "id"), ScheduleData.S(obj, "name", ScheduleData.S(obj, "id"))) : new EntityChoice(t?.ToString() ?? "", t?.ToString() ?? ""))), "service_tier");
        _loading = false; Enable();
    }
}
