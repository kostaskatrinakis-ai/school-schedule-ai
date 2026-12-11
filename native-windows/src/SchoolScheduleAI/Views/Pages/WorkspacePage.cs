using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using SchoolScheduleAI.Services;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Views.Pages;
public abstract class WorkspacePage : UserControl
{
    protected readonly AppServices Services;
    protected JsonObject School = new();
    protected readonly StackPanel Body = new() { Spacing=16 };
    protected readonly WrapPanel Actions = new() { Orientation=Orientation.Horizontal };
    protected readonly TextBlock Status = new() { TextWrapping=TextWrapping.Wrap };
    private readonly ProgressBar _progress=new() { IsIndeterminate=true,IsVisible=false,Height=3 };
    private readonly Button _cancel=new() { Content="Ακύρωση",IsVisible=false };
    private CancellationTokenSource? _job;
    private CancellationTokenSource? _reload;
    protected bool IsPageAttached { get; private set; }
    protected WorkspacePage(AppServices services,string title,string caption,bool showIntro=true)
    {
        Services=services;
        _cancel.Click+=(_,_)=>_job?.Cancel();
        var panel=new StackPanel { Spacing=16,Children={new TextBlock { Text=title,Classes={"heading"}}, new TextBlock {Text=caption,TextWrapping=TextWrapping.Wrap,Classes={"workspace-copy"}},Actions,_progress,_cancel,Status,Body}};
        if(!showIntro){panel.Children.RemoveAt(0);panel.Children.RemoveAt(0);}
        Actions.IsVisible=false;Actions.Children.CollectionChanged+=(_,_)=>Actions.IsVisible=Actions.Children.Count>0;
        Status.IsVisible=false;Status.PropertyChanged+=(_,e)=>{if(e.Property==TextBlock.TextProperty)Status.IsVisible=!string.IsNullOrEmpty(Status.Text);};
        Content=new ScrollViewer {Content=panel,HorizontalScrollBarVisibility=Avalonia.Controls.Primitives.ScrollBarVisibility.Disabled};
        AttachedToVisualTree+=async(_,_)=>{IsPageAttached=true;await ReloadAsync();};
        DetachedFromVisualTree+=(_,_)=>{IsPageAttached=false;_reload?.Cancel();_job?.Cancel();};
    }
    protected abstract Task RenderAsync();
    protected virtual Task<JsonObject> LoadSchoolAsync(CancellationToken token) => Services.Store.LoadAsync(token);
    protected async Task ReloadAsync()
    {
        if (!IsPageAttached) return;
        _reload?.Cancel();
        using var reload = new CancellationTokenSource();
        _reload = reload;
        bool IsCurrent() => IsPageAttached && !reload.IsCancellationRequested && ReferenceEquals(_reload, reload);
        try
        {
            var school = await LoadSchoolAsync(reload.Token);
            // A detached page, or an older read, must not render or restart a timer.
            if (!IsCurrent()) return;
            School = school;
            await RenderAsync();
        }
        catch (OperationCanceledException) when (reload.IsCancellationRequested) { }
        catch (Exception e) { if (IsCurrent()) Status.Text = e.Message; }
        finally { if (ReferenceEquals(_reload, reload)) _reload = null; }
    }
    protected Button Action(string label,Func<Task> action)
    {
        var button=new Button {Content=label,Margin=new Thickness(0,0,8,8)};
        Avalonia.Automation.AutomationProperties.SetName(button,label);
        var running = false;
        button.Click+=async(_,_)=>{if(running)return;running=true;try{await action();}catch(OperationCanceledException){Status.Text="Η εργασία ακυρώθηκε.";}catch(Exception e){await Services.Dialogs.ErrorAsync(e.Message);}finally{running=false;}};
        return button;
    }
    protected async Task<JsonObject> Command(string command,JsonObject? payload=null,bool bridge=false)
    {
        if(_job is not null) throw new InvalidOperationException("Περιμένετε να ολοκληρωθεί η τρέχουσα εργασία ή ακυρώστε την.");
        _job=new();_progress.IsVisible=true;_cancel.IsVisible=true;
        void Progress(object? s,JsonObject p)=>Dispatcher.UIThread.Post(()=>Status.Text=p["message"]?.ToString()??p["stage"]?.ToString()??"Αναζήτηση προγράμματος…");
        Services.Engine.Progress+=Progress;
        try
        {
            var result=bridge?await Services.Engine.BridgeAsync(command,payload,_job.Token):await Services.Engine.ControlAsync(command,payload,_job.Token);
            Status.Text=ResultMessage(result);Services.Refresh();return result;
        }
        finally{Services.Engine.Progress-=Progress;_job.Dispose();_job=null;_progress.IsVisible=false;_cancel.IsVisible=false;}
    }
    public static string ResultMessage(JsonObject result)
    {
        var lines=new List<string>();
        foreach(var key in new[]{"message","errors","warnings","applied"})
        {
            if(result[key] is JsonArray a) lines.AddRange(a.Select(x=>x?.ToString()??""));
            else if(result[key] is JsonValue value) lines.Add(value.ToString());
        }
        return string.Join("\n",lines.Where(x=>!string.IsNullOrWhiteSpace(x)));
    }
    protected static Border Card(string title,Control content){Controls.Ui.Detach(content);return new(){Classes={"card"},Child=new StackPanel {Spacing=12,Children={new TextBlock{Text=title,FontSize=14,FontWeight=FontWeight.SemiBold},content}}};}
    protected static StackPanel Row(params Control[] items) { var row=new StackPanel {Orientation=Orientation.Horizontal,Spacing=10};foreach(var c in items){Controls.Ui.Detach(c);row.Children.Add(c);}return row; }
    protected static StackPanel Field(string label,Control input)
    {
        Controls.Ui.Detach(input);
        Avalonia.Automation.AutomationProperties.SetName(input,label);
        return new(){Spacing=5,Margin=new Thickness(0,0,10,10),Children={new TextBlock{Text=label},input}};
    }
    protected async Task ShowReport(string title,JsonObject result)
    {
        var window=new Window {Title=title,Width=920,Height=700,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        window.Content=new ScrollViewer{Content=ReportView.Build(result),Margin=new Thickness(20)};
        await window.ShowFittedDialogAsync(Services.Dialogs.Owner!);
    }
}
