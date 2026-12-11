using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Views.Pages;

public sealed class ScheduleComparisonDialog
{
    private readonly AppServices _services;
    private readonly JsonObject _school;
    private readonly JsonObject? _fixedBefore;
    private readonly JsonObject? _fixedAfter;
    private readonly Window _window;
    private readonly ComboBox _before=new(){MinWidth=240};
    private readonly ComboBox _after=new(){MinWidth=240};
    private readonly ComboBox _teacher=new(){MinWidth=210};
    private readonly ComboBox _section=new(){MinWidth=210};
    private readonly TextBlock _status=new(){TextWrapping=TextWrapping.Wrap};
    private readonly StackPanel _body=new(){Spacing=10};
    private readonly Button _compare=new(){Content="Σύγκριση",Margin=new Thickness(0,0,8,8)};
    private CancellationTokenSource? _job;
    private JsonObject _archives=new();
    public ScheduleComparisonDialog(AppServices services,JsonObject school,JsonObject? before=null,JsonObject? after=null,string title="Σύγκριση προγραμμάτων")
    {
        _services=services;_school=school;_fixedBefore=before;_fixedAfter=after;
        _window=new Window{Title=title,Width=980,Height=720,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        _window.Closed+=(_,_)=>_job?.Cancel();
        _compare.Click+=async(_,_)=>await Safe(Compare);
        _before.SelectionChanged+=(_,_)=>UpdateEnabled();_after.SelectionChanged+=(_,_)=>UpdateEnabled();
        _window.Content=Build();
    }
    public async Task ShowAsync(){await Safe(Load);await _window.ShowFittedDialogAsync(_services.Dialogs.Owner!);}
    private Control Build()
    {
        var panel=new StackPanel{Margin=new Thickness(22),Spacing=12};
        panel.Children.Add(new TextBlock{Text="Σύγκριση δύο εβδομαδιαίων προγραμμάτων με φίλτρα εκπαιδευτικού και τμήματος.",TextWrapping=TextWrapping.Wrap,Classes={"secondary"}});
        if(_fixedBefore is null&&_fixedAfter is null)panel.Children.Add(new WrapPanel{Children={Field("Πριν",_before),Field("Μετά",_after)}});
        panel.Children.Add(new WrapPanel{Children={Field("Εκπαιδευτικός",_teacher),Field("Τμήμα",_section),_compare}});
        panel.Children.Add(_status);panel.Children.Add(_body);
        return new ScrollViewer{Content=panel};
    }
    private async Task Load()
    {
        _job=new();
        _archives=await _services.Engine.ControlAsync("list-schedule-archives",new JsonObject{["kind"]="base"},_job.Token);
        var sourceChoices=new[]{new EntityChoice("","Επιλογή"),new EntityChoice("base","Τρέχον πρόγραμμα")}
            .Concat(ScheduleData.Objects(_archives["archives"]).Where(x=>ScheduleData.S(x,"kind")=="base").Select(x=>new EntityChoice(ScheduleData.S(x,"path"),ScheduleData.S(x,"display_label",ScheduleData.S(x,"filename"))))).ToArray();
        _before.ItemsSource=sourceChoices;_after.ItemsSource=sourceChoices;
        _before.SelectedItem=sourceChoices.FirstOrDefault(x=>x.Id==SourceId(_fixedBefore))??sourceChoices.FirstOrDefault(x=>x.Id.Length>0);
        _after.SelectedItem=sourceChoices.FirstOrDefault(x=>x.Id==SourceId(_fixedAfter))??sourceChoices.FirstOrDefault(x=>x.Id=="base");
        _teacher.ItemsSource=ScheduleData.Choices(_school,"teachers",true);_teacher.SelectedIndex=0;
        _section.ItemsSource=ScheduleData.Choices(_school,"sections",true);_section.SelectedIndex=0;
        _job.Dispose();_job=null;UpdateEnabled();
    }
    private async Task Compare()
    {
        if(_job is not null)return;
        _job=new();_compare.IsEnabled=false;_status.Text="Έλεγχος των δύο προγραμμάτων…";_body.Children.Clear();
        try
        {
            var payload=new JsonObject();
            if(Descriptor(_fixedBefore,_before) is { } before)payload["before"]=before.DeepClone();
            if(Descriptor(_fixedAfter,_after) is { } after)payload["after"]=after.DeepClone();
            if(ChoiceId(_teacher) is { } teacherId)payload["teacher_id"]=teacherId;
            if(ChoiceId(_section) is { } sectionId)payload["section_id"]=sectionId;
            var result=await _services.Engine.ControlAsync("compare-schedules",payload,_job.Token);
            Render(result);
        }
        finally{_job.Dispose();_job=null;UpdateEnabled();}
    }
    private void Render(JsonObject result)
    {
        _status.Text=WorkspacePage.ResultMessage(result);
        _body.Children.Clear();
        if(ScheduleData.S(result,"status")!="ok"){_body.Children.Add(ReportView.Build(result, school: _school));return;}
        var changes=ScheduleData.Objects(result["changes"]).ToArray();
        _body.Children.Add(new TextBlock{Text=$"Αποτελέσματα: {ScheduleData.S(result,"before_label","Πριν")} → {ScheduleData.S(result,"after_label","Μετά")}",Classes={"secondary"}});
        _body.Children.Add(new TextBlock{Text=$"{changes.Length} διαφορές · {ScheduleData.S(result,"unchanged_count","0")} ίδιες διδασκαλίες",FontWeight=FontWeight.SemiBold});
        foreach(var row in changes)_body.Children.Add(ChangeRow(row));
        if(changes.Length==0)_body.Children.Add(new TextBlock{Text="Δεν βρέθηκαν διαφορές με τα επιλεγμένα φίλτρα."});
        var note=ScheduleData.S(result,"pairing_note");if(note.Length>0)_body.Children.Add(new TextBlock{Text=note,Classes={"secondary"},TextWrapping=TextWrapping.Wrap});
    }
    private Control ChangeRow(JsonObject row)
    {
        var kind=ScheduleData.S(row,"kind");
        var title=kind switch{"added"=>"Προσθήκη","removed"=>"Αφαίρεση",_=>"Αλλαγή"};
        var color=kind switch{"added"=>"#2E8B57","removed"=>"#B85C5C",_=>"#7A6AF2"};
        return new Border{Classes={"card"},Child=new StackPanel{Spacing=6,Children={new TextBlock{Text=title,Foreground=new SolidColorBrush(Color.Parse(color)),FontWeight=FontWeight.SemiBold},new TextBlock{Text="Πριν\n"+Placement(row["before"]),TextWrapping=TextWrapping.Wrap},new TextBlock{Text="Μετά\n"+Placement(row["after"]),TextWrapping=TextWrapping.Wrap}}}};
    }
    private static string Placement(JsonNode? node)
    {
        if(node is not JsonObject p)return "—";
        var day=ScheduleData.DayLabel(ScheduleData.S(p,"day"));var period=ScheduleData.S(p,"period");
        var teacher=ScheduleData.S(p,"teacher");var co=ScheduleData.S(p,"co_teacher");var room=ScheduleData.S(p,"room");
        return $"{day} · {period}η · {ScheduleData.S(p,"section")} · {ScheduleData.S(p,"subject")}\n{teacher}{(co.Length>0?" + "+co:"")}{(room.Length>0?" · "+room:"")}";
    }
    private JsonObject? Descriptor(JsonObject? fixedValue,ComboBox selector)
    {
        if(fixedValue is not null)return fixedValue;
        var id=(selector.SelectedItem as EntityChoice)?.Id??"";
        if(id.Length==0)return null;
        return id=="base"?new JsonObject{["source"]="base"}:new JsonObject{["source"]="archive",["path"]=id};
    }
    private static string? ChoiceId(ComboBox combo){var id=(combo.SelectedItem as EntityChoice)?.Id??"";return id.Length==0?null:id;}
    private static string SourceId(JsonObject? source)=>ScheduleData.S(source,"source")=="base"?"base":ScheduleData.S(source,"path");
    private CancellationToken Token()=>_job?.Token??CancellationToken.None;
    private void UpdateEnabled()
    {
        var before=Descriptor(_fixedBefore,_before);var after=Descriptor(_fixedAfter,_after);
        _compare.IsEnabled=_job is null&&before is not null&&after is not null&&before.ToJsonString()!=after.ToJsonString();
    }
    private static StackPanel Field(string label,Control control)=>new(){Spacing=5,Margin=new Thickness(0,0,12,8),Children={new TextBlock{Text=label},control}};
    private async Task Safe(Func<Task> action){try{await action();}catch(OperationCanceledException){_status.Text="Η σύγκριση ακυρώθηκε.";}catch(Exception ex){_status.Text=ex.Message;}finally{_job?.Dispose();_job=null;UpdateEnabled();}}
}
