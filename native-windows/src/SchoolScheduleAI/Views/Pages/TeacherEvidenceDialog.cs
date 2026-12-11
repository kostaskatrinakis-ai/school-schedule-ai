using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
namespace SchoolScheduleAI.Views.Pages;
public static class TeacherEvidenceDialog
{
    public static async Task ShowAsync(AppServices services,JsonObject school,string teacherId,JsonObject report)
    {
        var teachers = ScheduleData.Objects(report["teacher_reports"]).ToArray();
        if (teachers.Length == 0) { await services.Dialogs.InfoAsync("Αναφορά εκπαιδευτικού", "Δεν υπάρχουν στοιχεία στο επιλεγμένο πρόγραμμα."); return; }
        var window = new Window { Title = "Αναλυτική αναφορά εκπαιδευτικού", Width = 1100, Height = 760, WindowStartupLocation = WindowStartupLocation.CenterOwner };
        window.Content = BuildPanel(services, school, teacherId, report);
        await window.ShowFittedDialogAsync(services.Dialogs.Owner!);
    }
    public static Control BuildPanel(AppServices services, JsonObject school, string teacherId, JsonObject report)
    {
        var teachers = ScheduleData.Objects(report["teacher_reports"]).ToArray();
        if (teachers.Length == 0) return new TextBlock { Text = "Δεν υπάρχουν στοιχεία στο επιλεγμένο πρόγραμμα." };
        var choices = teachers.Select(t => new EntityChoice(ScheduleData.S(t, "teacher_id"), ScheduleData.S(t, "teacher_name"))).ToArray();
        var selector = new ComboBox { ItemsSource = choices, MinWidth = 280 };
        selector.SelectedItem = choices.FirstOrDefault(x => x.Id == teacherId) ?? choices[0];
        var tabs = new TabControl();
        var status = new TextBlock { TextWrapping = TextWrapping.Wrap };
        JsonObject snapshot = new();
        void Render()
        {
            var id = (selector.SelectedItem as EntityChoice)?.Id;
            var teacher = teachers.First(t => ScheduleData.S(t, "teacher_id") == id);
            snapshot = Snapshot(school, teacher, report);
            tabs.Items.Clear();
            foreach (var table in ScheduleData.Objects(snapshot["tables"])) tabs.Items.Add(new TabItem { Header = ScheduleData.S(table, "title"), Content = new ScrollViewer { HorizontalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto, Content = Table(table) } });
            tabs.SelectedIndex = 0;
        }
        selector.SelectionChanged += (_, _) => Render(); Render();
        var export = Controls.Ui.Button("Εξαγωγή αναφοράς Excel", async () =>
        {
            var path = await services.Dialogs.SaveFileAsync("Αναφορά εκπαιδευτικού", "teacher-report.xlsx", ["*.xlsx"]);
            if (path is null) return;
            var payload = snapshot.DeepClone().AsObject(); payload["output_path"] = path;
            status.Text = WorkspacePage.ResultMessage(await services.Engine.ControlAsync("export-teacher-report", payload));
        });
        var header = new StackPanel { Spacing = 8, Children = { selector, new TextBlock { Text = ScheduleData.S(report["report_basis"], "source_label", "Επιλεγμένο εβδομαδιαίο πρόγραμμα"), TextWrapping = TextWrapping.Wrap } } };
        var grid = new Grid { Margin = new Thickness(18), RowDefinitions = new RowDefinitions("Auto,*,Auto,Auto"), RowSpacing = 10 };
        grid.Children.Add(header); Grid.SetRow(tabs, 1); grid.Children.Add(tabs); Grid.SetRow(status, 2); grid.Children.Add(status); Grid.SetRow(export, 3); grid.Children.Add(export);
        grid.Height = 620; return grid;
    }

    private static Control Table(JsonObject table)
    {
        var headers=table["headers"]!.AsArray();var grid=new Grid{Margin=new Thickness(8),ColumnDefinitions=new ColumnDefinitions(string.Join(",",headers.Select(_=>"Auto")))};
        void Add(string text,int row,int column,bool header=false)
        {
            var block=new SelectableTextBlock{Text=text,TextWrapping=TextWrapping.Wrap,MaxWidth=headers.Count==1?950:330,MinWidth=100,FontWeight=header?FontWeight.SemiBold:FontWeight.Normal};
            var border=new Border{Child=block,Padding=new Thickness(9),BorderThickness=new Thickness(0,0,0,1),BorderBrush=Brushes.Gray};Grid.SetRow(border,row);Grid.SetColumn(border,column);grid.Children.Add(border);
        }
        grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto));for(var c=0;c<headers.Count;c++)Add(headers[c]!.ToString(),0,c,true);
        var row=1;foreach(var cells in table["rows"]!.AsArray().OfType<JsonArray>()){grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto));for(var c=0;c<cells.Count;c++)Add(cells[c]?.ToString()??"—",row,c);row++;}
        return grid;
    }
    private static JsonObject Snapshot(JsonObject school,JsonObject teacher,JsonObject report)
    {
        string V(JsonNode? node,string key)=>ScheduleData.S(node,key,"—");
        string Periods(JsonNode? value)=>value is JsonArray a&&a.Count>0?string.Join(", ",a.Select(x=>x+"η")):"—";
        JsonArray Arr(IEnumerable<string> values)=>new(values.Select(x=>(JsonNode?)JsonValue.Create(x)).ToArray());
        JsonObject Table(string title,string[] headers,IEnumerable<string[]> rows)=>new(){["title"]=title,["headers"]=Arr(headers),["rows"]=new JsonArray(rows.Select(x=>(JsonNode?)Arr(x)).ToArray())};
        var summary=new[]{("Διδακτικές περίοδοι","total_hours"),("Εσωτερικά κενά","total_gaps"),("Ημέρες διδασκαλίας","days_present"),("Ανατεθειμένες ώρες","assigned_hours"),("Δηλωμένο εβδομαδιαίο ωράριο","declared_weekly_hours"),("Ακάλυπτες αναθέσεις","missing_hours"),("Επιπλέον τοποθετήσεις","extra_hours"),("Αριθμητικός ημερήσιος στόχος","target_per_day"),("Άθροισμα ημερήσιων αποκλίσεων","daily_deviation")}.Select(x=>new[]{x.Item1,V(teacher,x.Item2)});
        var days=ScheduleData.Objects(teacher["days"]).Select(d=>new[]{V(d,"day_label"),Periods(d["lesson_periods"]),Periods(d["gap_periods"]),d["first_period"] is null?"Χωρίς διδασκαλία":$"{d["first_period"]}η–{d["last_period"]}η",string.Join("\n",ScheduleData.Objects(d["lessons"]).Select(l=>$"{l["period"]}η · {l["subject"]} · {l["section"]} · {l["room"]}"+(ScheduleData.B(l,"co_teaching")?" · Συνδιδασκαλία":""))),Periods(d["collision_periods"])});
        var rules=ScheduleData.Objects(teacher["rules"]).Select(r=>new[]{V(r,"label"),V(r,"target"),V(r,"detail"),ScheduleData.B(r,"is_hard")?"Υποχρεωτικός":"Προτίμηση",ScheduleData.B(r,"is_hard")?"—":V(r,"weight"),V(r,"status") switch{"satisfied"=>"Ικανοποιείται","violated"=>"Παραβιάζεται",_=>"Δεν αξιολογήθηκε"},V(r,"message"),V(r,"source")+" · "+V(r,"relation")});
        var assignments=ScheduleData.Objects(teacher["assignments"]).Select(a=>new[]{V(a,"subject"),V(a,"section"),V(a,"assigned_hours"),V(a,"scheduled_hours"),V(a,"missing_hours"),V(a,"extra_hours"),ScheduleData.B(a,"co_teaching")?"Συνδιδασκαλία":"Κύρια ανάθεση"});
        var staffing=ScheduleData.Objects(teacher["staffing_deficits"]).Select(s=>new[]{V(s,"section"),V(s,"subject"),V(s,"missing_hours"),V(s,"message")});
        var objectives=ScheduleData.Objects(report["objectives"]).Select(o=>new[]{V(o,"label"),ScheduleData.B(o,"enabled")?"Ενεργός":"Ανενεργός","Δεν αποδεικνύει αιτία συγκεκριμένης τοποθέτησης ή ατομική βέλτιστη λύση."});
        var observations=(teacher["observations"] as JsonArray??[]).Select(x=>x?.ToString()??"").Concat(new[]{V(teacher,"shared_rule_limit"),V(teacher,"proof_limit"),"Οι ελλείψεις στελέχωσης αφορούν τα σχετικά τμήματα. Δεν αποτελούν προσωπική ακάλυπτη ανάθεση, διδασκαλία ή εποπτεία."}).Select(x=>new[]{x});
        return new(){["school_name"]=V(school,"school_name"),["teacher_name"]=V(teacher,"teacher_name"),["source"]=ScheduleData.S(report["report_basis"],"source_label","Επιλεγμένο εβδομαδιαίο πρόγραμμα"),["tables"]=new JsonArray(
            Table("Σύνοψη",["Μέγεθος","Τιμή"],summary),Table("Ημέρες",["Ημέρα","Ώρες διδασκαλίας","Εσωτερικά κενά","Εύρος διδασκαλίας","Μαθήματα","Συγκρούσεις"],days),
            Table("Κανόνες",["Κανόνας","Αφορά","Περιγραφή","Αυστηρότητα","Βάρος","Έλεγχος","Εύρημα","Προέλευση"],rules),Table("Αναθέσεις",["Μάθημα","Τμήμα","Ανάθεση ωρών","Τοποθετημένες ώρες","Ακάλυπτες ώρες","Επιπλέον ώρες","Συμμετοχή"],assignments),
            Table("Στελέχωση",["Τμήμα","Μάθημα","Ώρες χωρίς ανάθεση","Παρατήρηση"],staffing),Table("Στόχοι",["Στόχος προτίμησης","Κατάσταση","Ερμηνεία"],objectives),Table("Τεκμηρίωση",["Παρατηρήσεις και όρια"],observations))};
    }
}
