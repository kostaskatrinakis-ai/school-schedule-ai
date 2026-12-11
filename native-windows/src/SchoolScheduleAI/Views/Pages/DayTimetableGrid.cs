using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Styling;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed class DayTimetableGrid : UserControl
{
    public DayTimetableGrid(JsonObject school, JsonObject plan, string scope, bool compact)
    {
        var rows = EmergencyScheduleProjection.Rows(school, plan, scope, compact).ToList();
        var day = ScheduleData.S(plan, "day");
        var externalByTeacher = new Dictionary<string, Dictionary<string, ExternalSchoolDisplay.Slot>>();
        if (scope == "teacher")
        {
            foreach (var teacher in ScheduleData.Choices(school, "teachers"))
            {
                var slots = ExternalSchoolDisplay.Slots(school, teacher.Id).Where(s => s.Key.StartsWith(day + ":", StringComparison.Ordinal)).ToDictionary(s => s.Key, s => s.Value);
                if (slots.Count == 0) continue;
                externalByTeacher[teacher.Id] = slots;
                if (!rows.Any(r => r.Id == teacher.Id)) rows.Add(new EmergencyDayRow(teacher.Id, teacher.Name, new Dictionary<int, string>()));
            }
            rows = rows.OrderBy(r => r.Name, StringComparer.CurrentCulture).ToList();
        }
        if (rows.Count == 0) { Content = NativeLayout.Empty("Καμία διδασκαλία αυτή την ημέρα.", "", "schedule"); return; }
        var periods = ScheduleData.Periods(school);
        var width = compact ? 92 : 128;
        var grid = new Grid { ColumnDefinitions = new ColumnDefinitions("140," + string.Join(',', Enumerable.Range(1, periods).Select(_ => width.ToString()))), RowSpacing = 4, ColumnSpacing = 2 };
        void Add(Control control, int row, int col)
        {
            while (grid.RowDefinitions.Count <= row) grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
            Grid.SetRow(control, row); Grid.SetColumn(control, col); grid.Children.Add(control);
        }
        Add(NativeLayout.Cell(scope == "teacher" ? "Εκπαιδευτικός" : "Τμήμα"), 0, 0);
        for (var period = 1; period <= periods; period++) Add(NativeLayout.Cell(ScheduleData.PeriodLabel(period)), 0, period);
        for (var row = 0; row < rows.Count; row++)
        {
            var entity = rows[row];
            Add(NativeLayout.Cell(entity.Name), row + 1, 0);
            for (var period = 1; period <= periods; period++)
            {
                var occupied = entity.Cells.TryGetValue(period, out var text);
                ExternalSchoolDisplay.Slot? external = null;
                if (externalByTeacher.TryGetValue(entity.Id, out var externalSlots)) externalSlots.TryGetValue($"{day}:{period}", out external);
                var gap = !occupied && scope != "teacher" && period < entity.LastTeachingPeriod;
                var label = new TextBlock
                {
                    Text = occupied ? text : gap ? "κενό" : "—", FontSize = compact ? 11 : 12,
                    FontWeight = occupied || gap ? FontWeight.Medium : FontWeight.Normal,
                    TextWrapping = TextWrapping.Wrap, TextAlignment = TextAlignment.Center,
                    VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Stretch,
                    MaxLines = compact ? 2 : 0, TextTrimming = compact ? TextTrimming.CharacterEllipsis : TextTrimming.None
                };
                // Parallel lessons keep their own subject colors within the same period.
                var lessonStack = new Grid { RowSpacing = 3 };
                if (occupied)
                    foreach (var lesson in entity.Lessons[period])
                    {
                        var tile = new EmergencyLessonTile(lesson, compact);
                        Grid.SetRow(tile, lessonStack.RowDefinitions.Count);
                        lessonStack.RowDefinitions.Add(new RowDefinition(GridLength.Star));
                        lessonStack.Children.Add(tile);
                    }
                if (external is not null)
                {
                    var tile = ExternalSchoolTile.Create(external, compact, occupied);
                    Grid.SetRow(tile, lessonStack.RowDefinitions.Count); lessonStack.RowDefinitions.Add(new RowDefinition(GridLength.Auto)); lessonStack.Children.Add(tile);
                }
                var cell = new Border
                {
                    CornerRadius = new CornerRadius(4), Padding = new Thickness(occupied ? 2 : 6),
                    BorderThickness = new Thickness(.5), MinHeight = compact ? 48 : 76, Child = occupied || external is not null ? lessonStack : label,
                    VerticalAlignment = VerticalAlignment.Stretch
                };
                AutomationProperties.SetAutomationId(cell, $"emergency-cell-{scope}-{entity.Id}-{period}");
                AutomationProperties.SetName(cell, external is not null ? string.Join(" · ", new[] { text, external.Label }.Where(t => !string.IsNullOrEmpty(t))) : occupied ? text : gap ? "κενό" : "—");
                if (occupied) ToolTip.SetTip(cell, text);
                void Colorize()
                {
                    var dark = ActualThemeVariant == ThemeVariant.Dark;
                    cell.Background = occupied || external is not null ? Brushes.Transparent : new SolidColorBrush(Color.Parse(gap ? (dark ? "#593030" : "#F6DDDD")
                        : (dark ? "#20252C" : "#EDF0F4")));
                    cell.BorderBrush = new SolidColorBrush(Color.Parse(dark ? "#526077" : "#BEC9D9"));
                    label.Foreground = new SolidColorBrush(Color.Parse(gap ? (dark ? "#FFACAC" : "#A82222")
                        : occupied ? (dark ? "#EEF3FC" : "#182238") : (dark ? "#A7AFBC" : "#737C8B")));
                }
                ActualThemeVariantChanged += (_, _) => Colorize(); Colorize();
                Add(cell, row + 1, period);
            }
        }
        Content = new StackPanel { Spacing = 8, Children = {
            // The containing page owns vertical scrolling; this viewer only pans hours.
            // Disabling its vertical viewport keeps the final section reachable.
            new ScrollViewer { Content = grid,
                HorizontalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto,
                VerticalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Disabled },
            Ui.Secondary(scope == "teacher"
                ? "Ημερήσιο πρόγραμμα εκπαιδευτικών: μαθήματα στο σχολείο μας, σε άλλα σχολεία και προστατευμένη μετακίνηση. Τα εξωτερικά μαθήματα δεν είναι τοπικές αναθέσεις και η μετακίνηση δεν είναι διδασκαλία."
                : "Κάθε στήλη είναι μία διδακτική ώρα. Τα παράλληλα μαθήματα ομάδων εμφανίζονται μαζί στο ίδιο κελί. Κόκκινο «κενό» σημαίνει κενή ώρα πριν από το τελευταίο μάθημα· «—» μετά το τελευταίο μάθημα σημαίνει νωρίτερη λήξη.")
        } };
    }
}
