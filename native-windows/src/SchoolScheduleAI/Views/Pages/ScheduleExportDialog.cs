using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Views.Pages;
public sealed class ScheduleExportDialog(AppServices services,JsonObject school,string scope,string? entityId,string? initialFormat=null,bool? includeDuties=null,bool selectedOnly=false)
{
    public async Task ShowAsync()
    {
        var window=new Window{Title="Εξαγωγή προγράμματος",Width=650,SizeToContent=SizeToContent.Height,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        using var lifetime=new CancellationTokenSource();window.Closed+=(_,_)=>lifetime.Cancel();
        var formats=new[]{new EntityChoice("schedule_by_section","Excel ανά τμήμα"),new EntityChoice("schedule_by_teacher","Excel ανά εκπαιδευτικό"),new EntityChoice("schedule_by_day","Excel ανά ημέρα"),new EntityChoice("schedule_full","Excel συνολικό"),new EntityChoice("schedule","Excel επεξεργάσιμο"),new EntityChoice("pdf","PDF για εκτύπωση"),new EntityChoice("html","Ιστοσελίδα HTML"),new EntityChoice("ics","Ημερολόγιο ICS"),new EntityChoice("fet","Αρχείο FET"),new EntityChoice("asc","aSc XML (UTF-8)")};
        var format=new ComboBox{ItemsSource=formats,SelectedIndex=0,HorizontalAlignment=HorizontalAlignment.Stretch};
        if(initialFormat is not null)format.SelectedItem=formats.FirstOrDefault(x=>x.Id==initialFormat)??formats[0];
        var today=TimeZoneInfo.ConvertTimeBySystemTimeZoneId(DateTimeOffset.Now,"Europe/Athens");
        var from=new DatePicker{SelectedDate=today};var to=new DatePicker{SelectedDate=today.AddDays(6)};
        var dated=new CheckBox{Content="Περιορισμός ημερολογίου σε ημερομηνίες",IsChecked=true};var duties=new CheckBox{Content="Συμπερίληψη εφημεριών στο ημερολόγιο"};
        var hasDuties=ScheduleData.Objects(school["duty_assignments"]).Any();duties.IsChecked=includeDuties??hasDuties;
        var selected=new CheckBox{Content=selectedOnly ? "Μόνο η ομάδα «" + ScheduleData.Name(school,"sections",entityId ?? "") + "»" :
            "Μόνο η τρέχουσα επιλογή τμήματος / εκπαιδευτικού",IsChecked=selectedOnly};
        var calendarScopes=new[]{new EntityChoice("all","Συνολικό · διευθυντής / υποδιευθυντής"),new EntityChoice("teacher","Προσωπικό · ανά εκπαιδευτικό"),new EntityChoice("section","Ανά τμήμα")};
        var calendarScope=new ComboBox{ItemsSource=calendarScopes,SelectedItem=calendarScopes.FirstOrDefault(x=>x.Id==scope)??calendarScopes[0],HorizontalAlignment=HorizontalAlignment.Stretch};
        var calendarTarget=new ComboBox{HorizontalAlignment=HorizontalAlignment.Stretch};
        var dutyNote=new TextBlock{TextWrapping=Avalonia.Media.TextWrapping.Wrap};
        var ascNote=new TextBlock{Text="Εξάγεται το αποθηκευμένο βασικό πρόγραμμα σε αρχείο aSc XML με ενσωματωμένη δήλωση UTF-8. Η κωδικοποίηση εφαρμόζεται αυτόματα, χωρίς μετατροπή του αρχείου.",TextWrapping=Avalonia.Media.TextWrapping.Wrap};
        var fetNote = new TextBlock { Text = FetWorkflow.ExportNotice, TextWrapping = Avalonia.Media.TextWrapping.Wrap };
        void UpdateTargets()
        {
            var selectedScope=(calendarScope.SelectedItem as EntityChoice)?.Id??"all";
            var previous=(calendarTarget.SelectedItem as EntityChoice)?.Id??entityId;
            EntityChoice[] choices=selectedScope=="all"?[]:ScheduleData.Choices(school,selectedScope=="teacher"?"teachers":"sections");
            calendarTarget.ItemsSource=choices;calendarTarget.SelectedItem=choices.FirstOrDefault(x=>x.Id==previous)??choices.FirstOrDefault();
        }
        var dates=new StackPanel{Spacing=8,Children={new TextBlock{Text="Από"},from,new TextBlock{Text="Έως"},to}};
        void UpdateOptions()
        {
            var kind=(format.SelectedItem as EntityChoice)?.Id;
            var calendar=kind=="ics";
            ascNote.IsVisible=kind=="asc";
            fetNote.IsVisible = kind == "fet";
            dated.IsVisible=calendar;dates.IsVisible=calendar;duties.IsVisible=calendar;
            calendarScope.IsVisible=calendar;calendarTarget.IsVisible=calendar && (calendarScope.SelectedItem as EntityChoice)?.Id!="all";dutyNote.IsVisible=calendar;
            selected.IsVisible=kind=="pdf";selected.IsEnabled=kind=="pdf" && !string.IsNullOrEmpty(entityId) && (scope is "teacher" or "section");
            if(!selected.IsEnabled)selected.IsChecked=false;
            var selectedScope=(calendarScope.SelectedItem as EntityChoice)?.Id??"all";
            duties.IsEnabled=calendar && hasDuties && dated.IsChecked==true && (selectedScope is "all" or "teacher");
            var teacherHasDuties=ScheduleData.Objects(school["duty_assignments"]).Any(x=>ScheduleData.S(x,"teacher_id")== (calendarTarget.SelectedItem as EntityChoice)?.Id);
            dutyNote.Text=!hasDuties?"Δημιουργήστε πρώτα τις εφημερίες. Εξάγονται μόνο τα μαθήματα.":selectedScope=="teacher"&&!teacherHasDuties?"Δεν υπάρχει ανάθεση εφημερίας για τον επιλεγμένο εκπαιδευτικό.":"Οι ημερομηνίες είναι συμπεριληπτικές, σε ώρα Ελλάδας (Europe/Athens).";
            from.IsEnabled=to.IsEnabled=dated.IsChecked==true;
        }
        calendarScope.SelectionChanged+=(_,_)=>{UpdateTargets();UpdateOptions();};calendarTarget.SelectionChanged+=(_,_)=>UpdateOptions();
        from.SelectedDateChanged+=(_,_)=>{if(to.SelectedDate<from.SelectedDate)to.SelectedDate=from.SelectedDate;};
        format.SelectionChanged+=(_,_)=>UpdateOptions();selected.IsCheckedChanged+=(_,_)=>UpdateOptions();dated.IsCheckedChanged+=(_,_)=>UpdateOptions();UpdateTargets();UpdateOptions();
        var status=new TextBlock{TextWrapping=Avalonia.Media.TextWrapping.Wrap};var export=new Button{Content="Εξαγωγή",HorizontalAlignment=HorizontalAlignment.Right};
        export.Click+=async(_,_)=>
        {
            export.IsEnabled=false;
            try
            {
                var kind=((EntityChoice)format.SelectedItem!).Id;var extension=kind switch{"pdf"=>"pdf","html"=>"html","ics"=>"ics","fet"=>"fet","asc"=>"xml",_=>"xlsx"};
                var path=await services.Dialogs.SaveFileAsync("Αποθήκευση προγράμματος",kind=="asc"?"asc_timetable.xml":"school_schedule."+extension,["*."+extension]);if(path is null)return;
                JsonObject payload=new(){["output_path"]=path};string command;bool bridge=false;
                if(kind=="ics")
                {
                    if(dated.IsChecked==true&&(from.SelectedDate is null||to.SelectedDate is null||to.SelectedDate<from.SelectedDate))throw new InvalidOperationException("Επιλέξτε έγκυρη ημερομηνία έναρξης και λήξης.");
                    var exportScope=(calendarScope.SelectedItem as EntityChoice)?.Id??"all";var targetId=(calendarTarget.SelectedItem as EntityChoice)?.Id;
                    if(exportScope!="all"&&string.IsNullOrEmpty(targetId))throw new InvalidOperationException("Επιλέξτε εκπαιδευτικό ή τμήμα.");
                    command="export-ics";payload=new(){["path"]=path,["scope"]=exportScope,["include_duties"]=duties.IsEnabled&&duties.IsChecked==true,["schedule_kind"]="base",["expected_schedule"]=school["base_schedule"]?.DeepClone(),["expected_teaching_requirements"]=school["teaching_requirements"]?.DeepClone()};
                    if(exportScope!="all")payload["target_id"]=targetId;
                    if(dated.IsChecked==true){payload["date_from"]=from.SelectedDate?.ToString("yyyy-MM-dd");payload["date_to"]=to.SelectedDate?.ToString("yyyy-MM-dd");}
                }
                else if(kind=="fet"){command="export-fet";payload=new(){["path"]=path};}
                else if(kind=="asc"){command="export-asc-xml";payload=new(){["path"]=path,["format"]="timetable"};}
                else if(kind=="html")command="export-public-html";
                else if(kind=="pdf"){command="export-pdf";bridge=true;if(selected.IsChecked==true){payload["scope"]=scope;payload["target_id"]=entityId;}}
                else{command="export-excel";payload["kind"]=kind;}
                var result=bridge?await services.Engine.BridgeAsync(command,payload,lifetime.Token):await services.Engine.ControlAsync(command,payload,lifetime.Token);
                status.Text=WorkspacePage.ResultMessage(result);
                if(File.Exists(path))status.Text+="\n"+path;
            }catch(OperationCanceledException){}catch(Exception e){status.Text=e.Message;}finally{export.IsEnabled=true;}
        };
        var close=new Button{Content="Κλείσιμο"};close.Click+=(_,_)=>window.Close();
        window.MaxHeight=800;window.Content=new ScrollViewer{Content=new StackPanel{Margin=new Thickness(24),Spacing=14,Children={format,ascNote,fetNote,selected,calendarScope,calendarTarget,dated,dates,duties,dutyNote,status,export,close}}};
        await window.ShowFittedDialogAsync(services.Dialogs.Owner!);
    }
}
