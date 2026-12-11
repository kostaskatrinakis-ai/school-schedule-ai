using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Styling;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;
using System.Text.Json;
namespace SchoolScheduleAI.Views.Pages;
public sealed class TimetableGrid : UserControl
{
    private readonly List<(Button Button,TextBlock Text,string Id,string Name)> _colored=[];
    public event Func<Lesson,string,int,Task>? MoveRequested;
    public event Func<Lesson,Task>? LessonSelected;
    public event Func<string,int,Task>? TargetSelected;
    public TimetableGrid(JsonObject school,JsonNode? schedule,string scope,string entityId,string? onlyDay=null,bool compact=false,bool editable=false,string? search=null)
    {
        ActualThemeVariantChanged+=(_,_)=>{foreach(var item in _colored){var colors=SubjectPalette.Get(item.Id,item.Name,ActualThemeVariant==ThemeVariant.Dark);item.Button.Background=new SolidColorBrush(colors.Surface);item.Button.BorderBrush=new SolidColorBrush(colors.Accent);item.Text.Foreground=new SolidColorBrush(colors.Foreground);}};
        var externalSlots = scope == "teacher" ? ExternalSchoolDisplay.Slots(school, entityId) : new Dictionary<string, ExternalSchoolDisplay.Slot>();
        var allLessons = ScheduleData.Lessons(schedule);
        var lessons=allLessons.Where(x=>string.IsNullOrEmpty(entityId)||scope switch{"teacher"=>x.TeacherId==entityId||x.CoTeacherId==entityId,"room"=>x.RoomId==entityId,_=>ScheduleData.SectionContains(school,x.SectionId,entityId)}).ToArray();
        var days=onlyDay is null?ScheduleData.Days(school):[onlyDay];
        var grid=new Grid{ColumnDefinitions=new ColumnDefinitions("92,"+string.Join(",",days.Select(_=>"*"))),MinWidth=92+days.Length*155};
        grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
        for(var p=1;p<=ScheduleData.Periods(school);p++)grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
        void Add(Control c,int row,int col){Grid.SetRow(c,row);Grid.SetColumn(c,col);grid.Children.Add(c);}
        for(var d=0;d<days.Length;d++)Add(new TextBlock{Text=ScheduleData.DayLabel(days[d]),FontWeight=FontWeight.SemiBold,Margin=new Thickness(8)},0,d+1);
        for(var period=1;period<=ScheduleData.Periods(school);period++)
        {
            Add(new TextBlock{Text=ScheduleData.PeriodLabel(period),Margin=new Thickness(5,10),FontSize=12},period,0);
            for(var d=0;d<days.Length;d++)
            {
                var day=days[d];var targetPeriod=period;var stack=new StackPanel{Spacing=5};
                if (externalSlots.TryGetValue($"{day}:{period}", out var external))
                    stack.Children.Add(ExternalSchoolTile.Create(external, compact, lessons.Any(l => l.Day == day && l.Period == period)));
                foreach(var lesson in lessons.Where(x=>x.Day==day&&x.Period==period && (string.IsNullOrWhiteSpace(search) || string.Join(" ",ScheduleData.Name(school,"subjects",x.SubjectId),ScheduleData.Name(school,"teachers",x.TeacherId),ScheduleData.Name(school,"rooms",x.RoomId),ScheduleData.Name(school,"sections",x.SectionId)).Contains(search,StringComparison.CurrentCultureIgnoreCase))))
                {
                    var name=ScheduleData.Name(school,"subjects",lesson.SubjectId);var palette=SubjectPalette.Get(lesson.SubjectId,name,Application.Current?.ActualThemeVariant==ThemeVariant.Dark);
                    var label=$"{name}\n{ScheduleData.Name(school,"teachers",lesson.TeacherId)}\n{ScheduleData.Name(school,"sections",lesson.SectionId)}";
                    var group = ScheduleData.Objects(school["sections"]).FirstOrDefault(s => ScheduleData.S(s,"id")==lesson.SectionId);
                    if (group is not null && ScheduleData.B(group,"is_teaching_group"))
                    {
                        var counts = group["member_student_counts"] as JsonObject;
                        var amount = scope=="section" && counts?[entityId] is not null ? ScheduleData.I(counts,entityId) : ScheduleData.I(group,"count");
                        if (amount > 0) label += $" · {amount} μαθητές";
                    }
                    if(lesson.CoTeacherId.Length>0)label+="\n+ "+ScheduleData.Name(school,"teachers",lesson.CoTeacherId);
                    if(lesson.RoomId.Length>0)label+="\n"+ScheduleData.Name(school,"rooms",lesson.RoomId);
                    var button=new Button{Content=new TextBlock{Text=label,TextWrapping=TextWrapping.Wrap,FontSize=compact?10:12,Foreground=new SolidColorBrush(palette.Foreground)},HorizontalAlignment=HorizontalAlignment.Stretch,Background=new SolidColorBrush(palette.Surface),BorderBrush=new SolidColorBrush(palette.Accent),BorderThickness=new Thickness(3,0,0,0),CornerRadius=new CornerRadius(7),Padding=new Thickness(8)};
                    Avalonia.Automation.AutomationProperties.SetName(button, name + " · " + ScheduleData.Name(school, "sections", lesson.SectionId) + " · " + ScheduleData.DayLabel(day) + $" {period}η");
                    Avalonia.Automation.AutomationProperties.SetAutomationId(button, (editable ? "editor-lesson-" : "schedule-lesson-") + lesson.AssignmentId + "-" + lesson.Index);
                    _colored.Add((button,(TextBlock)button.Content!,lesson.SubjectId,name));
                    button.Click+=async(_,e)=>{e.Handled=true;if(editable){foreach(var tile in _colored)tile.Button.BorderThickness=new Thickness(3,0,0,0);button.BorderThickness=new Thickness(3);}if(LessonSelected is { } handler)await handler(lesson);};
                    if(editable)LessonInteraction.Drag(button,lesson);
                    ToolTip.SetTip(button,editable?"Επεξεργασία μαθήματος · σύρσιμο για μετακίνηση":label);stack.Children.Add(button);
                }
                if (stack.Children.Count == 0) stack.Children.Add(new TextBlock { Text="—", Foreground=Brushes.Gray, HorizontalAlignment=HorizontalAlignment.Center, Margin=new Thickness(0,8) });
                var cell=new Button{Content=stack,VerticalContentAlignment=VerticalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Stretch,MinHeight=compact?52:76,Padding=new Thickness(4),Margin=new Thickness(2),BorderThickness=new Thickness(1),BorderBrush=new SolidColorBrush(Color.Parse("#20808080")),CornerRadius=new CornerRadius(9),Background=new SolidColorBrush(Color.Parse("#06FFFFFF"))};
                Avalonia.Automation.AutomationProperties.SetName(cell, ScheduleData.DayLabel(day) + $" {period}η ώρα");
                Avalonia.Automation.AutomationProperties.SetAutomationId(cell, (editable ? "editor-cell-" : "schedule-cell-") + day + "-" + period);
                if(editable){cell.Click+=async(_,_)=>{if(TargetSelected is { } handler)await handler(day,targetPeriod);};LessonInteraction.Drop(cell,allLessons,l=>lessons.Contains(l),l=>{if(MoveRequested is {} handler)_=handler(l,day,targetPeriod);});}
                Add(cell,period,d+1);
            }
        }
        Content=new ScrollViewer{Content=grid,HorizontalScrollBarVisibility=Avalonia.Controls.Primitives.ScrollBarVisibility.Auto};
    }
}
