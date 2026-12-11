using System.Diagnostics;
using System.Reflection;
using System.Text.Json.Nodes;
using Avalonia.Controls;
using Avalonia.Threading;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Pages;

internal sealed class FormHarness : IDisposable
{
    internal readonly AppServices Services = new();
    internal int Checks;
    internal const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    internal void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException("ASSERTION FAILED: " + message);
        Checks++;
    }
    internal static void Pump(Task task)
    {
        var deadline = Stopwatch.StartNew();
        while (!task.IsCompleted)
        {
            Dispatcher.UIThread.RunJobs();
            if (deadline.Elapsed > TimeSpan.FromSeconds(90)) throw new TimeoutException("Headless dispatcher task exceeded 90 seconds.");
            Thread.Sleep(5);
        }
        task.GetAwaiter().GetResult();
        Dispatcher.UIThread.RunJobs();
    }
    internal static T Pump<T>(Task<T> task) { Pump((Task)task); return task.GetAwaiter().GetResult(); }
    internal static T Field<T>(ExternalSchoolDialog form, string name) => (T)typeof(ExternalSchoolDialog).GetField(name, Private)!.GetValue(form)!;
    internal static object? Invoke(ExternalSchoolDialog form, string name, params object[] args)
    {
        try { return typeof(ExternalSchoolDialog).GetMethod(name, Private)!.Invoke(form, args); }
        catch (TargetInvocationException e) { throw e.InnerException ?? e; }
    }
    internal static Task SaveTask(ExternalSchoolDialog form) => (Task)Invoke(form, "SaveCommitment")!;
    internal static void Save(ExternalSchoolDialog form) => Pump(SaveTask(form));
    internal static void Select(ExternalSchoolDialog form, string field, string value)
    {
        var box = Field<ComboBox>(form, field);
        box.SelectedItem = ((IEnumerable<EntityChoice>)box.ItemsSource!).Single(c => c.Id == value);
    }
    internal static void Slot(ExternalSchoolDialog form, string day, int period, bool selected) => Field<Dictionary<(string Day,int Period),CheckBox>>(form,"_slots")[(day,period)].IsChecked = selected;
    internal static void Day(ExternalSchoolDialog form, string day, bool selected) => Field<Dictionary<string,CheckBox>>(form,"_days")[day].IsChecked = selected;
    internal ExternalSchoolDialog Open(string school = "new", string teacher = "QA_T1")
    {
        var form = new ExternalSchoolDialog(Services, Read(), teacher, schoolId: school);
        Pump((Task)Invoke(form,"Reload")!);
        Invoke(form,"LoadSchoolWeek",school);
        return form;
    }
    internal JsonObject Read() => Pump(Services.Store.LoadAsync());
    internal static JsonObject[] Rows(JsonObject doc, string key) => ((JsonArray)doc[key]!).OfType<JsonObject>().ToArray();
    internal static string Text(JsonObject doc,string key) => doc[key]?.ToString() ?? "";
    internal static JsonObject[] TeacherRows(JsonObject doc) => Rows(doc,"external_teaching").Where(r => Text(r,"teacher_id")=="QA_T1").ToArray();
    internal JsonObject Overview() => Pump(Services.Engine.ControlAsync("external-school-overview",new(){["teacher_id"]="QA_T1"}));
    internal void Projection(Dictionary<string,int[]> expected)
    {
        var overview = Overview();
        Check(Text(overview,"status") != "error", "Actual engine overview succeeds.");
        var teacher = ((JsonArray)overview["overview"]!["teachers"]!).OfType<JsonObject>().Single();
        foreach(var day in ((JsonArray)teacher["days"]!).OfType<JsonObject>())
        {
            var name = Text(day,"day");
            var want = expected.GetValueOrDefault(name, []);
            var actual = ((JsonArray)day["reserved_travel_periods"]!).Select(p=>p!.GetValue<int>()).ToArray();
            Check(actual.SequenceEqual(want), $"Actual calendar reserved travel {name}: expected [{string.Join(',',want)}], got [{string.Join(',',actual)}].");
        }
    }
    internal void DatabaseMatches()
    {
        var start = new ProcessStartInfo(Path.Combine(AppPaths.RuntimeRoot,".python","python.exe")) { UseShellExecute=false,RedirectStandardOutput=true,RedirectStandardError=true,CreateNoWindow=true };
        start.ArgumentList.Add("-c");
        start.ArgumentList.Add("import sqlite3,json,sys,pathlib; p=pathlib.Path(sys.argv[1]); raw=json.loads((p/'school_data.json').read_text(encoding='utf-8')); c=sqlite3.connect('file:'+str(p/'app_data.sqlite3')+'?mode=ro',uri=True); stored=json.loads(c.execute(\"SELECT value_json FROM app_documents WHERE key='school_data'\").fetchone()[0]); assert stored==raw, 'SQLite differs from JSON'; print('SQLite and JSON identical')");
        start.ArgumentList.Add(AppPaths.RuntimeRoot);
        using var process = Process.Start(start)!;
        var output = process.StandardOutput.ReadToEnd(); var error = process.StandardError.ReadToEnd(); process.WaitForExit();
        Check(process.ExitCode==0,"Persisted SQLite equals JSON: "+output+error);
    }
    internal void Invariants(JsonObject original, string? expectedSchool, int expectedCount=4)
    {
        var current=Read(); var rows=TeacherRows(current);
        Check(rows.Length==expectedCount,$"Teacher has {expectedCount} declarations.");
        Check(rows.Select(r=>Text(r,"id")).Distinct().Count()==rows.Length,"Declaration IDs unique.");
        var cells=rows.SelectMany(r=>((JsonArray)r["periods"]!).Select(p=>Text(r,"day")+":"+p)).ToArray();
        Check(cells.Distinct().Count()==cells.Length,"Teacher lesson cells contain no duplicates.");
        if(expectedSchool is not null) Check(rows.All(r=>Text(r,"school_id")==expectedSchool),"All edited teacher records stay on the same concrete school.");
        Check(JsonNode.DeepEquals(Rows(original,"external_teaching").Single(r=>Text(r,"id")=="QA_OTHER"),Rows(current,"external_teaching").Single(r=>Text(r,"id")=="QA_OTHER")),"Other teacher declaration remains byte-equivalent structurally.");
        Check(JsonNode.DeepEquals(original["teacher_travel"],current["teacher_travel"]),"Manual travel remains unchanged.");
        Check(JsonNode.DeepEquals(Rows(original,"external_schools").Single(r=>Text(r,"id")=="QA_UNKNOWN"),Rows(current,"external_schools").Single(r=>Text(r,"id")=="QA_UNKNOWN")),"Shared unknown school remains unchanged.");
        DatabaseMatches();
    }
    public void Dispose()=>Services.Dispose();
}
