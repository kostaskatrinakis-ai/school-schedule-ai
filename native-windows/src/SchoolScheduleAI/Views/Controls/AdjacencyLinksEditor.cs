using System.Text.Json.Nodes;
using Avalonia.Controls;
using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Views.Controls;

public sealed class AdjacencyLinksEditor : StackPanel
{
    private readonly EntityChoice[] _choices;
    private readonly List<(ComboBox Requirement, ComboBox Order)> _links = [];
    private readonly StackPanel _rows = new() { Spacing = 8 };
    private readonly Button _add;
    public event EventHandler? ValueChanged;
    public Func<int>? MaximumLinks { get; set; }
    public AdjacencyLinksEditor(JsonObject school, JsonNode? value = null)
    {
        Spacing = 10;
        _choices = new[] { new EntityChoice("", "Επιλογή") }.Concat(ScheduleData.Objects(school["teaching_requirements"]).Select(r => new EntityChoice(ScheduleData.S(r, "id"),
            ScheduleData.Name(school, "subjects", ScheduleData.S(r, "subject_id")) + " · " + ScheduleData.Name(school, "sections", ScheduleData.S(r, "section_id")) + " · " + ScheduleData.Name(school, "teachers", ScheduleData.S(r, "teacher_id"))))).ToArray();
        _add = Ui.Button("Άλλη εβδομαδιαία ώρα δίπλα σε άλλο μάθημα", () => { Add("", "either"); return Task.CompletedTask; });
        Children.Add(_rows); Children.Add(_add);
        foreach (var link in (value as JsonArray ?? []).OfType<JsonObject>()) Add(ScheduleData.S(link, "requirement_id"), ScheduleData.S(link, "order", "either"));
        Refresh();
    }
    private void Add(string id, string order)
    {
        var choices = _choices.Any(c => c.Id == id) ? _choices : _choices.Append(new EntityChoice(id, "Ανάθεση που λείπει")).ToArray();
        var requirement = new ComboBox { ItemsSource = choices, SelectedItem = choices.First(c => c.Id == id), MinWidth = 220, MaxWidth = 420 };
        var orders = new[] { new EntityChoice("either", "Ακριβώς δίπλα, οποιαδήποτε σειρά"), new EntityChoice("before", "Αμέσως πριν"), new EntityChoice("after", "Αμέσως μετά") };
        var sequence = new ComboBox { ItemsSource = orders, SelectedItem = orders.FirstOrDefault(c => c.Id == order) ?? orders[0], MinWidth = 200 };
        requirement.SelectionChanged += (_, _) => ValueChanged?.Invoke(this, EventArgs.Empty);
        sequence.SelectionChanged += (_, _) => ValueChanged?.Invoke(this, EventArgs.Empty);
        _links.Add((requirement, sequence)); Refresh(); ValueChanged?.Invoke(this, EventArgs.Empty);
    }
    public void Refresh()
    {
        _rows.Children.Clear();
        foreach (var link in _links.ToArray())
        {
            Ui.Detach(link.Requirement); Ui.Detach(link.Order);
            var remove = Ui.Button("Αφαίρεση αυτού του ζεύγους", () => { _links.Remove(link); Refresh(); ValueChanged?.Invoke(this, EventArgs.Empty); return Task.CompletedTask; });
            _rows.Children.Add(new StackPanel { Spacing = 6, Children = { link.Requirement, link.Order, remove } });
        }
        _add.IsEnabled = MaximumLinks is null || _links.Count < MaximumLinks();
    }
    public JsonArray Value() => new(_links.Where(link => link.Requirement.SelectedItem is EntityChoice { Id.Length: > 0 }).Select(link => (JsonNode?)new JsonObject
    {
        ["requirement_id"] = ((EntityChoice)link.Requirement.SelectedItem!).Id,
        ["order"] = ((EntityChoice)link.Order.SelectedItem!).Id
    }).ToArray());
}
