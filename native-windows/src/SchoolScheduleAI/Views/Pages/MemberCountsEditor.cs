using Avalonia.Controls;
using SchoolScheduleAI.Views.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

/// Counts are keyed by identity in storage and labelled by the registered section name.
internal sealed class MemberCountsEditor : StackPanel
{
    private readonly JsonObject _original;
    private readonly Dictionary<string, NumericUpDown> _editors = new();

    public MemberCountsEditor(JsonObject school, JsonNode? value)
    {
        Spacing = 6;
        _original = value?.DeepClone() as JsonObject ?? new();
        foreach (var pair in _original)
        {
            var count = new NumericUpDown { Minimum = 0, Maximum = 1000,
                Value = int.TryParse(pair.Value?.ToString(), out var number) ? number : 0, Width = 110 };
            _editors[pair.Key] = count;
            Children.Add(NativeLayout.Row(new TextBlock { Text = ScheduleData.Name(school, "sections", pair.Key) }, count));
        }
        if (_editors.Count == 0) Children.Add(Ui.Secondary("Επίλεξε τα τμήματα μέλη στην ομάδα για να ορίσεις τους μαθητές τους."));
    }

    public JsonObject Value()
    {
        var result = _original.DeepClone().AsObject();
        foreach (var (id, editor) in _editors) result[id] = (int)(editor.Value ?? 0);
        return result;
    }
}
