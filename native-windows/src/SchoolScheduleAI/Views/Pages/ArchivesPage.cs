using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Views.Pages;
public sealed class ArchivesPage:WorkspacePage
{
    private readonly ComboBox _kind=new(){ItemsSource=new[]{"Όλα","Κανονικά","Έκτακτα"},SelectedIndex=0};
    private readonly TextBox _query=new(){Watermark="Αναζήτηση αποθηκευμένου προγράμματος",MinWidth=280};
    private readonly StackPanel _list=new(){Spacing=10};private JsonObject _archives=new();
    public ArchivesPage(AppServices services):base(services,"Αποθηκευμένα Προγράμματα","Δες τα αποθηκευμένα κανονικά και έκτακτα προγράμματα, εξήγαγέ τα σε Excel ή επανάφερε όσα χρειάζεσαι.")
    {_query.TextChanged+=(_,_)=>RenderList();_kind.SelectionChanged+=(_,_)=>RenderList();}
    protected override async Task RenderAsync()
    {
        Body.Children.Clear();_archives=await Services.Engine.ControlAsync("list-schedule-archives");
        var entries=ScheduleData.Objects(_archives["archives"]).ToArray();
        Body.Children.Add(Card("Σύνοψη",NativeLayout.Stats(("Σύνολο",entries.Length.ToString()),("Κανονικά",entries.Count(x=>ScheduleData.S(x,"kind")=="base").ToString()),("Έκτακτα",entries.Count(x=>ScheduleData.S(x,"kind")=="emergency").ToString()))));
        var kinds=NativeLayout.Segments([("0","Όλα"),("1","Κανονικά"),("2","Έκτακτα")],_kind.SelectedIndex.ToString(),value=>{_kind.SelectedIndex=int.Parse(value);RenderList();});
        Ui.Detach(_list);Body.Children.Add(Card("Αποθηκευμένα",new StackPanel{Spacing=14,Children={NativeLayout.Row(kinds,_query,Action("Ανανέωση",ReloadAsync)),Action("Σύγκριση δύο προγραμμάτων",()=>new ScheduleComparisonDialog(Services,School).ShowAsync()),_list}}));RenderList();
    }
    private void RenderList()
    {
        _list.Children.Clear();
        foreach(var item in ScheduleData.Objects(_archives["archives"]))
        {
            var kind=ScheduleData.S(item,"kind");if(_kind.SelectedIndex==1&&kind!="base")continue;if(_kind.SelectedIndex==2&&kind!="emergency")continue;
            var title=ScheduleData.S(item,"display_label",ScheduleData.S(item,"filename"));if(!title.Contains(_query.Text??"",StringComparison.CurrentCultureIgnoreCase))continue;
            var accent = new Avalonia.Media.SolidColorBrush(Avalonia.Media.Color.Parse(kind == "base" ? "#367DF2" : "#C8891C"));
            var header = new Grid { ColumnDefinitions = new ColumnDefinitions("40,*"), ColumnSpacing = 12 };
            header.Children.Add(new Border { Width = 36, Height = 36, CornerRadius = new CornerRadius(10), Background = new Avalonia.Media.SolidColorBrush(Avalonia.Media.Color.Parse(kind == "base" ? "#20367DF2" : "#20C8891C")), Child = NativeSymbols.Icon(kind == "base" ? "schedule" : "emergency", 22, accent) });
            var heading = new StackPanel { Spacing = 3, Children = { new TextBlock { Text = title, FontWeight = Avalonia.Media.FontWeight.SemiBold, TextWrapping = Avalonia.Media.TextWrapping.Wrap }, Ui.Secondary($"{(kind == "base" ? "Κανονικό" : "Έκτακτο")} · {ScheduleData.S(item, "display_saved_at")}") } };
            Grid.SetColumn(heading, 1); header.Children.Add(heading);
            var details = new StackPanel { Spacing = 8, Children = { header,
                Ui.Secondary(ScheduleData.S(item, "action_label", ScheduleData.S(item, "action"))),
                Ui.Secondary($"{ScheduleData.S(item, "entry_count")} διδακτικές ώρες · {ScheduleData.S(item, "school_name", ScheduleData.S(School, "school_name"))}"),
                new TextBlock { Text = ScheduleData.S(item, "filename") + " · " + ScheduleData.S(item, "snapshot_id"), FontSize = 11, Classes = { "secondary" }, TextWrapping = Avalonia.Media.TextWrapping.Wrap },
                NativeLayout.Row(Action("Εξαγωγή σε Excel", () => Export(item)), Action("Επαναφορά", () => Restore(item)), Action("Διαγραφή", () => Delete(item))) } };
            _list.Children.Add(new Border { Classes = { "inset" }, BorderBrush = accent, Background = new Avalonia.Media.SolidColorBrush(Avalonia.Media.Color.Parse(kind == "base" ? "#12367DF2" : "#12C8891C")), CornerRadius = new CornerRadius(14), Padding = new Thickness(14), Child = details });
        }
        if(_list.Children.Count==0)_list.Children.Add(NativeLayout.Empty("Δεν βρέθηκαν αποθηκευμένα προγράμματα.","","archives"));
    }
    private async Task<JsonObject> Read(JsonObject item)
    {
        var path=Path.GetFullPath(ScheduleData.S(item,"path"),Services.Engine.RuntimeDirectory);var allowed=Path.GetFullPath(Path.Combine(Services.Engine.RuntimeDirectory,"schedule_archives"))+Path.DirectorySeparatorChar;
        if(!Path.GetFullPath(path).StartsWith(allowed,StringComparison.OrdinalIgnoreCase))throw new InvalidDataException("Μη έγκυρη διαδρομή αρχείου.");
        return JsonNode.Parse(await File.ReadAllTextAsync(path))!.AsObject();
    }
    private async Task Preview(JsonObject item)
    {
        var archive=await Read(item);var school=archive["school_data"] as JsonObject??School;var schedule=archive["schedule"]??archive["emergency_plan"]?["repaired_schedule"];
        var scope=new ComboBox{ItemsSource=new[]{"Ανά τμήμα","Ανά εκπαιδευτικό","Ανά αίθουσα"},SelectedIndex=0};
        var entity=new ComboBox{MinWidth=250};var content=new ContentControl();
        string Kind()=>scope.SelectedIndex switch{1=>"teacher",2=>"room",_=>"section"};
        void Render()=>content.Content=new TimetableGrid(school,schedule,Kind(),(entity.SelectedItem as EntityChoice)?.Id??"");
        void Choices(){entity.ItemsSource=ScheduleData.Choices(school,Kind() switch{"teacher"=>"teachers","room"=>"rooms",_=>"sections"});entity.SelectedIndex=0;Render();}
        scope.SelectionChanged+=(_,_)=>Choices();entity.SelectionChanged+=(_,_)=>Render();Choices();
        var layout=new Grid{RowDefinitions=new RowDefinitions("Auto,*"),Margin=new Thickness(18),RowSpacing=12};layout.Children.Add(Row(scope,entity));Grid.SetRow(content,1);layout.Children.Add(content);
        var window=new Window{Title=ScheduleData.S(item,"display_label"),Width=1120,Height=760,Content=layout,WindowStartupLocation=WindowStartupLocation.CenterOwner};await window.ShowFittedDialogAsync(Services.Dialogs.Owner!);
    }
    private async Task Restore(JsonObject item)
    {
        if(!await Services.Dialogs.ConfirmAsync("Επαναφορά προγράμματος","Να επανέλθει το επιλεγμένο πρόγραμμα; Η τρέχουσα κατάσταση θα αρχειοθετηθεί πρώτα."))return;
        await Command("restore-schedule-archive",new(){["path"]=item["path"]?.DeepClone(),["kind"]=item["kind"]?.DeepClone(),["expected_snapshot_id"]=item["snapshot_id"]?.DeepClone(),["expected_source_revision"]=_archives["source_data_revision"]?.DeepClone()});await ReloadAsync();
    }
    private async Task Delete(JsonObject item){if(await Services.Dialogs.ConfirmAsync("Διαγραφή αποθηκευμένου","Η διαγραφή του συγκεκριμένου αρχείου δεν αναιρείται. Συνέχεια;")){await Command("delete-schedule-archive",new(){["path"]=item["path"]?.DeepClone()});await ReloadAsync();}}
    private async Task Export(JsonObject item){var path=await Services.Dialogs.SaveFileAsync("Εξαγωγή αποθηκευμένου","archive.xlsx",["*.xlsx"]);if(path is not null)await Command("export-schedule-archive",new(){["path"]=item["path"]?.DeepClone(),["kind"]=item["kind"]?.DeepClone(),["output_path"]=path});}
    private async Task Compare(JsonObject item)
    {
        if(ScheduleData.S(item,"kind")!="base")
        {
            await Services.Dialogs.InfoAsync("Σύγκριση προγραμμάτων","Η σύγκριση εβδομαδιαίων προγραμμάτων είναι διαθέσιμη για τα κανονικά προγράμματα. Για το έκτακτο πρόγραμμα άνοιξε την προεπισκόπηση.");return;
        }
        await new ScheduleComparisonDialog(Services,School,new JsonObject{["source"]="archive",["path"]=item["path"]?.DeepClone()},new JsonObject{["source"]="base"},"Σύγκριση με τρέχον πρόγραμμα").ShowAsync();
    }
}
