using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using Avalonia.Styling;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

/// <summary>Mac schedule scopes: teachers across the week, sections by day and period.</summary>
public sealed class ScheduleOverviewGrid : UserControl
{
    public ScheduleOverviewGrid(JsonObject school, JsonNode schedule, string scope, string? selectedDay, bool compact, string? onlyDay = null, string? search = null, Action<Lesson>? onSelect = null, Func<Lesson?>? selected = null, Action<Lesson, string, int>? onMove = null)
    {
        var lessons = ScheduleData.Lessons(schedule);
        var days = ScheduleData.Days(school).Where(d => (scope != "day" || d == selectedDay) && (onlyDay is null || d == onlyDay)).ToArray();
        var periods = ScheduleData.Periods(school);
        var teachers = scope == "teachers"; var entityRows = teachers || scope == "sections";
        var groups = ScheduleData.Objects(school["sections"]).Where(s => ScheduleData.B(s, "is_teaching_group")).Select(s => ScheduleData.S(s, "id")).ToHashSet();
        var entities = ScheduleData.Choices(school, teachers ? "teachers" : "sections").Where(e => teachers || !groups.Contains(e.Id)).ToArray();
        var externalByTeacher = teachers ? entities.ToDictionary(e => e.Id, e => ExternalSchoolDisplay.Slots(school, e.Id)) : new Dictionary<string, Dictionary<string, ExternalSchoolDisplay.Slot>>();
        var width = compact ? 88 : 150;
        var columns = entityRows ? days.Length * periods : entities.Length;
        var grid = new Grid { ColumnDefinitions = new ColumnDefinitions((teachers ? "180" : "180") + (columns > 0 ? "," + string.Join(',', Enumerable.Repeat(width.ToString(), columns)) : "")), ColumnSpacing = 6, RowSpacing = 6 };
        void Add(Control control, int row, int col) { while (grid.RowDefinitions.Count <= row) grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto)); Grid.SetRow(control, row); Grid.SetColumn(control, col); grid.Children.Add(control); }
        Add(NativeLayout.Cell(entityRows ? (teachers ? "Εκπαιδευτικός" : "Τμήμα") : "Ημέρα / Ώρα"), 0, 0);
        bool Applies(Lesson lesson, EntityChoice entity) => teachers ? lesson.TeacherId == entity.Id || lesson.CoTeacherId == entity.Id : ScheduleData.SectionContains(school, lesson.SectionId, entity.Id);
        Control Cell(EntityChoice entity, string day, int period)
        {
            var stack = new StackPanel { Spacing = 4 };
            if (externalByTeacher.TryGetValue(entity.Id, out var externalSlots) && externalSlots.TryGetValue($"{day}:{period}", out var external))
                stack.Children.Add(ExternalSchoolTile.Create(external, compact, lessons.Any(l => l.Day == day && l.Period == period && Applies(l, entity))));
            foreach (var lesson in lessons.Where(l => l.Day == day && l.Period == period && Applies(l, entity) && (string.IsNullOrWhiteSpace(search) || string.Join(" ", ScheduleData.Name(school,"subjects",l.SubjectId), ScheduleData.Name(school,"teachers",l.TeacherId), ScheduleData.Name(school,"sections",l.SectionId), ScheduleData.Name(school,"rooms",l.RoomId)).Contains(search, StringComparison.CurrentCultureIgnoreCase))))
            {
                var subject = ScheduleData.Name(school, "subjects", lesson.SubjectId);
                var text = new TextBlock { Text = subject + "\n" + ScheduleData.Name(school, teachers ? "sections" : "teachers", teachers ? lesson.SectionId : lesson.TeacherId), FontSize = compact ? 10 : 12, TextWrapping = TextWrapping.Wrap };
                var group = ScheduleData.Objects(school["sections"]).FirstOrDefault(s => ScheduleData.S(s, "id") == lesson.SectionId);
                if (!teachers && group is not null && ScheduleData.B(group, "is_teaching_group"))
                {
                    int count = ScheduleData.I(group["member_student_counts"], entity.Id, ScheduleData.I(group, "count"));
                    text.Text += "\n" + ScheduleData.S(group, "name") + (count > 0 ? $" · {count} μαθητές" : "");
                }
                if (!compact && lesson.CoTeacherId.Length > 0 && !teachers) text.Text += "\n+ " + ScheduleData.Name(school, "teachers", lesson.CoTeacherId);
                if (!compact && lesson.RoomId.Length > 0) text.Text += "\n" + ScheduleData.Name(school, "rooms", lesson.RoomId);
                var tile = new Button { HorizontalContentAlignment = Avalonia.Layout.HorizontalAlignment.Stretch, Padding = new Thickness(7), CornerRadius = new CornerRadius(7), BorderThickness = new Thickness(3, 0, 0, 0), Content = text };
                Avalonia.Automation.AutomationProperties.SetAutomationId(tile, $"schedule-overview-lesson-{entity.Id}-{lesson.AssignmentId}-{lesson.Index}");
                Avalonia.Automation.AutomationProperties.SetName(tile, subject + " · " + entity.Name + " · " + ScheduleData.DayLabel(day) + $" {period}η");
                void Colorize() { var palette = SubjectPalette.Get(lesson.SubjectId, subject, ActualThemeVariant == ThemeVariant.Dark); tile.Background = new SolidColorBrush(palette.Surface); tile.BorderBrush = new SolidColorBrush(palette.Accent); text.Foreground = new SolidColorBrush(palette.Foreground); }
                ActualThemeVariantChanged += (_, _) => Colorize(); Colorize();
                if (onSelect is not null) { tile.Click += (_, e) => { onSelect(lesson); e.Handled = true; }; LessonInteraction.Drag(tile, lesson); }
                stack.Children.Add(tile);
            }
            if (stack.Children.Count == 0) stack.Children.Add(new TextBlock { Text="—", Foreground=Brushes.Gray, HorizontalAlignment=Avalonia.Layout.HorizontalAlignment.Center });
            var cell = new Button { VerticalContentAlignment=Avalonia.Layout.VerticalAlignment.Stretch, Classes = { "inset" }, HorizontalContentAlignment = Avalonia.Layout.HorizontalAlignment.Stretch, CornerRadius = new CornerRadius(6), Padding = new Thickness(2), MinHeight = compact ? 48 : 76, Content = stack };
            Avalonia.Automation.AutomationProperties.SetName(cell, entity.Name + " · " + ScheduleData.DayLabel(day) + $" {period}η ώρα");
            Avalonia.Automation.AutomationProperties.SetAutomationId(cell, $"schedule-overview-{scope}-{entity.Id}-{day}-{period}");
            if (onMove is not null) {
                cell.Click += (_, _) => { if (selected?.Invoke() is Lesson lesson && Applies(lesson, entity)) onMove(lesson, day, period); };
                LessonInteraction.Drop(cell, lessons, l => Applies(l, entity), l => onMove(l, day, period));
            }
            return cell;
        }
        if (entityRows)
        {
            for (var d = 0; d < days.Length; d++) for (var p = 1; p <= periods; p++) Add(NativeLayout.Cell(ScheduleData.DayLabel(days[d]) + "\n" + ScheduleData.PeriodLabel(p)), 0, d * periods + p);
            for (var e = 0; e < entities.Length; e++)
            {
                Add(NativeLayout.Cell(entities[e].Name), e + 1, 0);
                for (var d = 0; d < days.Length; d++) for (var p = 1; p <= periods; p++) Add(Cell(entities[e], days[d], p), e + 1, d * periods + p);
            }
        }
        else
        {
            for (var e = 0; e < entities.Length; e++) Add(NativeLayout.Cell(entities[e].Name), 0, e + 1);
            for (var d = 0; d < days.Length; d++) for (var p = 1; p <= periods; p++)
            {
                var row = d * periods + p; Add(NativeLayout.Cell((p == 1 ? ScheduleData.DayLabel(days[d]) + "\n" : "") + ScheduleData.PeriodLabel(p)), row, 0);
                for (var e = 0; e < entities.Length; e++) Add(Cell(entities[e], days[d], p), row, e + 1);
            }
        }
        Content = new ScrollViewer { Content = grid, HorizontalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto, MinHeight = scope == "day" ? 360 : 520 };
    }
}
