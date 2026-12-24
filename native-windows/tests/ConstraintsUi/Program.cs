using System.Reflection;
using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.LogicalTree;
using Avalonia.Interactivity;
using SchoolScheduleAI.Views.Controls;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Pages;

AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
var checks = 0;
void Check(bool value, string message) { if (!value) throw new Exception(message); checks++; }
if (args.Contains("--gel-runtime"))
{
    GelRuntimeChecks.Run(Check);
    Console.WriteLine($"PASS: {checks} GEL headless UI and Python runtime integration checks.");
    return;
}
if (args.Contains("--gel"))
{
    GelChecks.Run(Check);
    Console.WriteLine($"PASS: {checks} GEL school type, curriculum, profile, groups and assignment checks.");
    return;
}
if (args.Contains("--fet"))
{
    FetWorkflowChecks.Run(Check);
    Console.WriteLine($"PASS: {checks} FET preview, import, comparison and acceptance checks.");
    return;
}
if (args.Contains("--emergency-solver"))
{
    EmergencySolverChecks.Run(Check);
    Console.WriteLine($"PASS: {checks} emergency solver, duty and mixed section checks.");
    return;
}
if (args.Contains("--display-names"))
{
    DisplayNameChecks.Run(Check);
    Console.WriteLine($"PASS: {checks} names-only UI and identity checks.");
    return;
}
if (args.Contains("--lesson-sequence"))
{
    LessonSequenceChecks.Run(Check);
    Console.WriteLine($"PASS: {checks} ordered lesson sequence UI checks.");
    return;
}
if (args.Contains("--daily-hours"))
{
    TeacherDailyHoursChecks.Run(Check);
    Console.WriteLine($"PASS: {checks} teacher daily-hours UI checks.");
    return;
}
TeacherDailyHoursChecks.Run(Check);
LessonSequenceChecks.Run(Check);
GelChecks.Run(Check);
EmergencySolverChecks.Run(Check);
// Never attach the page: no runtime, file IO, services or save handlers are invoked.
var page = new DataCollectionPage(null!, "Περιορισμοί", "constraints", "", []);
var school = JsonNode.Parse("""
{"schedule_frame":{"days":["Monday","Tuesday","Wednesday","Thursday","Friday"],"periods_per_day":7},"teachers":[{"id":"T1","name":"Εκπαιδευτικός"}],"subjects":[{"id":"S1","name":"Μάθημα"}],"sections":[{"id":"C1","name":"Τμήμα"}],"rooms":[{"id":"R1","name":"Αίθουσα"}],"teaching_requirements":[{"id":"A1","teacher_id":"T1","subject_id":"S1","section_id":"C1","hours_per_week":2}]}
""")!.AsObject();
var flags = BindingFlags.NonPublic | BindingFlags.Instance;
typeof(DataCollectionPage).GetField("_school", flags)!.SetValue(page, school);
var catalog = typeof(DataCollectionPage).Assembly.GetType("SchoolScheduleAI.Views.Pages.ConstraintEntryCatalog")!;
var entries = (Array)catalog.GetField("Entries", BindingFlags.NonPublic | BindingFlags.Static)!.GetValue(null)!;
Check(entries.Length == 32, "All 32 supported scope/type pairs must be discoverable.");
var method = typeof(DataCollectionPage).GetMethod("BuildConstraintForm", flags)!;
foreach (var entry in entries)
{
    var form = (Control)method.Invoke(page, [entry, null, null])!;
    var controls = form.GetLogicalDescendants().OfType<Control>().ToList();
    Check(controls.OfType<Button>().Any(b => b.Content?.ToString() == "Αποθήκευση περιορισμού"), "Every rule must have same-surface Save.");
    Check(!((Func<bool>)typeof(DataCollectionPage).GetField("_recordDraftDirty", flags)!.GetValue(page)!)(), "New form starts clean.");
    Check(controls.OfType<NumericUpDown>().Any(n => n.Minimum == 1 && n.Maximum == 100 && n.Value == 10), "Exact priority weight must remain editable.");
    var active = controls.OfType<CheckBox>().FirstOrDefault();
    if (active is not null) { active.IsChecked = active.IsChecked != true; Check(((Func<bool>)typeof(DataCollectionPage).GetField("_recordDraftDirty", flags)!.GetValue(page)!)(), "Changing a choice must mark draft dirty."); }
}
JsonObject ReadDraft() => ((Func<JsonObject>)typeof(DataCollectionPage).GetField("_constraintDraftRead", flags)!.GetValue(page)!)();
object FindEntry(string scope, string type) => entries.Cast<object>().First(e => e.GetType().GetProperty("Scope")!.GetValue(e)?.ToString() == scope && e.GetType().GetProperty("Type")!.GetValue(e)?.ToString() == type);
foreach (var entry in entries)
{
    var entryType = entry!.GetType();
    var scope = entryType.GetProperty("Scope")!.GetValue(entry)!.ToString()!;
    var type = entryType.GetProperty("Type")!.GetValue(entry)!.ToString()!;
    var source = new JsonObject { ["id"] = "PRESERVE", ["scope"] = scope, ["constraint_type"] = type, ["weight"] = 73, ["is_hard"] = false, ["is_enabled"] = false };
    foreach (var field in (string[])entryType.GetProperty("Fields")!.GetValue(entry)!)
        source[field] = field switch {
            "teacher_id" => JsonValue.Create("T1"), "subject_id" => JsonValue.Create("S1"), "section_id" => JsonValue.Create("C1"), "room_id" => JsonValue.Create("R1"),
            "teacher_ids" => new JsonArray("T1"), "subject_ids" => new JsonArray("S1"), "section_ids" => new JsonArray("C1"), "sequence_requirement_ids" => new JsonArray("A1", "A1"),
            "day" => JsonValue.Create("Friday"), "periods" => new JsonArray(2, 7), "use_school_leadership" => JsonValue.Create(false),
            "anchor_requirement_id" => JsonValue.Create("A1"), "adjacency_links" => new JsonArray(new JsonObject { ["requirement_id"] = "A1", ["order"] = "before" }),
            "time_slots" => new JsonArray(new JsonObject { ["day"] = "Friday", ["period"] = 7 }), _ => JsonValue.Create(3) };
    var before = source.ToJsonString();
    method.Invoke(page, [entry, source, null]);
    Check(JsonNode.DeepEquals(source, ReadDraft()), $"Existing {scope}/{type} must roundtrip every parameter without changes.");
    Check(source.ToJsonString() == before, "Opening an editor must not mutate original data.");
}
method.Invoke(page, [FindEntry("teacher", "teacher_max_period"), null, null]);
Check(!ReadDraft().ContainsKey("min_days"), "Early departure defaults to every working day, not one day.");
method.Invoke(page, [FindEntry("teacher", "teacher_day_off"), null, null]);
Check(!ReadDraft().ContainsKey("day"), "A free day may be chosen by the solver.");
var outside = new JsonObject { ["id"] = "OUT", ["scope"] = "teacher", ["constraint_type"] = "teacher_max_period", ["teacher_id"] = "T1", ["max_period"] = 10, ["weight"] = 88, ["is_hard"] = true, ["is_enabled"] = true };
method.Invoke(page, [FindEntry("teacher", "teacher_max_period"), outside, null]);
Check(JsonNode.DeepEquals(outside, ReadDraft()), "An existing numeric limit outside the current reduced timetable must not be clamped silently.");
var region = new JsonObject { ["id"] = "REGION", ["scope"] = "global", ["constraint_type"] = "teacher_time_region_days", ["teacher_ids"] = new JsonArray("T1"), ["time_slots"] = new JsonArray(new JsonObject { ["day"] = "Friday", ["period"] = 10 }), ["max_days"] = 2, ["weight"] = 12, ["is_hard"] = true, ["is_enabled"] = true };
method.Invoke(page, [FindEntry("global", "teacher_time_region_days"), region, null]);
Check(JsonNode.DeepEquals(region, ReadDraft()), "A stored time-region hour outside current timetable must remain editable and preserved.");
var legacy = new JsonObject { ["id"] = "OLD", ["scope"] = "teacher", ["constraint_type"] = "teacher_no_gaps", ["teacher_id"] = "T1" };
method.Invoke(page, [FindEntry("teacher", "teacher_no_gaps"), legacy, null]);
Check(ReadDraft()["is_hard"]!.GetValue<bool>() && ReadDraft()["is_enabled"]!.GetValue<bool>() && ReadDraft()["weight"]!.GetValue<int>() == 10, "Omitted legacy flags must keep backend defaults: mandatory, enabled, weight 10.");
method.Invoke(page, [FindEntry("teacher", "teacher_max_gaps"), null, "T1"]);
Check(ReadDraft()["teacher_id"]?.ToString() == "T1", "Gap shortcut must preselect the chosen teacher.");
Check(!((Func<bool>)typeof(DataCollectionPage).GetField("_recordDraftDirty", flags)!.GetValue(page)!)(), "Preselected gap shortcut starts clean.");
var validation = typeof(DataCollectionPage).Assembly.GetType("SchoolScheduleAI.Views.Pages.ConstraintEntryValidation")!.GetMethod("Validate", BindingFlags.NonPublic | BindingFlags.Static)!;
bool Rejected(JsonObject rule)
{
    try { validation.Invoke(null, [school, rule]); return false; }
    catch (TargetInvocationException ex) when (ex.InnerException is InvalidOperationException) { return true; }
}
var adjacency = new JsonObject { ["constraint_type"] = "lesson_adjacency", ["anchor_requirement_id"] = "A1", ["is_hard"] = true, ["adjacency_links"] = new JsonArray() };
Check(Rejected(adjacency), "Adjacency must have at least one link before save.");
adjacency["adjacency_links"] = new JsonArray(new JsonObject { ["requirement_id"] = "A1", ["order"] = "either" });
Check(Rejected(adjacency), "Adjacency cannot link the anchor to itself.");
adjacency["adjacency_links"] = new JsonArray(new JsonObject { ["requirement_id"] = "MISSING", ["order"] = "either" });
Check(Rejected(adjacency), "Adjacency must reject deleted/missing assignments.");
((JsonArray)school["teaching_requirements"]!).Add(new JsonObject { ["id"] = "A2", ["teacher_id"] = "T1", ["subject_id"] = "S1", ["section_id"] = "C1", ["hours_per_week"] = 2 });
adjacency["adjacency_links"] = new JsonArray(Enumerable.Range(0, 3).Select(_ => (JsonNode)new JsonObject { ["requirement_id"] = "A2", ["order"] = "either" }).ToArray());
Check(Rejected(adjacency), "Hard adjacency cannot demand more distinct anchor appearances than weekly hours.");
adjacency["is_hard"] = false;
Check(!Rejected(adjacency), "Soft adjacency may request more matches and report the unmet preference.");
var staff = new JsonObject { ["constraint_type"] = "staff_no_overlap", ["use_school_leadership"] = false, ["teacher_ids"] = new JsonArray("T1", "T1") };
Check(Rejected(staff), "Staff pair must be distinct.");
staff["teacher_ids"] = new JsonArray("T1", "MISSING");
Check(Rejected(staff), "Staff pair must reference actual teachers.");
staff["use_school_leadership"] = true;
Check(Rejected(staff), "Missing leadership roles must be explained before save.");
((JsonArray)school["teachers"]!).Add(new JsonObject { ["id"] = "T2", ["name"] = "Δεύτερος" });
school["director_teacher_id"] = "T1"; school["deputy_teacher_id"] = "T2";
Check(!Rejected(staff), "A valid leadership pair is accepted.");
foreach (var kind in new[] { "teacher_avoid_first_period", "avoid_first_period", "avoid_last_period" })
{
    var oldDay = new JsonObject { ["id"] = "LEGACYDAY", ["scope"] = "teacher", ["constraint_type"] = kind, ["teacher_id"] = "T1", ["day"] = "Friday", ["weight"] = 10, ["is_hard"] = true, ["is_enabled"] = true };
    var form = (Control)method.Invoke(page, [FindEntry("teacher", kind), oldDay, null])!;
    Check(JsonNode.DeepEquals(oldDay, ReadDraft()), "Legacy ignored day must be preserved in stored data.");
    Check(!form.GetLogicalDescendants().OfType<ComboBox>().Any(c => c.Items.OfType<EntityChoice>().Any(x => x.Id == "Friday")), "All-week first/last avoidance must not offer a false day selector.");
    Check(form.GetLogicalDescendants().OfType<TextBlock>().Any(t => t.Text?.Contains("όλη την εβδομάδα") == true), "All-week semantics must be disclosed visibly.");
}
var linksEditor = new AdjacencyLinksEditor(school);
var notifications = 0; linksEditor.ValueChanged += (_, _) => notifications++;
linksEditor.Children.OfType<Button>().Single().RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
Check(notifications == 1, "Adding a dynamic adjacency row notifies live preview.");
var dynamicChoice = linksEditor.GetLogicalDescendants().OfType<ComboBox>().First();
dynamicChoice.SelectedItem = dynamicChoice.Items.OfType<EntityChoice>().First(c => c.Id == "A2");
Check(notifications == 2, "Changing a newly added adjacency selector notifies live preview.");
linksEditor.GetLogicalDescendants().OfType<Button>().First(b => b.Content?.ToString() == "Αφαίρεση αυτού του ζεύγους").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
Check(notifications == 3, "Removing an adjacency row notifies live preview.");
// Pure dialog draft construction: no services, storage, or commands run.
var external = new ExternalSchoolDialog(null!, school, "T1");
T Field<T>(string name) => (T)typeof(ExternalSchoolDialog).GetField(name, flags)!.GetValue(external)!;
void Invoke(string name, params object[] args) => typeof(ExternalSchoolDialog).GetMethod(name, flags)!.Invoke(external, args);
JsonObject Plan() => (JsonObject)typeof(ExternalSchoolDialog).GetMethod("BuildPlan", flags)!.Invoke(external, null)!;
Invoke("ResetEntry");
Check(!(bool)typeof(ExternalSchoolDialog).GetMethod("IsDirty", flags)!.Invoke(external, null)!, "External form starts clean.");
Field<TextBox>("_schoolName").Text = "Δεύτερο σχολείο";
var slots = Field<Dictionary<(string Day, int Period), CheckBox>>("_slots");
slots[("Monday", 2)].IsChecked = true; slots[("Wednesday", 4)].IsChecked = true;
var rejectedUnknownCampus = false;
try { Plan(); } catch (TargetInvocationException error) when (error.InnerException is InvalidOperationException) { rejectedUnknownCampus = true; }
Check(rejectedUnknownCampus, "New school requires explicit campus selection before save.");
Field<ComboBox>("_campus").SelectedIndex = 1;
var plan = Plan();
Check(plan["commitments"]!.AsArray().Count == 2, "Multiple days produce a single atomic plan.");
Check(plan["school"]!["co_located"]!.GetValue<bool>() && plan["school"]!["travel_periods"]!.GetValue<int>() == 0, "Same campus has no automatic travel.");
Check((bool)typeof(ExternalSchoolDialog).GetMethod("IsDirty", flags)!.Invoke(external, null)!, "School/grid changes mark external draft dirty.");
Field<ComboBox>("_campus").SelectedIndex = 2; Field<ComboBox>("_travel").SelectedIndex = 1;
Check(Plan()["school"]!["travel_periods"]!.GetValue<int>() == 2, "Different site preserves chosen travel periods.");
Field<ComboBox>("_duration").SelectedIndex = 1; Field<CheckBox>("_known").IsChecked = false;
Check(Plan()["commitments"]!.AsArray().All(c => c!["periods"]!.AsArray().Count == 0 && c["all_day"]!.GetValue<bool>()), "Unknown full-day teaching adds no fictitious hours.");
var originalExternal = JsonNode.Parse("""{"id":"EXT1","teacher_id":"T1","school_id":"SCH1","day":"Monday","periods":[2],"all_day":true,"teaching_hours_known":true,"excluded_periods":[7],"source":"import","note":"keep"}""")!.AsObject();
school["external_schools"] = JsonNode.Parse("""[{"id":"SCH1","name":"Σχολείο","co_located":false,"travel_periods":1,"extra":"keep"}]""");
Invoke("EditEntry", originalExternal);
var editedPlan = Plan();
Check(editedPlan["commitments"]![0]!["note"]!.ToString() == "keep" && editedPlan["commitments"]![0]!["source"]!.ToString() == "import", "Editing preserves source metadata.");
Check(editedPlan["commitments"]![0]!["excluded_periods"]![0]!.GetValue<int>() == 7, "Editing preserves full-day exclusions.");
Check(editedPlan["school"]!["extra"]!.ToString() == "keep", "Existing school metadata survives inline editing.");
slots[("Tuesday", 3)].IsChecked = true;
Check(Plan()["commitments"]!.AsArray().Count == 1 && Plan()["commitments"]![0]!["day"]!.ToString() == "Tuesday", "Moving an existing record changes one day rather than duplicating it.");
school["external_schools"]![0]!["details_known"] = false;
Invoke("EditEntry", originalExternal);
Check(Field<ComboBox>("_campus").SelectedIndex == 0, "Imported unknown campus stays unselected even with legacy location values.");
rejectedUnknownCampus = false;
try { Plan(); } catch (TargetInvocationException error) when (error.InnerException is InvalidOperationException) { rejectedUnknownCampus = true; }
Check(rejectedUnknownCampus, "Unknown school cannot be silently converted into confirmed co-location.");
Invoke("ResetEntry"); Field<TextBox>("_schoolName").Text = "Σχολείο για εισαγωγή"; Field<ComboBox>("_campus").SelectedIndex = 1;
var standaloneSchool = (JsonObject)typeof(ExternalSchoolDialog).GetMethod("BuildSchool", flags)!.Invoke(external, null)!;
Check(standaloneSchool["name"]!.ToString() == "Σχολείο για εισαγωγή" && standaloneSchool["details_known"]!.GetValue<bool>(), "School-only import setup requires no fake teaching day or hour.");
slots[("Monday", 2)].IsChecked = true;
Field<ComboBox>("_campus").SelectedIndex = 2; Field<ComboBox>("_travel").SelectedIndex = 0;
Check(Field<TextBlock>("_planPreview").Text!.Contains("διδασκαλία 2η. Μετακίνηση: 1η, 3η"), "Live preview separates lesson and bounded before/after travel periods.");
Field<ComboBox>("_travel").SelectedIndex = 1;
Check(Field<TextBlock>("_planPreview").Text!.Contains("Μετακίνηση: 1η, 3η, 4η"), "Changing travel duration immediately recomputes preview and clamps frame.");
slots[("Monday", 3)].IsChecked = true;
Check(!Field<TextBlock>("_planPreview").Text!.Contains("Μετακίνηση: 1η, 3η"), "Teaching cells are excluded from automatic travel preview.");
Field<ComboBox>("_campus").SelectedIndex = 1;
Check(Field<TextBlock>("_planPreview").Text!.Contains("Ίδιο συγκρότημα: χωρίς αυτόματη μετακίνηση"), "Campus change immediately removes auto travel preview.");
Field<ComboBox>("_duration").SelectedIndex = 1; Field<CheckBox>("_known").IsChecked = false;
Check(Field<TextBlock>("_planPreview").Text!.Contains("άγνωστες ώρες διδασκαλίας") && !Field<TextBlock>("_planPreview").Text!.Contains("Μετακίνηση: 1η"), "Unknown full-day preview never invents lessons or travel.");
Invoke("EditEntry", originalExternal);
Check(Field<TextBlock>("_planPreview").Text!.Contains("Εξαιρούνται από τη δέσμευση ημέρας: 7η"), "Preview discloses retained full-day exclusions after opening saved entry.");
var excludedTravelEntry = originalExternal.DeepClone().AsObject();
excludedTravelEntry["periods"] = new JsonArray(3); excludedTravelEntry["excluded_periods"] = new JsonArray(2);
Invoke("EditEntry", excludedTravelEntry); Field<ComboBox>("_campus").SelectedIndex = 2; Field<ComboBox>("_travel").SelectedIndex = 0;
Check(Field<TextBlock>("_planPreview").Text!.Contains("Μετακίνηση: 2η."), "Known full-day teaching reblocks excluded neighboring period for travel.");
Check(Field<TextBlock>("_planPreview").Text!.Contains("εξαιρούμενες ώρες 2η δεσμεύονται ξανά"), "Preview explicitly warns that excluded period is protected again by travel.");
Field<CheckBox>("_known").IsChecked = false;
Check(!Field<TextBlock>("_planPreview").Text!.Contains("Μετακίνηση: 2η.") && Field<TextBlock>("_planPreview").Text!.Contains("Μετακίνηση: καμία επιπλέον ώρα"), "Unknown full-day teaching does not infer travel into exclusions.");
var projectionSchool = school.DeepClone().AsObject();
projectionSchool["external_schools"]![0]!["co_located"] = false; projectionSchool["external_schools"]![0]!["travel_periods"] = 1;
projectionSchool["external_teaching"] = new JsonArray(excludedTravelEntry.DeepClone());
var projectedSlots = ExternalSchoolDisplay.Slots(projectionSchool, "T1");
Check(projectedSlots["Monday:2"].Kind == "travel" && projectedSlots["Monday:3"].Kind == "external", "Saved full-day grid and card project reblocked excluded travel consistently with preview.");
projectionSchool["external_teaching"]![0]!["teaching_hours_known"] = false;
Check(!ExternalSchoolDisplay.Slots(projectionSchool, "T1").ContainsKey("Monday:2"), "Saved unknown teaching does not invent travel in a full-day exception.");
// Imported split declarations must open as an update, never a duplicate insertion.
school["external_schools"] = JsonNode.Parse("""[{"id":"SCH1","name":"Άλλο σχολείο","details_known":false,"co_located":false,"travel_periods":0}]""");
school["external_teaching"] = JsonNode.Parse("""
[{"id":"E1","teacher_id":"T1","school_id":"SCH1","day":"Tuesday","periods":[4],"all_day":false,"teaching_hours_known":true,"excluded_periods":[],"source":"import"},
 {"id":"E2","teacher_id":"T1","school_id":"SCH1","day":"Thursday","periods":[1],"all_day":false,"teaching_hours_known":true,"excluded_periods":[]},
 {"id":"E3","teacher_id":"T1","school_id":"SCH1","day":"Thursday","periods":[2],"all_day":false,"teaching_hours_known":true,"excluded_periods":[]},
 {"id":"E4","teacher_id":"T1","school_id":"SCH1","day":"Friday","periods":[2],"all_day":false,"teaching_hours_known":true,"excluded_periods":[]}]
""");
var originalGroup = school["external_teaching"]!.DeepClone();
Invoke("LoadSchoolWeek", "SCH1");
Check(slots[("Tuesday", 4)].IsChecked == true && slots[("Thursday", 1)].IsChecked == true && slots[("Thursday", 2)].IsChecked == true && slots[("Friday", 2)].IsChecked == true, "School selection automatically loads all four screenshot hours.");
Check(!(bool)typeof(ExternalSchoolDialog).GetMethod("IsDirty", flags)!.Invoke(external, null)!, "Loading existing school week does not falsely mark draft changed.");
Check(Field<TextBlock>("_groupNotice").Text!.Contains("χωρίς να τις προσθέτει δεύτερη φορά"), "Existing scope is visibly described as an update.");
Field<TextBox>("_schoolName").Text = "7ο Γυμνάσιο Παραδείγματος"; Field<ComboBox>("_campus").SelectedIndex = 1;
var weekPlan = Plan();
Check(JsonNode.DeepEquals(weekPlan["commitments"], originalGroup), "School details-only update of ordinary hours preserves all record IDs and import metadata.");
Check(JsonNode.DeepEquals(weekPlan["original_commitments"], originalGroup), "Atomic update includes unchanged full scope snapshot.");
Check(weekPlan["original_school"]!["details_known"]!.GetValue<bool>() == false, "Original school metadata is captured before editing for stale-write detection.");
slots[("Thursday", 1)].IsChecked = false; slots[("Thursday", 3)].IsChecked = true;
var changedWeek = Plan()["commitments"]!.AsArray();
Check(!changedWeek.Any(c => c!["id"]!.ToString() == "E2") && changedWeek.Any(c => c!["id"]!.ToString() == "E3"), "Weekly changes remove deselected record while retaining untouched record identity.");
Check(changedWeek.Single(c => c!["id"]!.ToString() == "E1")!["source"]!.ToString() == "import", "Weekly edits preserve imported metadata on retained rows.");
Check(JsonNode.DeepEquals(school["external_teaching"], originalGroup), "Draft operations never mutate source school data.");
Invoke("LoadSchoolWeek", "new");
Check(Field<string?>("_editingId") is null && Field<JsonArray?>("_originalCommitments") is null && !slots.Values.Any(c => c.IsChecked == true), "Switching to a new school clears old record IDs, snapshot and periods.");
school["external_teaching"] = new JsonArray(originalExternal.DeepClone());
Invoke("LoadSchoolWeek", "SCH1"); Field<ComboBox>("_campus").SelectedIndex = 1;
Check(!Field<StackPanel>("_periodEditor").IsVisible && Field<Button>("_savePlan").Content!.ToString() == "Αποθήκευση στοιχείων σχολείου", "Complex saved declarations offer school-details editing without flattening the day grid.");
Check(JsonNode.DeepEquals(Plan()["commitments"]![0], originalExternal), "Complex full-day/excluded/source data survives school-details update exactly.");
var addToComplex = Field<StackPanel>("_groupRows").Children.OfType<Button>().Single();
addToComplex.RaiseEvent(new RoutedEventArgs(Button.ClickEvent)); slots[("Wednesday", 3)].IsChecked = true;
var appendedComplex = Plan()["commitments"]!.AsArray();
Check(appendedComplex.Count == 2 && JsonNode.DeepEquals(appendedComplex[0], originalExternal), "Explicit addition retains complete complex row while appending only selected new hours.");
school["external_teaching"] = JsonNode.Parse("""[{"id":"M1","teacher_id":"T1","school_id":"SCH1","day":"Monday","periods":[2,3],"all_day":false,"teaching_hours_known":true,"excluded_periods":[]}]""");
Invoke("LoadSchoolWeek", "SCH1"); Field<ComboBox>("_campus").SelectedIndex = 2; slots[("Monday", 3)].IsChecked = false;
Check(Field<TextBlock>("_planPreview").Text!.Contains("Μετακίνηση: 1η, 3η"), "Replacing a weekly group excludes removed old hours from travel occupancy preview.");
var partialExcluded = JsonNode.Parse("""{"id":"PART","teacher_id":"T1","school_id":"SCH1","day":"Monday","periods":[1,2],"all_day":false,"teaching_hours_known":true,"excluded_periods":[2]}""")!.AsObject();
school["external_teaching"] = new JsonArray(partialExcluded.DeepClone());
Invoke("EditEntry", partialExcluded); Field<ComboBox>("_campus").SelectedIndex = 1;
Check(Plan()["commitments"]![0]!["excluded_periods"]!.AsArray().Single()!.GetValue<int>() == 2, "Individual partial-day editing preserves existing exclusions instead of activating excluded teaching.");
Check(Field<TextBlock>("_planPreview").Text!.Contains("διδασκαλία 1η.") && Field<TextBlock>("_planPreview").Text!.Contains("Εξαιρούνται από τη διδασκαλία: 2η"), "Partial-day preview honors and explains the retained exclusion.");
Field<ComboBox>("_campus").SelectedIndex = 2; Field<ComboBox>("_travel").SelectedIndex = 0;
Check(Field<TextBlock>("_planPreview").Text!.Contains("Μετακίνηση: 2η") && Field<TextBlock>("_planPreview").Text!.Contains("εξαιρούμενες ώρες 2η δεσμεύονται ξανά"), "Partial-day travel can protect an excluded cell without treating it as teaching.");
var travelChoices = Field<ComboBox>("_travel");
Check(((IEnumerable<EntityChoice>)travelChoices.ItemsSource!).Select(choice => choice.Id).SequenceEqual(Enumerable.Range(1, 8).Select(value => value.ToString())), "Travel offers only whole teaching periods, with no editable fractional value.");
for (var periods = 1; periods <= 8; periods++)
{
    travelChoices.SelectedIndex = periods - 1;
    Check(Plan()["school"]!["travel_periods"]!.GetValue<int>() == periods, "Every travel choice saves exactly the displayed integer instead of truncating user input.");
}
var busyMethod = typeof(ExternalSchoolDialog).GetMethod("WithBusyForm", flags)!;
Task Busy(Func<Task> action) => (Task)busyMethod.Invoke(external, [action])!;
var formContent = (Control)Field<Window>("_window").Content!;
var release = new TaskCompletionSource();
var pendingSave = Busy(() => release.Task);
Check(Field<bool>("_saving") && !formContent.IsEnabled, "An in-flight save freezes the entire form and activates the close guard.");
var concurrentRan = false;
Busy(() => { concurrentRan = true; return Task.CompletedTask; }).GetAwaiter().GetResult();
Check(!concurrentRan && !formContent.IsEnabled, "A second mutation cannot run or re-enable controls while the first save is pending.");
release.SetResult(); Avalonia.Threading.Dispatcher.UIThread.RunJobs();
pendingSave.GetAwaiter().GetResult();
Check(!Field<bool>("_saving") && formContent.IsEnabled, "Successful save restores form interaction and close behavior.");
var failedSave = Busy(() => Task.FromException(new InvalidOperationException("Rejected test save")));
try { failedSave.GetAwaiter().GetResult(); throw new Exception("Expected rejected save."); }
catch (InvalidOperationException error) when (error.Message == "Rejected test save") { }
Check(!Field<bool>("_saving") && formContent.IsEnabled, "Rejected saves restore the form and propagate the error without trapping the user.");
formContent.IsEnabled = false;
Busy(() => Task.CompletedTask).GetAwaiter().GetResult();
Check(!formContent.IsEnabled, "Busy scope preserves prior disabled state instead of enabling a disabled form.");
formContent.IsEnabled = true;
var manualTravel = new TeacherTravelDialog(null!, school, "T1");
T ManualField<T>(string name) => (T)typeof(TeacherTravelDialog).GetField(name, flags)!.GetValue(manualTravel)!;
Task ManualBusy(Func<Task> action) => (Task)typeof(TeacherTravelDialog).GetMethod("WithBusyForm", flags)!.Invoke(manualTravel, [action])!;
var manualContent = (Control)ManualField<Window>("_window").Content!;
var invalidManualSave = (Task)typeof(TeacherTravelDialog).GetMethod("Save", flags)!.Invoke(manualTravel, null)!;
try { invalidManualSave.GetAwaiter().GetResult(); throw new Exception("Expected empty travel rejection."); }
catch (InvalidOperationException error) when (error.Message.Contains("Επίλεξε τουλάχιστον μία ώρα")) { }
Check(!ManualField<bool>("_saving") && manualContent.IsEnabled, "Manual travel validation rejects empty hours before freezing or calling services.");
foreach (var operation in new[] { "save", "delete" })
{
    var manualRelease = new TaskCompletionSource();
    var pendingManual = ManualBusy(() => manualRelease.Task);
    Check(ManualField<bool>("_saving") && !manualContent.IsEnabled, $"Manual travel {operation} freezes all editing and activates the close guard.");
    var duplicateManualRan = false;
    ManualBusy(() => { duplicateManualRan = true; return Task.CompletedTask; }).GetAwaiter().GetResult();
    Check(!duplicateManualRan && !manualContent.IsEnabled, $"Manual travel {operation} cannot start a concurrent mutation.");
    manualRelease.SetResult(); Avalonia.Threading.Dispatcher.UIThread.RunJobs(); pendingManual.GetAwaiter().GetResult();
    Check(!ManualField<bool>("_saving") && manualContent.IsEnabled, $"Manual travel {operation} restores interaction after completion.");
}
ManualField<List<CheckBox>>("_periods")[0].IsChecked = true;
var rejectedManual = ManualBusy(() => Task.FromException(new InvalidOperationException("Travel conflict")));
try { rejectedManual.GetAwaiter().GetResult(); throw new Exception("Expected travel conflict."); }
catch (InvalidOperationException error) when (error.Message == "Travel conflict") { }
Check(!ManualField<bool>("_saving") && manualContent.IsEnabled && ManualField<List<CheckBox>>("_periods")[0].IsChecked == true, "Rejected manual mutation restores the form and preserves the user's unsaved hours.");
Console.WriteLine($"PASS: {checks} constraint catalog/form assertions; no school files read or written.");
