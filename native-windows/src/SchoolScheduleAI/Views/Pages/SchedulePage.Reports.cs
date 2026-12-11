using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class SchedulePage
{
    private Control ExportMenu()
    {
        var options = new StackPanel { Spacing = 4 };
        var flyout = new Flyout { Content = options };
        void Add(string title, Func<Task> action) => options.Children.Add(Action(title, async () => { flyout.Hide(); await action(); }));
        Add("Excel με όλες τις προβολές", () => ExportFormat("schedule_full"));
        Add("PDF", () => ExportFormat("pdf"));
        Add("Εβδομαδιαίο ημερολόγιο ICS · μαθήματα", () => ExportFormat("ics", false, "all"));
        Add("Συνολικό ICS · μαθήματα και εφημερίες", () => ExportFormat("ics", true, "all"));
        Add("ICS καθηγητή · μαθήματα και εφημερίες", () => ExportFormat("ics", true, "teacher"));
        Add("Εξαγωγή FET", () => ExportFormat("fet")); Add("Εισαγωγή FET", ImportFet);
        return new Button { Content = "Εξαγωγή Excel ▾", Classes = { "export-action" }, Flyout = flyout };
    }
    private Task ExportFormat(string format, bool? duties = null, string? scope = null) => new ScheduleExportDialog(Services, School, scope ?? Scope, SelectedId, format, duties).ShowAsync();
    private async Task ImportExcel()
    {
        var path = await Services.Dialogs.OpenFileAsync("Εισαγωγή προγράμματος Excel", ["*.xlsx"]);
        if (path is null) return; await Command("import-excel", new() { ["kind"] = "schedule", ["input_path"] = path }); await ReloadAsync();
    }
    private async Task ImportFet()
    {
        var path = await Services.Dialogs.OpenFileAsync("Εισαγωγή FET", ["*.fet"]);
        if (path is null || !await Services.Dialogs.ConfirmAsync("Εισαγωγή FET", "Η εισαγωγή μπορεί να αντικαταστήσει τα δεδομένα του σχολείου. Να συνεχίσω;")) return;
        await Command("import-fet", new() { ["path"] = path }); await ReloadAsync();
    }
    private async Task Report()
    {
        var response = await Command("schedule-report");
        var report = response["report"] as JsonObject ?? response;
        var window = new Window { Title = "Αναφορά προγράμματος", Width = 1080, Height = 760, WindowStartupLocation = WindowStartupLocation.CenterOwner };
        var toolbar = NativeLayout.Row(Action("Κλείσιμο", () => { window.Close(); return Task.CompletedTask; }));
        var grid = new Grid { Margin = new Thickness(24), RowDefinitions = new RowDefinitions("Auto,*"), RowSpacing = 14 }; grid.Children.Add(toolbar);
        var scroll = new ScrollViewer { Content = BuildNativeReport(report) }; Grid.SetRow(scroll, 1); grid.Children.Add(scroll); window.Content = grid;
        await window.ShowFittedDialogAsync(Services.Dialogs.Owner!);
    }
}
