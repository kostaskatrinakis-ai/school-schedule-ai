using Avalonia.Controls;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public static class RuntimeSettingsTools
{
    public const string UpdateStatus = "Δεν έχει οριστεί κανάλι διάθεσης νέων εκδόσεων Windows. Οι ενημερώσεις εγκαθίστανται από το νέο πακέτο της εφαρμογής, με διατήρηση των τοπικών δεδομένων.";

    public static Control Build(AppServices services) => Ui.Card("Τοπικό σύστημα και ενημερώσεις", new StackPanel
    {
        Spacing = 10,
        Children =
        {
            Ui.Secondary("Δεδομένα: " + AppPaths.DataRoot),
            Ui.Secondary("Μηχανή εφαρμογής: " + services.RuntimeDirectory),
            Ui.Secondary("Έκδοση: " + typeof(AppServices).Assembly.GetName().Version),
            Ui.Button("Εξαγωγή διαγνωστικών…", async () =>
            {
                var path = await services.Dialogs.SaveFileAsync("Εξαγωγή διαγνωστικών", "school_schedule_ai_diagnostics.json", ["*.json"]);
                if (path is null) return;
                await DiagnosticsBundle.ExportAsync(services, path);
                await services.Dialogs.InfoAsync("Διαγνωστικά", "Αποθηκεύτηκαν τα διαγνωστικά: " + path);
            }),
            Ui.Button("Επανέλεγχος παραγόμενων δεδομένων", async () =>
            {
                var result = await services.Engine.ControlAsync("validation-report");
                var window = new Window { Title = "Επανέλεγχος δεδομένων", Width = 850, Height = 650, WindowStartupLocation = WindowStartupLocation.CenterOwner,
                    Content = new ScrollViewer { Content = ReportView.Build(result), Margin = new Avalonia.Thickness(20) } };
                await window.ShowFittedDialogAsync(services.Dialogs.Owner!);
                services.Refresh();
            }),
            Ui.Secondary(UpdateStatus),
            Ui.Button("Έλεγχος για ενημερώσεις…", () => services.Dialogs.InfoAsync("Ενημερώσεις Windows", UpdateStatus))
        }
    });
}
