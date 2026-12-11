using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Services;
using static FormHarness;

Console.OutputEncoding=System.Text.Encoding.UTF8;
if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException("Run on Windows with the installed Windows Python runtime.");
if (args.Length!=1) throw new ArgumentException("Pass the installed SchoolScheduleAI runtime directory.");
var source = Path.GetFullPath(args[0]);
if(!File.Exists(Path.Combine(source,".python","python.exe"))) throw new ArgumentException("Missing installed Python runtime.");
var isolated = Path.Combine(Path.GetTempPath(),"SchoolScheduleAI-FormIntegration-"+Guid.NewGuid().ToString("N"));
Environment.SetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR",isolated);
Console.WriteLine("ISOLATED_DATA_ROOT="+isolated);
static void CopyTree(string from,string to)
{
    Directory.CreateDirectory(to);
    foreach(var file in Directory.EnumerateFiles(from)) File.Copy(file,Path.Combine(to,Path.GetFileName(file)));
    foreach(var child in Directory.EnumerateDirectories(from))
        if(Path.GetFileName(child)!="__pycache__" && (File.GetAttributes(child)&FileAttributes.ReparsePoint)==0) CopyTree(child,Path.Combine(to,Path.GetFileName(child)));
}
Directory.CreateDirectory(AppPaths.RuntimeRoot);
foreach(var name in new[]{"src","scripts",".python","agent_skills"})
    if(Directory.Exists(Path.Combine(source,name))) CopyTree(Path.Combine(source,name),Path.Combine(AppPaths.RuntimeRoot,name));
File.Copy(Path.Combine(AppContext.BaseDirectory,"fixture.json"),AppPaths.SchoolDataPath);
AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
using var h=new FormHarness();
var original=h.Read();
var form=h.Open("QA_UNKNOWN");
var initialIds=TeacherRows(original).Select(r=>Text(r,"id")).Order().ToArray();
var selected=Field<Dictionary<(string Day,int Period),CheckBox>>(form,"_slots").Where(p=>p.Value.IsChecked==true).Select(p=>p.Key).ToHashSet();
h.Check(selected.SetEquals(new[]{("Tuesday",4),("Thursday",1),("Thursday",2),("Friday",2)}),"Existing form loads exact screenshot week.");
var before=File.ReadAllBytes(AppPaths.SchoolDataPath);
try { Save(form); throw new Exception("Expected missing-campus validation."); }
catch(InvalidOperationException ex) { h.Check(ex.Message.Contains("συγκρότημα"),"Missing campus is readable Greek validation."); }
h.Check(before.SequenceEqual(File.ReadAllBytes(AppPaths.SchoolDataPath)),"Missing campus writes nothing.");
h.Check(!Field<bool>(form,"_saving"),"Validation failure releases save state.");
h.Check(((Control)Field<Window>(form,"_window").Content!).IsEnabled,"Validation failure leaves form enabled.");
var travelChoices=((IEnumerable<SchoolScheduleAI.ViewModels.Pages.EntityChoice>)Field<ComboBox>(form,"_travel").ItemsSource!).Select(c=>c.Id).ToArray();
h.Check(travelChoices.SequenceEqual(Enumerable.Range(1,8).Select(n=>n.ToString())),"Travel control offers exactly the integer periods 1 through 8.");

Field<TextBox>(form,"_schoolName").Text="Σχολείο ελέγχου Windows";
Select(form,"_campus","same");
Save(form);
var school=Text(TeacherRows(h.Read())[0],"school_id");
h.Check(school!="QA_UNKNOWN","Completing unknown school creates concrete school for selected teacher.");
h.Check(TeacherRows(h.Read()).Select(r=>Text(r,"id")).Order().SequenceEqual(initialIds),"Initial record identities survive metadata save.");
h.Invariants(original,school);
h.Projection(new(){["Monday"]=[7]});
Console.WriteLine("PASS same-campus save, unknown-school isolation, real JSON/SQLite persistence.");

Save(form); Save(form);
form=h.Open(school); Save(form);
h.Invariants(original,school);
h.Check(TeacherRows(h.Read()).Select(r=>Text(r,"id")).Order().SequenceEqual(initialIds),"Repeated saves and reopened form preserve all IDs.");
using(var reopened=new AppServices())
    h.Check(TeacherRows(Pump(reopened.Store.LoadAsync())).Length==4,"Fresh AppServices instance reloads exactly four teacher declarations.");
Console.WriteLine("PASS repeated save and reopened form without duplicates.");

Select(form,"_campus","other"); Select(form,"_travel","1");
Save(form); h.Invariants(original,school);
h.Projection(new(){["Monday"]=[7],["Tuesday"]=[3,5],["Thursday"]=[3],["Friday"]=[1,3]});
Select(form,"_travel","2"); Save(form); h.Invariants(original,school);
h.Projection(new(){["Monday"]=[7],["Tuesday"]=[2,3,5,6],["Thursday"]=[3,4],["Friday"]=[1,3,4]});
Select(form,"_campus","same"); Save(form); h.Invariants(original,school); h.Projection(new(){["Monday"]=[7]});
Console.WriteLine("PASS remote travel 1/2, timetable clipping, return to same campus, manual travel retained.");

Slot(form,"Thursday",1,false); Slot(form,"Thursday",3,true); Save(form); h.Invariants(original,school);
var afterEdit=TeacherRows(h.Read());
h.Check(!afterEdit.Any(r=>Text(r,"id")=="QA_E2"),"Removed Thursday 1 declaration removed.");
h.Check(new[]{"QA_E1","QA_E3","QA_E4"}.All(id=>afterEdit.Any(r=>Text(r,"id")==id)),"Unchanged declaration IDs retained after grid edit.");
h.Check(afterEdit.Where(r=>Text(r,"day")=="Thursday").SelectMany(r=>((JsonArray)r["periods"]!).Select(p=>p!.GetValue<int>())).Order().SequenceEqual(new[]{2,3}),"Grid edit stores Thursday 2/3 exactly.");
Console.WriteLine("PASS grid replacement removes old period without duplicate insertion.");

var concurrent=SaveTask(form);
h.Check(Field<bool>(form,"_saving"),"Save guard raised before asynchronous persistence.");
h.Check(!((Control)Field<Window>(form,"_window").Content!).IsEnabled,"All modal content is disabled during actual asynchronous persistence.");
Field<TextBox>(form,"_schoolName").Text="";
var ignored=SaveTask(form);
h.Check(ignored.IsCompletedSuccessfully,"Concurrent save returns before validating a changed draft.");
Pump(concurrent);
h.Check(!Field<bool>(form,"_saving"),"Save guard cleared after completion.");
h.Check(((Control)Field<Window>(form,"_window").Content!).IsEnabled,"All modal content is re-enabled after successful persistence and reload.");
h.Invariants(original,school);
Console.WriteLine("PASS simultaneous SaveCommitment guard.");

var conflict=h.Open(); Field<TextBox>(conflict,"_schoolName").Text="Σχολείο σύγκρουσης"; Select(conflict,"_campus","same"); Slot(conflict,"Tuesday",4,true);
before=File.ReadAllBytes(AppPaths.SchoolDataPath);
var schoolsBefore=Rows(h.Read(),"external_schools").Length;
try { Save(conflict); throw new Exception("Expected real overlap failure."); }
catch(InvalidOperationException ex)
{
    h.Check(ex.Message.Contains("Τρίτη") && ex.Message.Contains("4η") && ex.Message.Contains("Έλεγχος Windows"),"Conflict contains teacher and localized day/period.");
    h.Check(!ex.Message.Contains("QA_T1") && !ex.Message.Contains("\"status\""),"Conflict is human-readable, no raw teacher ID/JSON.");
    Console.WriteLine("EXPECTED_CONFLICT="+ex.Message.Replace('\n',' '));
}
h.Check(before.SequenceEqual(File.ReadAllBytes(AppPaths.SchoolDataPath)),"Rejected overlap leaves JSON byte-identical.");
h.Check(Rows(h.Read(),"external_schools").Length==schoolsBefore,"Rejected overlap creates no orphan school.");
h.Check(Field<TextBox>(conflict,"_schoolName").Text=="Σχολείο σύγκρουσης" && Field<Dictionary<(string Day,int Period),CheckBox>>(conflict,"_slots")[("Tuesday",4)].IsChecked==true,"Rejected save retains form draft.");
h.Check(!Field<bool>(conflict,"_saving"),"Failed engine save releases save state.");
h.Check(((Control)Field<Window>(conflict,"_window").Content!).IsEnabled,"All modal content is re-enabled after rejected persistence."); h.DatabaseMatches();
Console.WriteLine("PASS actual engine conflict is atomic and draft remains editable.");

var all=h.Open(); Field<TextBox>(all,"_schoolName").Text="Ολοήμερο σχολείο ελέγχου"; Select(all,"_campus","other"); Select(all,"_travel","2");
Select(all,"_duration","all"); Field<CheckBox>(all,"_known").IsChecked=false; Day(all,"Wednesday",true);
Save(all);
var fullDay=TeacherRows(h.Read()).Single(r=>Text(r,"day")=="Wednesday"); var fullId=Text(fullDay,"id"); var fullSchool=Text(fullDay,"school_id");
h.Check(fullDay["all_day"]!.GetValue<bool>() && !fullDay["teaching_hours_known"]!.GetValue<bool>() && ((JsonArray)fullDay["periods"]!).Count==0,"All-day unknown does not invent teaching periods.");
Save(all); all=h.Open(fullSchool); Save(all);
h.Check(TeacherRows(h.Read()).Count(r=>Text(r,"day")=="Wednesday")==1 && TeacherRows(h.Read()).Single(r=>Text(r,"id")==fullId) is not null,"All-day repeat and reopen retains one record/ID.");
var overview=h.Overview(); var dayRows=(JsonArray)overview["overview"]!["teachers"]![0]!["days"]!;
var wednesday=dayRows.OfType<JsonObject>().Single(r=>Text(r,"day")=="Wednesday");
h.Check(((JsonArray)wednesday["blocked_periods"]!).Select(p=>p!.GetValue<int>()).SequenceEqual(Enumerable.Range(1,7)),"Unknown full day reserves all seven periods.");
h.Check(((JsonArray)wednesday["external_periods"]!).Count==0 && ((JsonArray)wednesday["reserved_travel_periods"]!).Count==0 && !wednesday["load_complete"]!.GetValue<bool>(),"Unknown full day reports incomplete load and no fabricated teaching/travel.");
h.Invariants(original,null,5);
Console.WriteLine("PASS all-day unknown hours persisted and reopened without duplicates.");

Invoke(all,"EditEntry",fullDay);
Field<CheckBox>(all,"_known").IsChecked=true; Slot(all,"Wednesday",3,true);
Save(all); Save(all);
var knownDay=TeacherRows(h.Read()).Single(r=>Text(r,"id")==fullId);
h.Check(knownDay["all_day"]!.GetValue<bool>() && knownDay["teaching_hours_known"]!.GetValue<bool>() && ((JsonArray)knownDay["periods"]!).Single()!.GetValue<int>()==3,"Editing unknown full day to known teaching keeps original record ID and exact period.");
h.Projection(new(){["Monday"]=[7]}); h.Invariants(original,null,5);
Console.WriteLine("PASS editing existing full day to known teaching without duplication.");

var stale=h.Open(school); var winner=h.Open(school);
Field<TextBox>(winner,"_schoolName").Text="Ενημερωμένο σχολείο ελέγχου"; Save(winner);
before=File.ReadAllBytes(AppPaths.SchoolDataPath);
Field<TextBox>(stale,"_schoolName").Text="Παλιό αντίγραφο φόρμας";
try { Save(stale); throw new Exception("Expected stale-form rejection."); }
catch(InvalidOperationException ex)
{
    h.Check(ex.Message.Contains("άλλαξαν") || ex.Message.Contains("άλλαξε") || ex.Message.Contains("ενημερώ"),"Stale form explains changed saved data.");
}
h.Check(before.SequenceEqual(File.ReadAllBytes(AppPaths.SchoolDataPath)),"Stale form cannot overwrite newer school metadata.");
h.Check(Field<TextBox>(stale,"_schoolName").Text=="Παλιό αντίγραφο φόρμας","Stale failure retains editable draft.");
h.Invariants(original,null,5);
Console.WriteLine("PASS stale form rejected atomically after another form saves.");
Console.WriteLine($"PASS: {h.Checks} actual Windows form-to-engine integration assertions.");
Console.WriteLine("LIMITATION: Headless actual form handlers; this does not assert live Windows pointer, screen layout, or native modal interaction.");
