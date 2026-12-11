using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using System.IO;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
namespace SchoolScheduleAI.Views.Pages;

public sealed class ScheduleArchiveReloadDialog
{
    private readonly AppServices _services;
    private readonly Window _window=new(){Title="Επαναφόρτωση αποθηκευμένου προγράμματος",Width=760,Height=620,WindowStartupLocation=WindowStartupLocation.CenterOwner};
    private readonly ComboBox _kind=new(){ItemsSource=new[]{"Κανονικά","Έκτακτα","Όλα"},SelectedIndex=0};
    private readonly StackPanel _list=new(){Spacing=8};
    private readonly TextBlock _status=new(){TextWrapping=Avalonia.Media.TextWrapping.Wrap};
    private JsonObject _archives=new();
    private CancellationTokenSource? _job;
    public ScheduleArchiveReloadDialog(AppServices services){_services=services;_window.Closed+=(_,_)=>_job?.Cancel();_window.Content=Build();_kind.SelectionChanged+=async(_,_)=>await Safe(Load);}
    public async Task ShowAsync(){await Safe(Load);await _window.ShowFittedDialogAsync(_services.Dialogs.Owner!);}
    private Control Build()=>new ScrollViewer{Content=new StackPanel{Margin=new Thickness(22),Spacing=12,Children={new TextBlock{Text="Επίλεξε αποθηκευμένο πρόγραμμα. Πριν την επαναφορά αρχειοθετείται η τρέχουσα κατάσταση.",TextWrapping=Avalonia.Media.TextWrapping.Wrap},new WrapPanel{Children={_kind,Button("Ανανέωση",Load)}},_status,_list}}};
    private string Kind()=>_kind.SelectedIndex switch{1=>"emergency",2=>"all",_=>"base"};
    private async Task Load()
    {
        _list.Children.Clear();_status.Text="Φόρτωση αρχείων…";
        _job=new();_archives=await _services.Engine.ControlAsync("list-schedule-archives",new JsonObject{["kind"]=Kind()},_job.Token);
        _status.Text=WorkspacePage.ResultMessage(_archives);Render();
        _job?.Dispose();_job=null;
    }
    private void Render()
    {
        _list.Children.Clear();
        foreach(var item in ScheduleData.Objects(_archives["archives"]))
        {
            var title=ScheduleData.S(item,"display_label",ScheduleData.S(item,"filename"));
            var meta=$"{ScheduleData.S(item,"display_saved_at")} · {ScheduleData.S(item,"kind")} · {ScheduleData.S(item,"entry_count")} ώρες";
            _list.Children.Add(new Border{Classes={"card"},Child=new StackPanel{Spacing=8,Children={new TextBlock{Text=title,FontWeight=Avalonia.Media.FontWeight.SemiBold},new TextBlock{Text=meta,Classes={"secondary"}},new WrapPanel{Children={Button("Επαναφορά…",()=>Restore(item)),Button("Προεπισκόπηση",()=>Preview(item))}}}}});
        }
        if(_list.Children.Count==0)_list.Children.Add(new TextBlock{Text="Δεν υπάρχουν αποθηκευμένα προγράμματα για αυτόν τον τύπο."});
    }
    private async Task Restore(JsonObject item)
    {
        if(!await _services.Dialogs.ConfirmAsync("Επαναφορά προγράμματος","Να επανέλθει το επιλεγμένο πρόγραμμα;"))return;
        _job=new();var result=await _services.Engine.ControlAsync("restore-schedule-archive",new JsonObject{["path"]=item["path"]?.DeepClone(),["kind"]=item["kind"]?.DeepClone(),["expected_snapshot_id"]=item["snapshot_id"]?.DeepClone(),["expected_source_revision"]=_archives["source_data_revision"]?.DeepClone()},_job.Token);
        _status.Text=WorkspacePage.ResultMessage(result);_services.Refresh();_job?.Dispose();_job=null;await Load();
    }
    private async Task<JsonObject> Read(JsonObject item)
    {
        var rawPath=ScheduleData.S(item,"path");
        var path=Path.GetFullPath(rawPath,_services.Engine.RuntimeDirectory);
        var allowed=Path.GetFullPath(Path.Combine(_services.Engine.RuntimeDirectory,"schedule_archives"))+Path.DirectorySeparatorChar;
        if(!path.StartsWith(allowed,StringComparison.OrdinalIgnoreCase))throw new InvalidDataException("Μη έγκυρη διαδρομή αρχείου.");
        return JsonNode.Parse(await File.ReadAllTextAsync(path))?.AsObject()??throw new InvalidDataException("Μη έγκυρο αρχείο προγράμματος.");
    }
    private async Task Preview(JsonObject item)
    {
        var archive=await Read(item);
        var school=archive["school_data"] as JsonObject??await _services.Store.LoadAsync();
        var schedule=archive["schedule"]??archive["emergency_plan"]?["repaired_schedule"];
        var scope=new ComboBox{ItemsSource=new[]{"Ανά τμήμα","Ανά εκπαιδευτικό","Ανά αίθουσα"},SelectedIndex=0};
        var entity=new ComboBox{MinWidth=260};
        var content=new ContentControl();
        var details=new TextBlock{Classes={"secondary"},TextWrapping=Avalonia.Media.TextWrapping.Wrap,Text=$"{ScheduleData.S(item,"display_saved_at")} · {ScheduleData.S(item,"entry_count")} διδακτικές ώρες"};
        string Kind()=>scope.SelectedIndex switch{1=>"teacher",2=>"room",_=>"section"};
        void Render()=>content.Content=entity.SelectedItem is EntityChoice selected?new TimetableGrid(school,schedule,Kind(),selected.Id,compact:true):new TextBlock{Text="Δεν υπάρχουν διαθέσιμες εγγραφές."};
        void Choices()
        {
            entity.ItemsSource=ScheduleData.Choices(school,Kind() switch{"teacher"=>"teachers","room"=>"rooms",_=>"sections"});
            entity.SelectedIndex=0;
            Render();
        }
        scope.SelectionChanged+=(_,_)=>Choices();
        entity.SelectionChanged+=(_,_)=>Render();
        Choices();
        var window=new Window{Title="Προεπισκόπηση αποθηκευμένου προγράμματος",Width=980,Height=720,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        window.Content=new DockPanel{Margin=new Thickness(18),Children={new StackPanel{Spacing=10,Children={details,new WrapPanel{Children={scope,entity}},content}}}};
        await window.ShowFittedDialogAsync(_services.Dialogs.Owner!);
    }
    private Button Button(string label,Func<Task> action){var b=new Button{Content=label,Margin=new Thickness(0,0,8,8)};b.Click+=async(_,_)=>await Safe(action);return b;}
    private async Task Safe(Func<Task> action){try{await action();}catch(OperationCanceledException){_status.Text="Η εργασία ακυρώθηκε.";}catch(Exception ex){_status.Text=ex.Message;}finally{_job?.Dispose();_job=null;}}
}
