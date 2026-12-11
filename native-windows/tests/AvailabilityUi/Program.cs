using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using SchoolScheduleAI.Views.Pages;
using System.Text.Json.Nodes;

var temporary = Path.Combine(Path.GetTempPath(), "AvailabilityUi-" + Guid.NewGuid().ToString("N"));
Environment.SetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR", temporary);
AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
var checks = 0;
void Check(bool condition, string message) { if (!condition) throw new Exception(message); checks++; }
try
{
    using var services = new AppServices();
    var school = JsonNode.Parse("""
    {"schedule_frame":{"days":["Monday","Tuesday"],"periods_per_day":7},"teachers":[{"id":"T","name":"Teacher"}],"subjects":[{"id":"S","name":"Subject"}],"sections":[{"id":"C","name":"Section"}],"rooms":[{"id":"R","name":"Room"}],"constraints":[]}
    """)!.AsObject();
    var baseline = school.ToJsonString();
    bool dirty = false;
    Control Form(string scope, string target, Action<string>? editRule = null) => ConstraintTools.NativeAvailability(services, () => school,
        () => Task.CompletedTask, _ => { }, value => dirty = value, editRule: editRule, initialScope: scope, initialTarget: target);
    IEnumerable<Control> Controls(Control form) => form.GetLogicalDescendants().OfType<Control>();
    AvailabilityCell Cell(Control form, int period) => Controls(form).OfType<AvailabilityCell>().Single(c => c.Tag?.ToString() == "Monday:" + period);
    void Click(Button button) => button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    var teacher = Form("teacher", "T");
    Check(!Controls(teacher).OfType<ToggleButton>().Any(b => b.Tag?.ToString() is "allowed" or "blocked" or "conditional" or "external" or "travel"), "Cell editing must not require a state palette.");
    foreach (var expected in new[] { "blocked", "conditional", "external", "travel", "allowed" })
    {
        Click(Cell(teacher, 1));
        Check(Cell(teacher, 1).EffectiveStatus == expected, "Actual form click must advance to " + expected);
        Check(dirty == (expected != "allowed"), "A full cycle must restore clean state.");
        Check(AutomationProperties.GetHelpText(Cell(teacher, 1))?.Contains("Επόμενο κλικ:") == true, "The next state must be announced to assistive technology.");
    }
    for (var i = 0; i < 3; i++) Click(Cell(teacher, 1));
    Click(Cell(teacher, 2));
    Check(Cell(teacher, 1).EffectiveStatus == "external" && Cell(teacher, 2).EffectiveStatus == "blocked", "Each cell must cycle independently.");
    Click(Controls(teacher).OfType<Button>().Single(b => b.Content?.ToString() == "Ακύρωση αλλαγών πλέγματος"));
    Check(!dirty && Cell(teacher, 1).EffectiveStatus == "allowed" && Cell(teacher, 2).EffectiveStatus == "allowed", "Cancel must restore both ordinary and external drafts.");
    var strictness = Controls(teacher).OfType<ComboBox>().Single(c => c.Items.OfType<EntityChoice>().Any(v => v.Id == "soft"));
    strictness.SelectedIndex = 1; Click(Cell(teacher, 1));
    Check(strictness.SelectedIndex == 1, "Cycling must preserve the selected strictness.");
    Check(school.ToJsonString() == baseline, "Draft interactions must not mutate school data.");

    school["external_schools"] = JsonNode.Parse("""[{"id":"E","name":"Other","co_located":true,"travel_periods":0}]""");
    school["external_teaching"] = JsonNode.Parse("""[{"id":"L","teacher_id":"T","school_id":"E","day":"Monday","periods":[1,6],"subject_name":"Maths","section_name":"B2"}]""");
    school["teacher_travel"] = JsonNode.Parse("""[{"id":"V","teacher_id":"T","day":"Monday","periods":[2]}]""");
    var savedDeclarations = school.ToJsonString();
    var saved = Form("teacher", "T");
    foreach (var expected in new[] { "travel", "allowed", "blocked", "conditional", "external" })
    {
        Click(Cell(saved, 1));
        Check(Cell(saved, 1).EffectiveStatus == expected, "Saved other-school cells must remain editable: " + expected);
        Check(Cell(saved, 6).EffectiveStatus == "external", "Cycling one saved hour must preserve other hours in the same declaration.");
    }
    Check(!dirty, "Returning to the saved state must remove the draft override.");
    Click(Cell(saved, 2));
    Check(Cell(saved, 2).EffectiveStatus == "allowed" && dirty, "Saved manual travel must cycle to allowed without a dialog.");
    Click(Controls(saved).OfType<Button>().Single(b => b.Content?.ToString() == "Ακύρωση αλλαγών πλέγματος"));
    Check(Cell(saved, 2).EffectiveStatus == "travel" && !dirty, "Cancel must restore saved manual travel.");
    Check(school.ToJsonString() == savedDeclarations, "Cycling must preserve source declaration IDs and optional lesson details.");

    school["external_schools"]![0]!["co_located"] = false;
    school["external_schools"]![0]!["travel_periods"] = 1;
    var automatic = Form("teacher", "T");
    Check(Cell(automatic, 5).Content?.ToString()?.StartsWith("🔒 ") == true, "Required automatic travel must explain its protected state.");
    school.Remove("external_teaching"); school.Remove("external_schools"); school.Remove("teacher_travel");
    school["constraints"] = JsonNode.Parse("""[{"id":"END","teacher_id":"T","constraint_type":"teacher_max_period","day":"Monday","max_period":5,"is_hard":true}]""");
    string? opened = null;
    var protectedForm = Form("teacher", "T", id => opened = id);
    Click(Cell(protectedForm, 6));
    Check(opened == "END" && Cell(protectedForm, 6).EffectiveStatus == "blocked" && !dirty, "A separate end-time rule must be edited at its source, never silently replaced.");
    school["constraints"] = new JsonArray();
    foreach (var scope in new[] { "subject", "section", "room" })
    {
        var form = Form(scope, scope == "subject" ? "S" : scope == "section" ? "C" : "R");
        foreach (var expected in scope == "room" ? new[] { "blocked", "allowed" } : new[] { "blocked", "conditional", "allowed" })
        {
            Click(Cell(form, 1));
            Check(Cell(form, 1).EffectiveStatus == expected, scope + " must cycle only through supported states: " + expected);
        }
        Check(!dirty, "A full " + scope + " cycle must leave no unsaved changes.");
        if (scope != "subject") continue;
        var room = Controls(form).OfType<ComboBox>().Single(c => AutomationProperties.GetAutomationId(c) == "availability-subject-room");
        room.SelectedItem = room.Items.OfType<EntityChoice>().Single(x => x.Id == "R");
        Check(dirty, "Changing only the subject room must enable saving and protect unsaved state.");
        Click(Controls(form).OfType<Button>().Single(b => b.Content?.ToString() == "Ακύρωση αλλαγών πλέγματος"));
        Check(!dirty && ((EntityChoice)room.SelectedItem!).Id == "", "Cancel must restore the original subject room.");
    }
    Check(school.ToJsonString() == baseline, "All draft and category interactions must preserve the original school data.");
    Console.WriteLine($"PASS: {checks} actual availability UI checks.");
}
finally { if (Directory.Exists(temporary)) Directory.Delete(temporary, true); }
