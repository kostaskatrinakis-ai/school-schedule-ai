using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Services;
public sealed class AppServices : IDisposable
{
    private readonly string _sessionPath=Path.Combine(AppPaths.DataRoot,"workspace-drafts.json");
    public UserPreferences Preferences { get; } = new();
    public SecureStorage SecureStorage { get; } = new();
    public DialogService Dialogs { get; } = new();
    public PythonEngine Engine { get; }
    public SchoolStore Store { get; }
    public JsonObject Session { get; private set; } = new();
    public event EventHandler? RefreshRequested;
    public Func<string,Task>? AssistantActionHandler { get; set; }
    public Func<string,Task>? NavigationHandler { get; set; }
    public Task RequestNavigationAsync(string page) => NavigationHandler?.Invoke(page)
        ?? Task.FromException(new InvalidOperationException("Η πλοήγηση δεν έχει ολοκληρώσει την αρχικοποίησή της."));
    public Task RequestAssistantActionAsync(string action) => AssistantActionHandler?.Invoke(action)
        ?? Task.FromException(new InvalidOperationException("Ο βοηθός δεν έχει ολοκληρώσει την αρχικοποίησή του."));
    public AppServices()
    {
        Engine=new PythonEngine();Store=new SchoolStore(Engine);
        try{if(File.Exists(_sessionPath))Session=JsonNode.Parse(File.ReadAllText(_sessionPath))?.AsObject()??new();}
        catch(Exception ex) when(ex is IOException or System.Text.Json.JsonException){Diagnostics.Write("Workspace drafts",ex.Message);}
    }
    public string RuntimeDirectory => Engine.RuntimeDirectory;
    public void SaveSession()
    {
        Directory.CreateDirectory(AppPaths.DataRoot);
        var temporary=_sessionPath+".tmp";File.WriteAllText(temporary,Session.ToJsonString());File.Move(temporary,_sessionPath,true);
    }
    public void Refresh() => RefreshRequested?.Invoke(this, EventArgs.Empty);
    public void Dispose(){try{SaveSession();}catch(Exception ex){Diagnostics.Write("Workspace drafts",ex.Message);}Engine.Dispose();}
}
