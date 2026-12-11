using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
namespace SchoolScheduleAI.Views.Pages;

/// <summary>A captured, revision-checked workspace; only Save commits school data.</summary>
public sealed partial class ScheduleEditorDialog
{
    private readonly AppServices _services;
    private readonly JsonObject _source;
    private readonly string? _planId;
    private readonly Window _window = new() { Title="Επεξεργασία προγράμματος", Width=1220, Height=860, MinWidth=900, MinHeight=650, WindowStartupLocation=WindowStartupLocation.CenterOwner };
    private readonly ContentControl _grid = new();
    private readonly StackPanel _unplaced = new(){Spacing=5};
    private readonly TextBlock _status = new(){TextWrapping=TextWrapping.Wrap};
    private readonly ComboBox _view = new(){ItemsSource=new[]{"Τμήμα","Εκπαιδευτικός","Συνολικό"},SelectedIndex=0,MinWidth=190};
    private readonly ComboBox _entity = new(){MinWidth=210};
    private readonly ComboBox _scope = new(){ItemsSource=new[]{"Εβδομάδα","Ημέρα"},SelectedIndex=0};
    private readonly ComboBox _day = new(){MinWidth=130};
    private readonly ComboBox _lockMode = new(){ItemsSource=new[]{"Όλες οι αλλαγές μου","Μόνο η τελευταία"},SelectedIndex=0};
    private readonly CheckBox _automatic = new(){Content="Αυτόματη προσαρμογή μετά τη μετακίνηση",IsChecked=true};
    private readonly CheckBox _compact = new(){Content="Συμπαγής προβολή"};
    private readonly TextBox _search = new(){Watermark="Αναζήτηση εκπαιδευτικού / τμήματος",MinWidth=230};
    private readonly HashSet<string> _locked = [];
    private readonly Stack<JsonObject> _undo = new(), _redo = new();
    private readonly JsonArray _moves = [];
    private JsonObject _schedule;
    private CancellationTokenSource? _job;
    private bool _changed;
    private string _revision;
    private string ViewScope => _view.SelectedIndex == 1 || _view.SelectedIndex == 2 && _overallAxis.SelectedIndex == 0 ? "teacher":"section";
    private string DraftPath => Path.Combine(AppPaths.DataRoot,"editor-"+(_planId is null?"weekly":Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(_planId)))[..16])+".json");
    public ScheduleEditorDialog(AppServices services, JsonObject school, string? planId=null)
    {
        _services=services;_source=(JsonObject)school.DeepClone();_planId=planId;
        _revision=ScheduleData.S(_source,"_native_expected_revision");_source.Remove("_native_expected_revision");
        var plan=ScheduleData.Objects(_source["emergency_plans"]).FirstOrDefault(x=>ScheduleData.S(x,"id")==planId);
        _schedule=(JsonObject)((plan?["repaired_schedule"]??_source["base_schedule"])?.DeepClone()??new JsonObject{["scheduled_assignments"]=new JsonArray()});
        var days=ScheduleData.Days(_source).Select(x=>new EntityChoice(x,ScheduleData.DayLabel(x))).ToArray();
        _day.ItemsSource=days;_day.SelectedItem=days.FirstOrDefault(x=>x.Id==ScheduleData.S(plan,"day"))??days.FirstOrDefault();
        if(planId is not null){_scope.SelectedIndex=1;_scope.IsEnabled=false;_day.IsEnabled=false;_automatic.IsChecked=false;_automatic.IsEnabled=false;}
        _view.SelectionChanged+=(_,_)=>UpdateEntities();_entity.SelectionChanged+=(_,_)=>Render();_day.SelectionChanged+=(_,_)=>Render();
        _scope.SelectionChanged+=(_,_)=>Render();_compact.IsCheckedChanged+=(_,_)=>Render();_search.TextChanged+=(_,_)=>Render();
        _window.Closing+=(_,e)=>{if(_job is not null){_job.Cancel();e.Cancel=true;}};
        _window.Content=Build();UpdateEntities();
    }
    public async Task ShowAsync()
    {
        if(File.Exists(DraftPath))
        {
            try
            {
                var draft=JsonNode.Parse(await File.ReadAllTextAsync(DraftPath));
                if(draft?["revision"]?.ToString()==_revision&&draft["schedule"] is JsonObject schedule && await _services.Dialogs.ConfirmAsync("Αποθηκευμένο προσχέδιο","Να συνεχιστούν οι μη αποθηκευμένες αλλαγές του επεξεργαστή;"))
                {
                    _schedule=(JsonObject)schedule.DeepClone();_changed=true;
                    foreach(var move in ScheduleData.Objects(draft["moves"]))_moves.Add(move.DeepClone());
                    _locked.Clear();foreach(var id in (draft["locked_teacher_ids"] as JsonArray ?? new JsonArray()))if(id is not null)_locked.Add(id.ToString());
                    Render();
                }
            }catch(Exception e) when(e is IOException or System.Text.Json.JsonException){_status.Text="Το προηγούμενο προσχέδιο δεν μπόρεσε να αναγνωστεί: "+e.Message;}
        }
        await _window.ShowFittedDialogAsync(_services.Dialogs.Owner!);
    }
    private void UpdateEntities()
    {
        var choices=ScheduleData.Choices(_source,ViewScope=="teacher"?"teachers":"sections");var old=(_entity.SelectedItem as EntityChoice)?.Id;
        _entity.ItemsSource=choices;_entity.SelectedItem=choices.FirstOrDefault(x=>x.Id==old)??choices.FirstOrDefault();_entity.IsVisible=_view.SelectedIndex<2;Render();
    }
    private void Render()
    {
        _overallAxis.IsVisible = _view.SelectedIndex == 2;
        _day.IsVisible = _scope.SelectedIndex == 1;
        _undoButton.IsEnabled = _undo.Count > 0 && _job is null; _redoButton.IsEnabled = _redo.Count > 0 && _job is null; _saveButton.IsEnabled = _changed && _job is null;
        _scope.IsEnabled = _planId is null && !_changed && _job is null; _day.IsEnabled = _planId is null && !_changed && _job is null;
        _previousDay.IsEnabled = _day.IsEnabled && _day.SelectedIndex > 0; _nextDay.IsEnabled = _day.IsEnabled && _day.SelectedIndex < _day.ItemCount - 1;
        _previousDay.IsVisible = _nextDay.IsVisible = _scope.SelectedIndex == 1;
        _changeStatus.Text = _changed ? "Μη αποθηκευμένες αλλαγές · αποθήκευσε ή ακύρωσε πριν αλλάξεις εύρος." : "Δεν υπάρχουν αλλαγές";
        var day = _scope.SelectedIndex == 1 ? (_day.SelectedItem as EntityChoice)?.Id : null;
        if (_view.SelectedIndex == 2)
            _grid.Content = new ScheduleOverviewGrid(_source, _schedule, ViewScope == "teacher" ? "teachers" : "sections", null, _compact.IsChecked == true, day, _search.Text,
                l => SelectLesson(l), () => _selectedLesson, (l,d,p) => _ = SafeMove(l,d,p));
        else
        {
            var timetable = new TimetableGrid(_source, _schedule, ViewScope, (_entity.SelectedItem as EntityChoice)?.Id ?? "", day, _compact.IsChecked == true, true, _search.Text);
            timetable.LessonSelected += l => { SelectLesson(l); return Task.CompletedTask; };
            timetable.TargetSelected += (d,p) => _selectedLesson is Lesson lesson ? SafeMove(lesson,d,p) : Task.CompletedTask;
            timetable.MoveRequested += SafeMove; _grid.Content = timetable;
        }
        SelectLesson(null); _unplaced.Children.Clear();
        if(_planId is null && _scope.SelectedIndex==0)
        {
            var entries=ScheduleData.Lessons(_schedule);
            foreach(var req in ScheduleData.Objects(_source["teaching_requirements"]))
            {
                var id=ScheduleData.S(req,"id");var count=entries.Count(x=>x.AssignmentId==id);var missing=ScheduleData.I(req,"hours_per_week")-count;
                if(missing<=0)continue;
                var lesson=new Lesson(id,count,ScheduleData.S(req,"teacher_id"),ScheduleData.S(req,"co_teacher_id"),ScheduleData.S(req,"subject_id"),ScheduleData.S(req,"section_id"),ScheduleData.S(req,"room_id"),ScheduleData.Days(_source)[0],1,new());
                _unplaced.Children.Add(Button($"{missing} ώρες · {ScheduleData.Name(_source,"sections",lesson.SectionId)} · {ScheduleData.Name(_source,"subjects",lesson.SubjectId)} · Τοποθέτηση",()=>{SelectLesson(lesson);return Task.CompletedTask;}));
            }
        }
    }
    private JsonObject Payload(string action) => new(){["action"]=action,["source_data"]=_source.DeepClone(),["source_kind"]=_planId is null?"base":"emergency",["plan_id"]=_planId,["schedule"]=_schedule.DeepClone(),["expected_revision"]=_revision,["edit_scope"]=_scope.SelectedIndex==1?"day":"week",["day"]=(_day.SelectedItem as EntityChoice)?.Id,["locked_teacher_ids"]=new JsonArray(_locked.Select(x=>(JsonNode?)JsonValue.Create(x)).ToArray())};
    private async Task<JsonObject> Run(string command,JsonObject payload)
    {
        if(_job is not null)throw new InvalidOperationException("Περιμένετε να ολοκληρωθεί η τρέχουσα αλλαγή.");
        _job=new();try
        {
            _status.Text="Επεξεργασία…";
            var result=await _services.Engine.ControlAsync(command,payload,_job.Token);
            if(ScheduleData.S(result,"status")=="error")throw new InvalidOperationException(WorkspacePage.ResultMessage(result));
            _status.Text=WorkspacePage.ResultMessage(result);
            if(result["validation"] is JsonArray a && a.Count>0)_status.Text+="\n"+string.Join("\n",a.Select(x=>x?.ToString()));
            return result;
        }finally{_job.Dispose();_job=null;}
    }
    private async Task Move(Lesson lesson,string day,int period)
    {
        var move=new JsonObject{["assignment_id"]=lesson.AssignmentId,["entry_index"]=lesson.Index,["day"]=day,["period"]=period,["scope"]=ViewScope};
        var payload=Payload("move");payload["move"]=move.DeepClone();
        var result=await Run("editor-schedule",payload);if(result["schedule"] is JsonObject schedule){Push(schedule);_moves.Add(move);await Persist();Render();}
        if(_automatic.IsChecked==true && _planId is null)await Optimize();
    }
    private async Task Edit(Lesson lesson)
    {
        var dialog=new Window{Title="Μετακίνηση / ανταλλαγή μαθήματος",Width=480,SizeToContent=SizeToContent.Height,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        var choices=ScheduleData.Days(_source).Where(x=>_scope.SelectedIndex==0 || x==(_day.SelectedItem as EntityChoice)?.Id).Select(x=>new EntityChoice(x,ScheduleData.DayLabel(x))).ToArray();
        var day=new ComboBox{ItemsSource=choices,SelectedItem=choices.FirstOrDefault(x=>x.Id==lesson.Day)};
        var period=new NumericUpDown{Minimum=1,Maximum=ScheduleData.Periods(_source),Value=lesson.Period};
        var content=new StackPanel{Margin=new Thickness(22),Spacing=12,Children={new TextBlock{Text=ScheduleData.Name(_source,"subjects",lesson.SubjectId)},day,period,Button("Μετακίνηση / ανταλλαγή",async()=>{await Move(lesson,((EntityChoice)day.SelectedItem!).Id,(int)(period.Value??1));dialog.Close();})}};
        if(_planId is null&&_scope.SelectedIndex==0&&ScheduleData.Lessons(_schedule).Any(x=>x.AssignmentId==lesson.AssignmentId&&x.Index==lesson.Index))content.Children.Add(Button("Μεταφορά εκτός πλέγματος",async()=>{var payload=Payload("unplace");payload["move"]=new JsonObject{["assignment_id"]=lesson.AssignmentId,["entry_index"]=lesson.Index};var result=await Run("editor-schedule",payload);if(result["schedule"] is JsonObject s){Push(s);_moves.Clear();await Persist();Render();}dialog.Close();}));
        dialog.Content=content;await dialog.ShowFittedDialogAsync(_window);
    }
    private JsonObject Capture()=>new(){["schedule"]=_schedule.DeepClone(),["moves"]=_moves.DeepClone()};
    private void Restore(JsonObject state){_schedule=(JsonObject)state["schedule"]!.DeepClone();_moves.Clear();foreach(var move in ScheduleData.Objects(state["moves"]))_moves.Add(move.DeepClone());}
    private void EnsureIdle(){if(_job is not null)throw new InvalidOperationException("Περιμένετε να ολοκληρωθεί η εργασία ή επιλέξτε Διακοπή.");}
    private void Push(JsonObject schedule){_undo.Push(Capture());_redo.Clear();_schedule=(JsonObject)schedule.DeepClone();_changed=true;}
    private async Task Undo(){EnsureIdle();if(_undo.Count==0)return;_redo.Push(Capture());Restore(_undo.Pop());_changed=true;await Persist();Render();}
    private async Task Redo(){EnsureIdle();if(_redo.Count==0)return;_undo.Push(Capture());Restore(_redo.Pop());_changed=true;await Persist();Render();}
    private async Task Optimize()
    {
        if(_planId is not null){_status.Text="Η αυτόματη προσαρμογή αφορά το εβδομαδιαίο πρόγραμμα.";return;}
        var payload=Payload("optimize");payload["moves"]=_moves.DeepClone();payload["lock_mode"]=_lockMode.SelectedIndex==1?"last":"all";
        var result=await Run("editor-optimize",payload);
        if((result["schedule"]??result["base_schedule"]) is JsonObject schedule){Push(schedule);await Persist();Render();}
    }
    private async Task Save()
    {
        if(!_changed){_status.Text="Δεν υπάρχουν αλλαγές.";return;}
        var result=await Run("editor-schedule",Payload("save"));
        if(result["saved"]?.GetValue<bool>()==true){File.Delete(DraftPath);_changed=false;_services.Refresh();_window.Close();}
    }
    private async Task Export()
    {
        var path=await _services.Dialogs.SaveFileAsync("Εξαγωγή εμφανιζόμενου προσχεδίου","schedule-draft.xlsx",["*.xlsx"]);if(path is null)return;
        var payload=Payload("export");payload["output_path"]=path;await Run("editor-schedule",payload);
    }
    private async Task Discard(){EnsureIdle();if(await _services.Dialogs.ConfirmAsync("Απόρριψη","Να απορριφθεί το μη αποθηκευμένο προσχέδιο;")){File.Delete(DraftPath);_changed=false;_window.Close();}}
    private async Task Persist()
    {
        Directory.CreateDirectory(AppPaths.DataRoot);var temporary=DraftPath+".tmp";
        await File.WriteAllTextAsync(temporary,new JsonObject{["revision"]=_revision,["schedule"]=_schedule.DeepClone(),["moves"]=_moves.DeepClone(),["locked_teacher_ids"]=new JsonArray(_locked.Select(x=>(JsonNode?)JsonValue.Create(x)).ToArray())}.ToJsonString());File.Move(temporary,DraftPath,true);
    }
    private Button Button(string text,Func<Task> action)
    {
        var button=new Button{Content=text};button.Click+=async(_,_)=>{try{await action();}catch(OperationCanceledException){_status.Text="Η εργασία διακόπηκε. Το προσχέδιο διατηρείται.";}catch(Exception e){_status.Text=e.Message;await _services.Dialogs.ErrorAsync(e.Message);}};return button;
    }
    private static void Put(Grid grid,Control control,int row){Grid.SetRow(control,row);grid.Children.Add(control);}
}
