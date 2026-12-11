using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
namespace SchoolScheduleAI.Views.Pages;

public sealed class ScheduleWeightRecommendationsDialog
{
    private readonly AppServices _services;
    private readonly string[] _lockedTeacherIds;
    private readonly string? _emergencyPlanId;
    private readonly Window _window = new(){Title="Προτάσεις βαρών περιορισμών",Width=780,Height=680,WindowStartupLocation=WindowStartupLocation.CenterOwner};
    private readonly StackPanel _body = new(){Spacing=12};
    private readonly StackPanel _proposals = new(){Spacing=8};
    private readonly TextBlock _status = new(){TextWrapping=Avalonia.Media.TextWrapping.Wrap};
    private readonly CheckBox _updateSchedule = new(){Content="Αποθήκευση και του νέου ελεγμένου προγράμματος"};
    private readonly HashSet<string> _selected = new();
    private JsonObject? _result;
    private CancellationTokenSource? _job;
    private bool _busy;
    public ScheduleWeightRecommendationsDialog(AppServices services,IEnumerable<string> lockedTeacherIds,string? emergencyPlanId=null)
    { _services=services;_lockedTeacherIds=lockedTeacherIds.Distinct().OrderBy(x=>x).ToArray();_emergencyPlanId=emergencyPlanId;_window.Closed+=(_,_)=>_job?.Cancel();_window.Content=Build(); }
    public Task ShowAsync()=>_window.ShowFittedDialogAsync(_services.Dialogs.Owner!);
    private Control Build()
    {
        var compute=Button("Υπολογισμός προτάσεων",Compute);
        var apply=Button("Εφαρμογή επιλεγμένων βαρών",Apply);
        _body.Children.Add(new TextBlock{Text=Description(),TextWrapping=Avalonia.Media.TextWrapping.Wrap});
        _body.Children.Add(new WrapPanel{Children={compute,apply}});
        _body.Children.Add(_updateSchedule);
        _body.Children.Add(_status);
        _body.Children.Add(_proposals);
        return new ScrollViewer{Content=new StackPanel{Margin=new Thickness(22),Spacing=12,Children={_body}}};
    }
    private string Description()
    {
        var target=_emergencyPlanId is null?"βασικό πρόγραμμα":"επιλεγμένο έκτακτο πρόγραμμα";
        var locks=_lockedTeacherIds.Length==0?"χωρίς κλειδωμένους καθηγητές":$"με {_lockedTeacherIds.Length} κλειδωμένους καθηγητές";
        return $"Δοκιμαστικές επιλύσεις για ενεργές προτιμήσεις στο {target}, {locks}. Οι αυστηροί περιορισμοί δεν αλλάζουν.";
    }
    private static JsonArray StringArray(IEnumerable<string> values)=>new(values.Select(x=>(JsonNode?)JsonValue.Create(x)).ToArray());
    private async Task Compute()
    {
        if(_busy)return;_busy=true;_status.Text="Υπολογισμός προτάσεων…";_proposals.Children.Clear();_selected.Clear();
        try
        {
            var payload=new JsonObject{["locked_teacher_ids"]=StringArray(_lockedTeacherIds)};
            if(!string.IsNullOrWhiteSpace(_emergencyPlanId))payload["emergency_plan_id"]=_emergencyPlanId;
            _job=new();_result=await _services.Engine.ControlAsync("recommend-constraint-weights",payload,_job.Token);
            _status.Text=WorkspacePage.ResultMessage(_result);
            RenderProposals();
        }
        catch(Exception ex){_status.Text=ex.Message;}
        finally{_job?.Dispose();_job=null;_busy=false;}
    }
    private void RenderProposals()
    {
        _proposals.Children.Clear();
        foreach(var proposal in ScheduleData.Objects(_result?["proposals"]))
        {
            var id=ScheduleData.S(proposal,"constraint_id");
            var check=new CheckBox{IsChecked=_selected.Contains(id)};
            check.IsCheckedChanged+=(_,_)=>{if(check.IsChecked==true)_selected.Add(id);else _selected.Remove(id);};
            var text=$"{ScheduleData.S(proposal,"label",id)} · βάρος {ScheduleData.S(proposal,"current_weight")} → {ScheduleData.S(proposal,"suggested_weight")}";
            var metrics=$"Κενά {ScheduleData.S(proposal["before"],"total_gaps")} → {ScheduleData.S(proposal["after"],"total_gaps")} · εύρος κενών {ScheduleData.S(proposal["before"],"gap_range")} → {ScheduleData.S(proposal["after"],"gap_range")}";
            _proposals.Children.Add(new Border{Classes={"card"},Child=new StackPanel{Spacing=6,Children={new WrapPanel{Children={check,new TextBlock{Text=text,FontWeight=Avalonia.Media.FontWeight.SemiBold,TextWrapping=Avalonia.Media.TextWrapping.Wrap}}},new TextBlock{Text=metrics,Classes={"secondary"}},new TextBlock{Text=ScheduleData.S(proposal,"explanation"),TextWrapping=Avalonia.Media.TextWrapping.Wrap}}}});
        }
        if(_proposals.Children.Count==0)_proposals.Children.Add(new TextBlock{Text="Δεν υπάρχουν προτάσεις βαρών για εφαρμογή."});
    }
    private async Task Apply()
    {
        if(_busy||_result?["receipt"] is not JsonObject receipt||_selected.Count==0)return;_busy=true;_status.Text="Εφαρμογή προτάσεων…";
        try
        {
             _job=new();var result=await _services.Engine.ControlAsync("apply-constraint-weight-recommendations",new JsonObject{["receipt"]=receipt.DeepClone(),["selected_constraint_ids"]=StringArray(_selected),["update_schedule"]=_updateSchedule.IsChecked==true},_job.Token);
            _status.Text=WorkspacePage.ResultMessage(result);_services.Refresh();
            if(ScheduleData.S(result,"status")=="ok")_selected.Clear();
        }
        catch(Exception ex){_status.Text=ex.Message;}
        finally{_job?.Dispose();_job=null;_busy=false;}
    }
    private Button Button(string label,Func<Task> action)
    {
        var b=new Button{Content=label,Margin=new Thickness(0,0,8,8)};
        b.Click+=async(_,_)=>{try{await action();}catch(OperationCanceledException){_status.Text="Η εργασία ακυρώθηκε.";}catch(Exception ex){_status.Text=ex.Message;}};
        return b;
    }
}
