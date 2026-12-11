using Avalonia.Controls;
using Avalonia.Data;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed class ValidationPage : WorkspacePage
{
    private readonly ComboBox _severity = new()
    {
        MinWidth = 210, SelectedIndex = 0,
        ItemsSource = new[] { new EntityChoice("all", "Όλα"), new EntityChoice("error", "Σφάλματα"),
            new EntityChoice("warning", "Προειδοποιήσεις"), new EntityChoice("info", "Πληροφορίες") }
    };
    private readonly DataGrid _issues = new() { IsReadOnly = true, AutoGenerateColumns = false, MinHeight = 240, MaxHeight = 520 };
    private readonly TextBlock _empty = new() { Text = "Δεν υπάρχουν ευρήματα για αυτή την επιλογή." };
    private JsonObject[] _rows = [];

    public ValidationPage(AppServices services) : base(services, "Έλεγχος", "Εγκυρότητα δεδομένων, αναθέσεων και αποθηκευμένου προγράμματος.",false)
    {
        foreach (var (header, path) in new[] { ("Σοβαρότητα", "Severity"), ("Μήνυμα", "Message"), ("Σχετικά", "Related") })
            _issues.Columns.Add(new DataGridTextColumn { Header = header, Binding = new Binding(path) });
        _severity.SelectionChanged += (_, _) => FilterIssues();
    }

    protected override async Task RenderAsync()
    {
        Body.Children.Clear();
        var report = await Services.Engine.ControlAsync("validation-report");
        _rows = ScheduleData.Objects(report["issues"] ?? report["extra"]?["issues"]).ToArray();
        var statistics=NativeLayout.Stats(("Σφάλματα",_rows.Count(r=>ScheduleData.S(r,"severity")=="error").ToString()),("Προειδοποιήσεις",_rows.Count(r=>ScheduleData.S(r,"severity")=="warning").ToString()),("Πληροφορίες",_rows.Count(r=>ScheduleData.S(r,"severity")=="info").ToString()),("Ώρες προγράμματος",ScheduleData.Lessons(School["base_schedule"]).Count().ToString()));
        var severity=NativeLayout.Segments([("all","Όλα"),("error","Σφάλματα"),("warning","Προειδοποιήσεις"),("info","Πληροφορίες")],(_severity.SelectedItem as EntityChoice)?.Id??"all",value=>{_severity.SelectedItem=_severity.ItemsSource!.Cast<EntityChoice>().First(c=>c.Id==value);FilterIssues();});
        Body.Children.Add(Card("Έλεγχος Δεδομένων",new StackPanel{Spacing=14,Children={NativeLayout.Row(Action("Επανέλεγχος",ReloadAsync),Action("Επαναφόρτωση",ReloadAsync),severity),statistics,Ui.Secondary(SchoolDisplayNames.Text(School, ScheduleData.S(report,"summary",ScheduleData.S(report["extra"],"summary"))))}}));
        Ui.Detach(_issues);Ui.Detach(_empty);_issues.MinHeight=460;
        Body.Children.Add(Card("Ευρήματα",new StackPanel{Spacing=14,Children={_empty,_issues}}));
        FilterIssues();
    }

    private void FilterIssues()
    {
        var selected = (_severity.SelectedItem as EntityChoice)?.Id ?? "all";
        var rows = _rows.Where(r => selected == "all" || ScheduleData.S(r, "severity") == selected)
            .Select(r => new ValidationRow(ScheduleData.S(r, "severity") switch { "error" => "Σφάλμα", "warning" => "Προειδοποίηση", _ => "Πληροφορία" },
                ScheduleData.S(r, "code"), SchoolDisplayNames.Text(School, ScheduleData.S(r, "message"), (r["related_ids"] as JsonArray ?? []).Select(x => x?.ToString() ?? "")), string.Join(", ", (r["related_ids"] as JsonArray ?? []).Select(x => SchoolDisplayNames.Resolve(School, x?.ToString() ?? ""))))).ToArray();
        _issues.ItemsSource = rows;
        _issues.IsVisible = rows.Length > 0;
        _empty.IsVisible = rows.Length == 0;
    }

    public sealed record ValidationRow(string Severity, string Code, string Message, string Related);
}
