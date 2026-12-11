using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Media;

namespace SchoolScheduleAI.Views.Controls;

public sealed class AvailabilityCell : Button
{
    private string _value = "allowed";
    public bool AllowConditional { get; set; } = true;
    public string? ProjectedStatus { get; private set; }
    private Action? _openRule;
    private bool _useMenu;
    private bool _useCycle;
    private bool _includeExternal;
    public void ConfigureCycle(Action<string> change, bool includeExternal)
    { _useCycle = true; _useMenu = false; _includeExternal = includeExternal; _setOrdinary = change; _canReplaceProjection = includeExternal; ContextMenu = null; Refresh(); }
    private Action? _externalAction;
    private Action? _travelAction;
    private Action<string>? _setOrdinary;
    private bool _canReplaceProjection;
    private bool _projectionLocked;
    private string? _projectionReason;
    public void ConfigureMenu(Action? externalAction, Action? travelAction, Action<string>? setOrdinary = null, bool canReplaceProjection = false)
    { _useMenu = true; _externalAction = externalAction; _travelAction = travelAction; _setOrdinary = setOrdinary; _canReplaceProjection = canReplaceProjection; Refresh(); }
    public string EffectiveStatus => ProjectedStatus is "external" or "travel" ? ProjectedStatus : _value == "blocked" ? "blocked" : ProjectedStatus ?? _value;
    public void SetProjection(string? status, string? reason, Action? openRule, bool locked = false)
    {
        ProjectedStatus = status; _openRule = openRule; _projectionReason = reason; _projectionLocked = locked; Refresh();
    }
    public event EventHandler? StateChanged;
    public object? SelectedItem
    {
        get => _value;
        set { _value = value?.ToString() ?? "allowed"; Refresh(); StateChanged?.Invoke(this, EventArgs.Empty); }
    }
    public AvailabilityCell()
    {
        Width = 108; MinHeight = 44; Margin = new Thickness(2); Padding = new Thickness(5); CornerRadius = new CornerRadius(10);
        Click += (_, _) => { if (_useCycle) SetOrdinary(NextStatus); else if (_useMenu) ContextMenu?.Open(this); else if (_openRule is not null) _openRule(); else SelectedItem = _value switch { "allowed" => "blocked", "blocked" when AllowConditional => "conditional", _ => "allowed" }; };
        AttachedToVisualTree += (_, _) => Refresh(); Refresh();
    }
    private void Refresh()
    {
        var locked = ProjectedStatus is not null && (!_canReplaceProjection || _projectionLocked);
        var label = (locked ? "🔒 " : "") + Label(EffectiveStatus);
        Content = label; FontSize = 12;
        Background = Brush.Parse(EffectiveStatus switch { "blocked" => "#30DB4450", "conditional" => "#35EBA624", "external" => "#354C86E8", "travel" => "#359376C9", _ => "#2621A97B" });
        AutomationProperties.SetName(this, (Tag?.ToString() ?? "Ώρα") + " · " + label);
        AutomationProperties.SetAutomationId(this, "availability-" + Tag?.ToString());
        var hint = locked ? "Άνοιγμα του κανόνα που καθορίζει την ώρα." : _useCycle ? $"Επόμενο κλικ: {Label(NextStatus)}. Αποθήκευση πλέγματος για εφαρμογή." : "";
        var help = string.IsNullOrEmpty(_projectionReason) ? hint : _projectionReason + (hint.Length > 0 ? "\n" + hint : "");
        AutomationProperties.SetHelpText(this, help);
        ToolTip.SetTip(this, help.Length > 0 ? help : null);
        if (_useMenu)
        {
            MenuItem Item(string title, Action action, bool enabled = true)
            { var item = new MenuItem { Header = title, IsEnabled = enabled }; item.Click += (_, _) => action(); return item; }
            var items = new List<MenuItem> {
                Item("Επιτρέπεται", () => SetOrdinary("allowed"), ProjectedStatus is null || _canReplaceProjection),
                Item("Απαγορεύεται", () => SetOrdinary("blocked"), ProjectedStatus is null || _canReplaceProjection),
                Item("Αποφυγή", () => SetOrdinary("conditional"), (ProjectedStatus is null || _canReplaceProjection) && AllowConditional)
            };
            if (_externalAction is not null) items.Add(Item("Μάθημα σε άλλο σχολείο", _externalAction));
            if (_travelAction is not null) items.Add(Item("Μετακίνηση", _travelAction));
            if (_openRule is not null) items.Add(Item("Επεξεργασία υπάρχουσας δήλωσης…", _openRule));
            ContextMenu = new ContextMenu { ItemsSource = items };
        }
    }
    private string NextStatus => EffectiveStatus switch
    {
        "allowed" => "blocked", "blocked" when AllowConditional => "conditional",
        "conditional" when _includeExternal => "external", "external" when _includeExternal => "travel", _ => "allowed"
    };
    private static string Label(string status) => status switch
    {
        "blocked" => "Απαγορεύεται", "conditional" => "Αποφυγή", "external" => "Άλλο σχολείο", "travel" => "Μετακίνηση", _ => "Επιτρέπεται"
    };
    private void SetOrdinary(string value) { if (_setOrdinary is not null) _setOrdinary(value); else SelectedItem = value; }
}
