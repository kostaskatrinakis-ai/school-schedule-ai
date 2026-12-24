using System.Diagnostics;
using System.Reflection;
using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Themes.Fluent;
using Avalonia.Threading;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Pages;

// Opt in with --gel-runtime and a prepared runtime/.python/python.exe beside
// the test executable. Both school profiles live under a private temporary root.
internal static class GelRuntimeChecks
{
    private static IEnumerable<T> All<T>(Control root) => root.GetLogicalDescendants().OfType<T>();
    private static void Click(Control root, string name)
    {
        var button = All<Button>(root).First(b => Equals(b.Content, name) && b.IsEffectivelyVisible);
        if (!button.IsEffectivelyEnabled) throw new Exception($"Disabled button {name}");
        button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Dispatcher.UIThread.RunJobs();
    }

    internal static void Run(Action<bool, string> check)
    {
        if (!File.Exists(Path.Combine(AppPaths.BundledRuntime, ".python", "python.exe")))
            throw new FileNotFoundException("Prepare runtime/.python/python.exe in the test output before --gel-runtime.");
        Application.Current!.Styles.Add(new FluentTheme());
        var root = Directory.CreateTempSubdirectory("school-gel-ui-");
        var old = Environment.GetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR");
        Environment.SetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR", root.FullName);
        var configure = typeof(AppServices).Assembly.GetType("SchoolScheduleAI.Services.SchoolProfiles")!
            .GetMethod("Configure", BindingFlags.Public | BindingFlags.Static)!;
        void Profile(string name) => configure.Invoke(null, [new[] { "--school-profile=" + name }]);
        var window = new Window { Width = 1160, Height = 760 };
        window.Show();
        try
        {
            var main = AppPaths.SchoolDataPath;
            using (var services = new AppServices())
            {
                Wait(services.Engine.InitializeAsync());
                check(!ScheduleData.IsGel(Read(services.Store.LoadAsync())), "The main profile still starts as Gymnasium.");
                var gym = File.ReadAllBytes(main);
                Profile("gel");
                using (var gel = new AppServices())
                {
                    Wait(gel.Engine.InitializeAsync());
                    var initialized = Read(gel.Store.LoadAsync());
                    check(ScheduleData.IsGel(initialized) && ScheduleData.Objects(initialized["subjects"]).Any(),
                        "A secondary GEL profile initializes the catalog automatically.");
                }
                check(gym.SequenceEqual(File.ReadAllBytes(main)), "Initializing the second school leaves the main file byte-identical.");
                Profile("main");
            }
            using var app = new AppServices();
            app.Dialogs.Attach(window);
            window.Content = PageFactory.Create("sections", app);
            Until(() => Segment("gel") != null, "school type picker");
            Segment("gel")!.IsChecked = true;
            Until(() => All<Button>(window).Any(b => Equals(b.Content, "Διαχείριση ομάδων ΓΕΛ")), "GEL catalog");
            var school = Read(app.Store.LoadAsync());
            check(ScheduleData.IsGel(school) && ScheduleData.Objects(school["subjects"]).Any(s => ScheduleData.S(s, "id") == "OP_BIO_GEL"),
                "The picker loads the actual GEL catalog into a blank profile.");
            foreach (var (grade, hours) in new[] { ("A", 35), ("B", 35), ("C", 32) })
            {
                var row = Read(app.Engine.ControlAsync("subject-curriculum", new JsonObject { ["grade"] = grade }));
                check(ScheduleData.I(row, "total_hours") == hours, "Correct pupil hours for grade " + grade);
            }
            Input<TextBox>("sections-name")!.Text = "Γ1";
            Input<ComboBox>("sections-grade")!.SelectedIndex = 2;
            Input<NumericUpDown>("sections-count")!.Value = 4;
            Dispatcher.UIThread.RunJobs();
            Click(window, "Προσθήκη");
            Until(() => All<Button>(window).Any(b => Equals(b.Content, "Διαχείριση ομάδων ΓΕΛ") && b.IsEnabled), "section creation");
            Click(window, "Διαχείριση ομάδων ΓΕΛ");
            Until(() => window.OwnedWindows.OfType<GelGroupsDialog>().Any(), "group editor");
            var dialog = window.OwnedWindows.OfType<GelGroupsDialog>().Single();
            var members = All<TextBox>(dialog).Where(t => AutomationProperties.GetName(t) == "Γ1").ToArray();
            check(members.Length == 4, "The persisted grade is Γ΄.");
            for (var i = 0; i < members.Length; i++) members[i].Text = (i + 1).ToString();
            var shared = All<TextBox>(dialog).Where(t => AutomationProperties.GetName(t) == "Κοινή διδασκαλία").ToArray();
            shared[1].Text = shared[2].Text = "Κ1";
            Dispatcher.UIThread.RunJobs();
            Click(dialog, "Έλεγχος και προεπισκόπηση");
            Until(() => All<Button>(dialog).Any(b => Equals(b.Content, "Αποθήκευση ομάδων") && b.IsEnabled), "partition preview");
            check(ScheduleData.Objects(Read(app.Store.LoadAsync())["sections"]).Count() == 1, "Preview leaves the school file intact.");
            Click(dialog, "Αποθήκευση ομάδων");
            Until(() => !dialog.IsVisible, "partition save");
            school = Read(app.Store.LoadAsync());
            var groups = ScheduleData.Objects(school["sections"]).Where(s => ScheduleData.IsGelGroup(school, s)).ToArray();
            check(groups.Length == 10, "Four main, three core and three general groups persist.");
            var health = ScheduleData.S(groups.Single(s => ScheduleData.S(s, "id").EndsWith("_health")), "id");
            window.Content = PageFactory.Create("subjects", app);
            Until(() => Segment("C") != null, "curriculum picker");
            Segment("C")!.IsChecked = true;
            Until(() => All<TextBlock>(window).Any(t => t.Text?.Contains("Γενική παιδεία · Μαθηματικά") == true), "GEL curriculum");
            check(All<TextBlock>(window).Count(t => t.Text?.Contains("Γενική παιδεία · Ιστορία") == true) == 3,
                "The grade C curriculum shows the correct general education choice for each track.");
            window.Content = PageFactory.Create("teachers", app);
            Until(() => Input<TextBox>("teachers-name") != null, "teacher input");
            Input<TextBox>("teachers-name")!.Text = "Δοκιμή Ιατρικής";
            var specialty = Input<ComboBox>("teachers-specialty")!;
            specialty.SelectedItem = specialty.Items.Cast<object>().Single(t => t.ToString()!.StartsWith("ΠΕ87.01"));
            Input<NumericUpDown>("teachers-max_weekly_hours")!.Value = 20;
            Dispatcher.UIThread.RunJobs();
            Click(window, "Προσθήκη");
            Until(() => Input<TextBox>("teachers-name")?.Text == "", "teacher creation");
            window.Content = PageFactory.Create("curriculum", app);
            Until(() => Input<ComboBox>("assignment-subject") != null, "base assignments");
            Segment("group")!.IsChecked = true;
            Until(() => Input<ComboBox>("assignment-subject") != null, "group assignments");
            var section = All<ComboBox>(window).Single(x => x.Items.OfType<EntityChoice>().Any(t => t.Id == health));
            section.SelectedItem = section.Items.OfType<EntityChoice>().Single(t => t.Id == health);
            Until(() => Input<ComboBox>("assignment-subject")?.Items.OfType<EntityChoice>().Any(t => t.Id == "OP_BIO_GEL") == true, "health subject");
            Input<ComboBox>("assignment-subject")!.SelectedIndex = 1;
            Input<ComboBox>("assignment-type")!.SelectedIndex = 3;
            var teacher = Input<ComboBox>("assignment-teacher")!;
            check(teacher.ItemCount == 2, "The C-only teacher appears under all types.");
            teacher.SelectedIndex = 1;
            Click(window, "Προσθήκη");
            Until(() => Input<ComboBox>("assignment-subject")?.ItemCount == 1, "assignment save");
            var assignment = ScheduleData.Objects(Read(app.Store.LoadAsync())["teaching_requirements"]).Single();
            check(ScheduleData.S(assignment, "assignment_type") == "C" && ScheduleData.I(assignment, "hours_per_week") == 6 &&
                ScheduleData.S(assignment, "section_id") == health, "The correct rank, hours and group are stored.");
            window.Content = PageFactory.Create("schedule", app);
            Until(() => Segment("group") != null, "schedule view");
            Segment("group")!.IsChecked = true;
            check(All<Button>(window).Any(b => Equals(b.Content, "PDF επιλεγμένης ομάδας") && b.IsEffectivelyVisible),
                "The selected group has an accessible PDF action.");
        }
        finally
        {
            window.Close();
            Profile("main");
            Environment.SetEnvironmentVariable("SCHOOL_SCHEDULE_DATA_DIR", old);
            root.Delete(true);
        }

        T? Input<T>(string id) where T : Control => All<T>(window).FirstOrDefault(c => AutomationProperties.GetAutomationId(c) == id);
        ToggleButton? Segment(string id) => All<ToggleButton>(window).SingleOrDefault(x => Equals(x.Tag, id));
        T Read<T>(Task<T> job) { Wait(job); return job.Result; }
        void Wait(Task job) { Until(() => job.IsCompleted, "runtime"); job.GetAwaiter().GetResult(); }
        void Until(Func<bool> ready, string label)
        {
            var timer = Stopwatch.StartNew();
            while (!ready())
            {
                Dispatcher.UIThread.RunJobs();
                var modal = window.OwnedWindows.FirstOrDefault(w => w.IsVisible && w is not GelGroupsDialog);
                if (modal != null || timer.Elapsed.TotalSeconds > 30)
                {
                    var target = modal ?? window.OwnedWindows.LastOrDefault() ?? window;
                    throw new Exception(label + " failed. " + string.Join(" | ", All<TextBlock>(target).Select(t => t.Text).TakeLast(10)));
                }
                Thread.Sleep(10);
            }
        }
    }
}
