using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;
using System.Text.Json;
namespace SchoolScheduleAI.Views.Pages;
public sealed partial class SchedulePage : WorkspacePage
{
    private readonly ContentControl _grid = new();
    private readonly StackPanel _preview = new() { Spacing = 10 };
    private readonly HashSet<string> _locked = new();
    private JsonObject? _candidate;
    private JsonObject? _solverDiagnostics;
    private string _scope = "section";
    private bool _compact;
    private readonly ComboBox _section = new() { MinWidth = 170 };
    private readonly ComboBox _group = new() { MinWidth = 235, MaxWidth = 440 };
    private Control? _groupActions;
    private readonly ComboBox _teacher = new() { MinWidth = 210 };
    private readonly ComboBox _day = new() { MinWidth = 150 };
    private string Scope => _scope == "group" ? "section" : _scope;
    private string? SelectedId => (_scope == "teacher" ? _teacher.SelectedItem :
        _scope == "group" ? _group.SelectedItem : _section.SelectedItem) is EntityChoice e ? e.Id : null;
    public SchedulePage(AppServices services) : base(services, "Πρόγραμμα", "Δημιούργησε, έλεγξε και εξήγαγε το εβδομαδιαίο πρόγραμμα ανά τμήμα, καθηγητή ή ημέρα.")
    {
        if (services.Session["main_locked_teacher_ids"] is JsonArray locks)
            foreach (var item in locks) if (item?.ToString() is { Length: > 0 } id) _locked.Add(id);
        _section.SelectionChanged += (_, _) => RenderGrid();
        _group.SelectionChanged += (_, _) => RenderGrid();
        _teacher.SelectionChanged += (_, _) => RenderGrid();
        _day.SelectionChanged += (_, _) => RenderGrid();
    }
    private void RenderPreview()
    {
        _preview.Children.Clear();if(_candidate is null)return;
        if (ImprovementPlanView.Create(_candidate, School) is { } plan) _preview.Children.Add(plan);
        _preview.Children.Add(Card("Πρόταση προγράμματος · δεν έχει αποθηκευτεί",new StackPanel{Spacing=10,Children={new TextBlock{Text=ResultMessage(_candidate),TextWrapping=Avalonia.Media.TextWrapping.Wrap},Row(Action("Αποδοχή",Accept),Action("Βελτίωση πρότασης…",Refine),Action("Σύγκριση",Compare),Action("Απόρριψη",Discard))}}));
    }
    private async Task Generate()=>await RunSolver("Δημιουργία προγράμματος",()=>Command("generate-schedule-candidate"));
    private Task Improve() => RunSolver("Βελτίωση προγράμματος",
        () => Command("optimize-schedule-candidate", ScheduleActivation.ImprovementPayload(_candidate, _locked)),
        ShowImprovementResult);
    private async Task ShowImprovementResult(JsonObject result)
    {
        var activated = ScheduleActivation.WasActivated(result);
        if (activated)
        {
            Services.Session.Remove("schedule_candidate");
            Services.SaveSession();
            _candidate = null;
            await ReloadAsync();
        }
        else { RenderPreview(); RenderGrid(); }
        var message = ResultMessage(result);
        await Services.Dialogs.InfoAsync("Αποτέλεσμα βελτίωσης", string.IsNullOrWhiteSpace(message)
            ? activated ? "Το ελεγμένο πρόγραμμα αποθηκεύτηκε και είναι ενεργό."
                : "Η αναζήτηση ολοκληρώθηκε χωρίς αλλαγή στο αποθηκευμένο πρόγραμμα."
            : message);
    }
    private async Task SetCandidate(JsonObject result)
    {
        if(result["base_schedule"] is not null||result["candidate"]?["base_schedule"] is not null)
        {
            Services.Session["schedule_candidate"]=result.DeepClone();
            _candidate=Services.Session["schedule_candidate"]!.AsObject();
            Services.SaveSession();
            await Accept();
            return;
        }
        else await ShowReport("Αποτέλεσμα αναζήτησης",result);
        Services.SaveSession();RenderPreview();RenderGrid();
    }
    private async Task Accept()
    {
        if(_candidate is null)return;
        var payload=ScheduleActivation.AcceptancePayload(_candidate);
        var result=await Command("accept-schedule-candidate",payload);
        if(result["saved"]?.ToString().Equals("true",StringComparison.OrdinalIgnoreCase)==true){Services.Session.Remove("schedule_candidate");Services.SaveSession();_candidate=null;await ReloadAsync();await ShowGenerationSummary();}
        else
        {
            RenderPreview();RenderGrid();
            await Services.Dialogs.ErrorAsync(ResultMessage(result));
        }
    }
    private async Task Refine()
    {
        if(_candidate is null)return;var feedback=await Services.Dialogs.PromptAsync("Βελτίωση πρότασης","Περιγράψτε τις αλλαγές που θέλετε.");if(string.IsNullOrWhiteSpace(feedback))return;
        var payload=_candidate["candidate"] is JsonObject candidate?(JsonObject)candidate.DeepClone():new JsonObject{["base_schedule"]=_candidate["base_schedule"]?.DeepClone(),["candidate_data"]=_candidate["candidate_data"]?.DeepClone()};
        payload["feedback"]=feedback;
        await RunSolver("Βελτίωση πρότασης",()=>Command("refine-schedule-candidate",payload));
    }
    private async Task Compare(){if(_candidate is null)return;await new ScheduleComparisonDialog(Services,School,new JsonObject{["source"]="base"},new JsonObject{["source"]="schedule",["label"]="Πρόταση",["schedule"]=(_candidate["base_schedule"]??_candidate["candidate"]?["base_schedule"])?.DeepClone()},"Σύγκριση πρότασης").ShowAsync();}
    private Task Discard(){Services.Session.Remove("schedule_candidate");Services.SaveSession();_candidate=null;RenderPreview();RenderGrid();return Task.CompletedTask;}
    private async Task Weights()=>await new ScheduleWeightRecommendationsDialog(Services,_locked).ShowAsync();
    private async Task Diagnostics()=>await new SolverDiagnosticsDialog(Services,_solverDiagnostics).ShowAsync();
    private async Task RunSolver(string source,Func<Task<JsonObject>> action,Func<JsonObject,Task>? resultHandler=null)
    {
        if (_scheduleActions is not null) _scheduleActions.IsEnabled = false;
        try
        {
            var result=await action();
            StoreSolverDiagnostics(source,result,null);
            if (resultHandler is null) await SetCandidate(result);
            else await resultHandler(result);
        }
        catch(Exception ex)
        {
            StoreSolverDiagnostics(source,null,ex);
            throw;
        }
        finally { if (_scheduleActions is not null) _scheduleActions.IsEnabled = true; }
    }
    private void StoreSolverDiagnostics(string source,JsonObject? result,Exception? error)
    {
        var diagnostics=new JsonObject{["source"]=source,["captured_at"]=DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")};
        if(result is not null)diagnostics["result"]=result.DeepClone();
        if(error is not null)diagnostics["error"]=ParseError(error.Message);
        Services.Session["schedule_solver_diagnostics"]=diagnostics;_solverDiagnostics=diagnostics;Services.SaveSession();
    }
    private static JsonNode ParseError(string message)
    {
        try{return JsonNode.Parse(message)??JsonValue.Create(message)!;}
        catch(JsonException){return JsonValue.Create(message)!;}
    }
    private async Task ReloadArchive(){await new ScheduleArchiveReloadDialog(Services).ShowAsync();await ReloadAsync();}
    private async Task AscXml(){await new AscImportDialog(Services).ShowAsync();await ReloadAsync();}
    private async Task OpenEditor(){if(_candidate is not null){await Services.Dialogs.InfoAsync("Εκκρεμής πρόταση","Αποδεχτείτε ή απορρίψτε την εμφανιζόμενη πρόταση πριν ανοίξετε το αποθηκευμένο πρόγραμμα για επεξεργασία.");return;}await new ScheduleEditorDialog(Services,School).ShowAsync();await ReloadAsync();}
    private async Task Export()=>await new ScheduleExportDialog(Services,School,Scope,SelectedId).ShowAsync();
}
