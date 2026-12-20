using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Views.Pages;

public static class FetConnectionTools
{
    private const string RevisionKey="_native_expected_revision";
    public static Control Build(AppServices services)
    {
        var engineChoices=new[]{new EntityChoice("ortools","OR-Tools"),new EntityChoice("fet","FET CLI")};
        var engine=new ComboBox{ItemsSource=engineChoices,MinWidth=180};
        var executable=Ui.Box();executable.Width=365;executable.Watermark="Πλήρης διαδρομή προς fet-cl.exe";
        var status=Ui.Secondary("Φόρτωση ρυθμίσεων FET…");
        var translated=new StackPanel{Spacing=5};
        var unsupported=new StackPanel{Spacing=5};
        JsonObject school=new();JsonObject? lastCapabilities=null;
        string loadedRevision="", checkedRevision="", checkedPath="";
        bool loading=false, suppressEvents=false;

        string CurrentPath()=>string.IsNullOrWhiteSpace(executable.Text)?"":executable.Text.Trim();
        bool CheckCurrent()=>lastCapabilities is not null&&checkedPath==CurrentPath()&&checkedRevision==loadedRevision;
        void Invalidate(string message){lastCapabilities=null;checkedPath="";checkedRevision="";status.Text=message;translated.Children.Clear();unsupported.Children.Clear();}
        async Task Load()
        {
            if(loading)return;loading=true;status.Text="Φόρτωση ρυθμίσεων FET…";
            try
            {
                school=await services.Store.LoadAsync();loadedRevision=ScheduleData.S(school,RevisionKey);
                var rules=school["solver_rules"] as JsonObject??new JsonObject();
                suppressEvents=true;
                engine.SelectedItem=engineChoices.FirstOrDefault(x=>x.Id==ScheduleData.S(rules,"solver_engine","ortools"))??engineChoices[0];
                var storedPath=ScheduleData.S(rules,"fet_executable");
                executable.Text=storedPath.StartsWith("/")?"":storedPath;
                suppressEvents=false;
                lastCapabilities=null;checkedPath="";checkedRevision="";
            }
            finally{loading=false;suppressEvents=false;}
            if((engine.SelectedItem as EntityChoice)?.Id=="fet")await Check();
            else status.Text="OR-Tools ενεργό. Πρόσθεσε FET CLI μόνο αν θέλεις εξωτερική επίλυση.";
        }
        async Task Pick()
        {
            if (loading) return;
            var path=await services.Dialogs.OpenFileAsync("Επιλογή fet-cl.exe",["*.exe"]);
            if(path is null)return;
            executable.Text=path;
            await Check();
        }
        async Task Detect()
        {
            if (loading) return;
            var previous = CurrentPath();
            loading = true;
            try
            {
                Invalidate("Αναζήτηση του fet-cl.exe στον υπολογιστή…");
                var reply = await services.Engine.ControlAsync("detect-fet", new());
                if (CurrentPath() != previous) return;
                var path = FetWorkflow.Text(reply, "executable");
                if (!FetWorkflow.Success(reply) || path.Length == 0)
                {
                    status.Text = FetWorkflow.Failure(reply, "Δεν βρέθηκε το FET. Επίλεξε χειροκίνητα το fet-cl.exe.");
                    return;
                }
                executable.Text = path;
            }
            catch (Exception ex) { status.Text = ex.Message; return; }
            finally { loading = false; }
            await Check();
        }
        async Task Check()
        {
            if(loading)return;
            if (CurrentPath().Length == 0) { Invalidate("Πάτησε «Εντοπισμός FET» ή επίλεξε το fet-cl.exe."); return; }
            loading=true;status.Text="Έλεγχος FET δυνατοτήτων…";translated.Children.Clear();unsupported.Children.Clear();
            var path=CurrentPath();var revision=loadedRevision;
            try
            {
                var result=await services.Engine.ControlAsync("fet-capabilities",new JsonObject{["executable"]=path.Length==0?null:path});
                if(path!=CurrentPath()||revision!=loadedRevision){return;}
                lastCapabilities=result;checkedPath=path;checkedRevision=revision;
                RenderCapabilities(result,status,translated,unsupported);
            }
            catch(Exception ex){if(path==CurrentPath()&&revision==loadedRevision)Invalidate(ex.Message);}
            finally{loading=false;}
        }
        async Task Save()
        {
            if(loading){status.Text="Περίμενε να ολοκληρωθεί ο έλεγχος FET.";return;}
            var selected=(engine.SelectedItem as EntityChoice)?.Id??"ortools";
            if(selected=="fet")
            {
                if(!CheckCurrent())await Check();
                if(!CheckCurrent()){status.Text="Ο έλεγχος FET δεν αντιστοιχεί στην τρέχουσα διαδρομή ή αναθεώρηση σχολείου.";return;}
                if(!ScheduleData.B(lastCapabilities,"supported")){status.Text="Το FET δεν αποθηκεύτηκε: διόρθωσε πρώτα το εκτελέσιμο ή τα μη υποστηριζόμενα στοιχεία.";return;}
            }
            var current=school.DeepClone().AsObject();
            var rules=current["solver_rules"] as JsonObject??new JsonObject();
            rules["solver_engine"]=selected;
            rules["fet_executable"]=CurrentPath().Length==0?null:CurrentPath();
            current["solver_rules"]=rules;
            await services.Store.SaveAsync(current);
            school=await services.Store.LoadAsync();loadedRevision=ScheduleData.S(school,RevisionKey);
            if(selected=="fet"){checkedRevision=loadedRevision;checkedPath=CurrentPath();}
            status.Text=selected=="fet"?"Αποθηκεύτηκε FET ως μηχανή επίλυσης.":"Αποθηκεύτηκε OR-Tools ως μηχανή επίλυσης.";
            services.Refresh();
        }
        engine.SelectionChanged+=async(_,_)=>{if(suppressEvents)return;if((engine.SelectedItem as EntityChoice)?.Id=="fet")await Check();else status.Text="OR-Tools ενεργό. Οι FET δυνατότητες μένουν μόνο για έλεγχο/μετάβαση.";};
        executable.PropertyChanged+=(_,e)=>{if(e.Property==TextBox.TextProperty&&!suppressEvents)Invalidate("Η διαδρομή άλλαξε. Πάτησε Έλεγχος FET πριν αποθήκευση ως FET.");};
        async Task SafeLoad(){try{await Load();}catch(Exception ex){Invalidate(ex.Message);}}
        var panel=new StackPanel{Spacing=10,Children={
            Ui.Secondary("Σύνδεση εξωτερικού FET CLI για εβδομαδιαία επίλυση. Το FET αποθηκεύεται ως μηχανή μόνο όταν το εκτελέσιμο είναι έγκυρο και οι τρέχοντες κανόνες μεταφράζονται πιστά."),
            Row(Field("Μηχανή επίλυσης",engine),Field("Εκτελέσιμο FET",executable)),
            Row(Ui.Button("Εντοπισμός FET",Detect),Ui.Button("Επιλογή .exe…",Pick),Ui.Button("Έλεγχος FET",Check),Ui.Button("Αποθήκευση μηχανής",Save)),
            status,
            new Expander{Header="Μεταφράζονται στο FET",IsExpanded=false,Content=translated},
            new Expander{Header="Τεχνικές λεπτομέρειες συμβατότητας",IsExpanded=false,Content=unsupported}
        }};
        var card=Ui.Card("Μηχανή δημιουργίας προγράμματος",new StackPanel { Spacing=10, Children={
            Ui.Secondary("Το ενσωματωμένο OR-Tools υποστηρίζει τις ομάδες και τους κανόνες του σχολείου. Το FET είναι προαιρετική εναλλακτική· οι περιορισμοί συμβατότητάς του δεν σημαίνουν πρόβλημα στο OR-Tools."),
            new Expander { Header="Προχωρημένες ρυθμίσεις — εξωτερικό FET", IsExpanded=false, Content=panel } } });
        EventHandler refresh=async(_,_)=>await SafeLoad();
        services.RefreshRequested+=refresh;
        card.DetachedFromVisualTree+=(_,_)=>services.RefreshRequested-=refresh;
        _=SafeLoad();
        return card;
    }
    private static void RenderCapabilities(JsonObject result,TextBlock status,StackPanel translated,StackPanel unsupported)
    {
        translated.Children.Clear();unsupported.Children.Clear();
        var binary=result["binary"] as JsonObject;
        var available=ScheduleData.B(binary,"available");var supported=ScheduleData.B(result,"supported");
        var version=ScheduleData.S(binary,"version");var message=ScheduleData.S(binary,"message",ScheduleData.S(result,"message"));
        status.Text=supported?$"Το FET {version} είναι διαθέσιμο για τους τρέχοντες κανόνες.":available?"Οι τρέχοντες κανόνες ή μαθητικές ομάδες χρειάζονται το ενσωματωμένο OR-Tools. Διατηρήστε αυτή την επιλογή.":"Δεν έχει συνδεθεί έγκυρη εγκατάσταση FET για Windows. Το ενσωματωμένο OR-Tools λειτουργεί ανεξάρτητα.";
        foreach(var text in Strings(result["translated"]))translated.Children.Add(Ui.Secondary("✓ "+text));
        foreach(var text in Strings(result["unsupported"]))unsupported.Children.Add(Ui.Secondary("• "+text));
        if(translated.Children.Count==0)translated.Children.Add(Ui.Secondary("Δεν αναφέρθηκαν μεταφρασμένα στοιχεία."));
        if(unsupported.Children.Count==0)unsupported.Children.Add(Ui.Secondary("Δεν αναφέρθηκαν μη υποστηριζόμενα στοιχεία."));
    }
    private static IEnumerable<string> Strings(JsonNode? node)=>node is JsonArray array?array.Select(x=>x?.ToString()??"").Where(x=>x.Length>0):[];
    private static WrapPanel Row(params Control[] items)
    {
        var row=new WrapPanel{Orientation=Orientation.Horizontal};
        foreach(var item in items)
        {
            item.Margin=new Thickness(0,0,10,10);
            row.Children.Add(item);
        }
        return row;
    }
    private static StackPanel Field(string label,Control input)=>new(){Spacing=5,Margin=new Thickness(0,0,10,10),Children={new TextBlock{Text=label},input}};
}
