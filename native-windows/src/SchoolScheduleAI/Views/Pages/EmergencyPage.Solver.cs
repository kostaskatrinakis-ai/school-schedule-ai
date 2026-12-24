using Avalonia.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class EmergencyPage
{
    // Leave the existing request unchanged until the user chooses an engine.
    private string? _emergencyEngine;

    private static bool UsesFet(JsonObject plan) =>
        ScheduleData.S(plan["solver_execution"] as JsonObject, "engine") == "FET";

    private void RestoreEmergencySolver(JsonObject plan)
    {
        _emergencyEngine = UsesFet(plan) ? "fet" : null;
        if (_emergencyEngine is null) _workers = ScheduleData.I(plan, "solver_workers", 2);
    }

    private Control EmergencySolverControls()
    {
        var workers = new StackPanel { Spacing = 6, Children = {
            Field("Παράλληλες εργασίες (workers)", NativeLayout.Segments(
                new[] { 1, 2, 4, 8 }.Select(n => (n.ToString(), n.ToString())).ToArray(),
                _workers.ToString(), n => _workers = int.Parse(n))),
            Ui.Secondary("Οι workers συνεργάζονται στην ίδια αναζήτηση CP-SAT. Το χρονικό όριο μοιράζεται σε όλα τα στάδια βελτιστοποίησης.")
        }};
        var fet = Ui.Secondary("Το FET αναζητά εφικτό πρόγραμμα με το τοπικό fet-cl.exe. Ρύθμισέ το στις Ρυθμίσεις αν δεν εντοπιστεί αυτόματα. Για προσωρινές εξαιρέσεις ή νέα αναζήτηση με σχόλια επίλεξε Google OR-Tools.");
        void ShowOptions()
        {
            workers.IsVisible = _emergencyEngine != "fet";
            fet.IsVisible = _emergencyEngine == "fet";
        }
        var engines = NativeLayout.Segments([("ortools", "Google OR-Tools"), ("fet", "FET")],
            _emergencyEngine ?? "ortools", id => { _emergencyEngine = id; ShowOptions(); });
        ShowOptions();
        return new StackPanel { Spacing = 8, Children = { Field("Μηχανή επίλυσης έκτακτου", engines), workers, fet } };
    }
}
