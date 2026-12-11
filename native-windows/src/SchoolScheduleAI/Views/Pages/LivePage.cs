using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Controls;
using SchoolScheduleAI.ViewModels.Pages;
namespace SchoolScheduleAI.Views.Pages;
public sealed class LivePage:WorkspacePage
{
    private readonly ComboBox _plan=new(){MinWidth=350};
    private bool _settingPlan;
    private readonly ComboBox _mode=new(){ItemsSource=new[]{"Τρέχουσα ώρα","Χειροκίνητη επιλογή"},SelectedIndex=0};
    private readonly ComboBox _day=new();private readonly NumericUpDown _period=new(){Minimum=1,Maximum=12,Value=1};
    private readonly TextBox _query=new(){Watermark="Αναζήτηση εκπαιδευτικού…",MinWidth=220};
    private readonly CheckBox _active=new(){Content="Μόνο όσοι έχουν μάθημα"};
    private readonly CheckBox _autoRefresh=new(){Content="Αυτόματη ανανέωση",IsChecked=true};
    private readonly NumericUpDown _refreshSeconds=new(){Minimum=10,Maximum=300,Increment=10,Value=30,Width=120};
    private readonly ContentControl _rows=new();
    private readonly ContentControl _stats=new();
    private readonly TextBlock _updated=new();
    private readonly TextBlock _clock=new();private readonly DispatcherTimer _timer=new(){Interval=TimeSpan.FromSeconds(30)};
    public LivePage(AppServices services):base(services,"Live","Ζωντανή εικόνα διδασκαλίας και ώρα έναρξης του επόμενου μαθήματος κάθε καθηγητή.")
    {

        _timer.Tick+=async(_,_)=>{if(IsPageAttached&&(_mode.SelectedIndex==0||_autoRefresh.IsChecked==true))await ReloadAsync();};
        AttachedToVisualTree+=(_,_)=>UpdateTimer();DetachedFromVisualTree+=(_,_)=>_timer.Stop();
        _plan.SelectionChanged+=(_,_)=>{if(_settingPlan)return;var day=_mode.SelectedIndex==0?DateTime.Now.DayOfWeek.ToString():(_day.SelectedItem as EntityChoice)?.Id??"Monday";Services.Session["live_plan"]=new JsonObject{["plan_id"]=(_plan.SelectedItem as EntityChoice)?.Id??"",["day"]=day,["date"]=DateTime.Now.ToString("yyyy-MM-dd")};Update();};
        _mode.SelectionChanged+=(_,_)=>Update();_day.SelectionChanged+=(_,_)=>Update();_period.ValueChanged+=(_,_)=>Update();_query.TextChanged+=(_,_)=>Update();_active.IsCheckedChanged+=(_,_)=>Update();_autoRefresh.IsCheckedChanged+=(_,_)=>UpdateTimer();_refreshSeconds.ValueChanged+=(_,_)=>UpdateTimer();
    }
    protected override Task RenderAsync()
    {
        Body.Children.Clear(); _period.Maximum = ScheduleData.Periods(School);
        foreach (var control in new Control[] { _plan, _day, _period, _query, _active, _autoRefresh, _refreshSeconds, _rows, _stats, _updated, _clock }) Ui.Detach(control);
        var days=ScheduleData.Days(School).Select(x=>new EntityChoice(x,ScheduleData.DayLabel(x))).ToArray();var current=(_day.SelectedItem as EntityChoice)?.Id;
        _day.ItemsSource=days;_day.SelectedItem=days.FirstOrDefault(x=>x.Id==current)??days.FirstOrDefault();
        if(!ScheduleData.Lessons(School["base_schedule"]).Any())
        {
            Body.Children.Add(Card("Live",NativeLayout.Empty("Δεν υπάρχει αποθηκευμένο εβδομαδιαίο πρόγραμμα","Δημιουργήστε ή αποδεχτείτε πρώτα πρόγραμμα από τη σελίδα Πρόγραμμα.","schedule"))); return Task.CompletedTask;
        }
        var periods=NativeLayout.Row(Enumerable.Range(1,ScheduleData.Periods(School)).Select(p=>NativeLayout.Cell($"{p}η · {ScheduleData.PeriodTime(p).Start:hh\\:mm}–{ScheduleData.PeriodTime(p).End:hh\\:mm}")).ToArray());
        Body.Children.Add(Card("Live Έλεγχος",new StackPanel{Spacing=14,Children={
            NativeLayout.Row(Action("Επανέλεγχος Δεδομένων",ReloadAsync),Action("Άνοιγμα Assistant",()=>Services.RequestAssistantActionAsync("open")),Action("Δημιουργία Προγράμματος",async()=>
            {
                var result=await Command("generate-schedule-candidate");
                if(result["base_schedule"] is not null||result["candidate"] is not null)
                {
                    Services.Session["schedule_candidate"]=result.DeepClone();Services.SaveSession();
                    var saved=await Command("accept-schedule-candidate",ScheduleActivation.AcceptancePayload(result));
                    if(saved["saved"]?.ToString().Equals("true",StringComparison.OrdinalIgnoreCase)==true)
                    {Services.Session.Remove("schedule_candidate");Services.SaveSession();}
                    else await Services.Dialogs.ErrorAsync(ResultMessage(saved));
                    await Services.RequestNavigationAsync("schedule");
                }
                else await ShowReport("Δημιουργία Προγράμματος",result);
            })),new Separator(),
            NativeLayout.Row(NativeLayout.Segments([("current","Τρέχουσα ώρα"),("manual","Χειροκίνητη επιλογή")],_mode.SelectedIndex==0?"current":"manual",v=>{_mode.SelectedIndex=v=="current"?0:1;Update();}),_autoRefresh),
            Field("Πρόγραμμα ημέρας",_plan),new Expander{Header="Ρυθμίσεις Live",Content=new StackPanel{Spacing=10,Children={Ui.Secondary("Ωράριο διδακτικών ωρών"),periods,Field("Ανανέωση (δευτ.)",_refreshSeconds)}}},_clock}}));
        Body.Children.Add(Card("Ζωντανή εικόνα ανά ώρα",new StackPanel{Spacing=14,Children={NativeLayout.Row(Field("Ημέρα",_day),Field("Ώρα",_period),_query,_active),_updated,_rows,Ui.Secondary("Το επόμενο μάθημα δείχνει την προγραμματισμένη έναρξη διδασκαλίας. Σε χειροκίνητη επιλογή υπολογίζεται μετά την επιλεγμένη ώρα."),_stats}}));
        UpdateTimer();Update();return Task.CompletedTask;
    }
    private void UpdateTimer()
    {
        _timer.Interval=TimeSpan.FromSeconds((double)(_refreshSeconds.Value??30));
        var active=IsPageAttached&&(_mode.SelectedIndex==0||_autoRefresh.IsChecked==true);
        if(active&&!_timer.IsEnabled)_timer.Start();
        if(!active)_timer.Stop();
        _autoRefresh.IsEnabled=_mode.SelectedIndex!=0;
    }
    private void Update()
    {
        UpdateTimer();
        if (!IsPageAttached) return;
        var displayRows=new List<JsonObject>();var current=_mode.SelectedIndex==0;_day.IsEnabled=!current;_period.IsEnabled=!current;
        var now=DateTime.Now;var day=current?now.DayOfWeek.ToString():(_day.SelectedItem as EntityChoice)?.Id??"Monday";
        var period=current?Enumerable.Range(1,ScheduleData.Periods(School)).FirstOrDefault(p=>{var t=ScheduleData.PeriodTime(p);return now.TimeOfDay>=t.Start&&now.TimeOfDay<t.End;}):(int)(_period.Value??1);
        var selection=Services.Session["live_plan"] as JsonObject;
        var selected=ScheduleData.S(selection,"date")==now.ToString("yyyy-MM-dd")&&ScheduleData.S(selection,"day")==day?ScheduleData.S(selection,"plan_id"):"";
        var plans=ScheduleData.Objects(School["emergency_plans"]).Where(x=>ScheduleData.S(x,"day")==day).ToArray();
        var planChoices=new[]{new EntityChoice("","Κανονικό πρόγραμμα")}.Concat(plans.Select((x,i)=>new EntityChoice(ScheduleData.S(x,"id"),$"Έκτακτο {i+1} · {ScheduleData.DayLabel(day)}"))).ToArray();
        _settingPlan=true;_plan.ItemsSource=planChoices;_plan.SelectedItem=planChoices.FirstOrDefault(x=>x.Id==selected)??planChoices[0];_settingPlan=false;
        var emergency=plans.FirstOrDefault(x=>ScheduleData.S(x,"id")==selected);
        var absent=(emergency?["absent_teacher_ids"] as JsonArray ?? new JsonArray()).Select(x=>x?.ToString()).ToHashSet();
        var absentSections=(emergency?["absent_section_ids"] as JsonArray ?? new JsonArray()).Select(x=>x?.ToString()).ToHashSet();
        var entries=ScheduleData.Lessons(emergency?["repaired_schedule"]??School["base_schedule"]).Where(x=>!absentSections.Contains(x.SectionId)).ToArray();var activeCount=0;
        foreach(var teacher in ScheduleData.Choices(School,"teachers"))
        {
            if(!teacher.Name.Contains(_query.Text??"",StringComparison.CurrentCultureIgnoreCase))continue;
            var lessons=entries.Where(x=>!absent.Contains(teacher.Id)&&(x.TeacherId==teacher.Id||x.CoTeacherId==teacher.Id)&&x.Day==day).OrderBy(x=>x.Period).ToArray();
            var currentLessons=lessons.Where(x=>x.Period==period).ToArray();var lesson=currentLessons.FirstOrDefault();if(lesson is not null)activeCount++;if(_active.IsChecked==true&&lesson is null)continue;
            var next=lessons.FirstOrDefault(x=>current?ScheduleData.PeriodTime(x.Period).Start>now.TimeOfDay:x.Period>period);
            var nextText=next is null?"—":$"{ScheduleData.Name(School,"subjects",next.SubjectId)} · {ScheduleData.Name(School,"sections",next.SectionId)} · {ScheduleData.PeriodTime(next.Period).Start:hh\\:mm}";
            displayRows.Add(new JsonObject{["teacher"]=teacher.Name,["status"]=lesson is null?"Δεν έχει μάθημα":"Έχει μάθημα",["next"]=nextText,
                ["room"]=string.Join(", ",currentLessons.Select(x=>ScheduleData.Name(School,"rooms",x.RoomId)).Distinct()),["section"]=string.Join(", ",currentLessons.Select(x=>ScheduleData.Name(School,"sections",x.SectionId)).Distinct()),
                ["subject"]=string.Join(", ",currentLessons.Select(x=>ScheduleData.Name(School,"subjects",x.SubjectId)).Distinct()),["note"]=absent.Contains(teacher.Id)?"Δηλωμένη απουσία στο έκτακτο":""});
        }
        _rows.Content=displayRows.Count==0?NativeLayout.Empty("Δεν βρέθηκαν καθηγητές με αυτά τα φίλτρα.","", "teachers"):NativeLayout.Table(displayRows,
            ("Καθηγητής",1.5,r=>NativeLayout.Cell(r["teacher"]!.ToString())),("Κατάσταση",1,r=>{var c=NativeLayout.Cell(r["status"]!.ToString());c.Foreground=c.Text=="Έχει μάθημα"?Brushes.SeaGreen:Brushes.SlateGray;return c;}),
            ("Επόμενο μάθημα",2,r=>NativeLayout.Cell(r["next"]!.ToString())),("Αίθουσα",1,r=>NativeLayout.Cell(r["room"]!.ToString())),("Τμήμα",1,r=>NativeLayout.Cell(r["section"]!.ToString())),("Μάθημα",1.5,r=>NativeLayout.Cell(r["subject"]!.ToString())),("Σημείωση",1,r=>NativeLayout.Cell(r["note"]!.ToString())));
        _updated.Text=$"Τελευταία ενημέρωση: {now:HH:mm:ss} · {(period>0?$"{period}η ώρα":"Διάλειμμα / εκτός διδασκαλίας")}";
        _stats.Content=NativeLayout.Stats(("Καθηγητές",displayRows.Count.ToString()),("Έχουν μάθημα",displayRows.Count(r=>r["status"]!.ToString()=="Έχει μάθημα").ToString()),("Δεν έχουν μάθημα",displayRows.Count(r=>r["status"]!.ToString()=="Δεν έχει μάθημα").ToString()));
        _clock.Text=$"{ScheduleData.DayLabel(day)} · {(period>0?$"{period}η ώρα":"Δεν υπάρχει ενεργή διδακτική ώρα τώρα")}";
        Status.Text=$"{ScheduleData.DayLabel(day)} · {(period>0?$"{period}η ώρα":"Διάλειμμα / εκτός διδασκαλίας")} · {activeCount} εκπαιδευτικοί διδάσκουν";
    }
}
