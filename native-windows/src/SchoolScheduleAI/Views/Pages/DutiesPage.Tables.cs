using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DutiesPage
{
    private Control DutyTable(bool byTeacher)
    {
        var days = ScheduleData.Days(School); var assignments = ScheduleData.Objects(School["duty_assignments"]).ToArray();
        var grid = new Grid { ColumnDefinitions = new ColumnDefinitions("210," + string.Join(',', days.Select(_ => "152"))), ColumnSpacing = 6, RowSpacing = 6 };
        void Add(Control child, int row, int col) { while (grid.RowDefinitions.Count <= row) grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto)); Grid.SetRow(child, row); Grid.SetColumn(child, col); grid.Children.Add(child); }
        Add(NativeLayout.Cell(byTeacher ? "Καθηγητής" : "Πόστο / Βάρδια"), 0, 0);
        for (var d = 0; d < days.Length; d++) Add(NativeLayout.Cell(ScheduleData.DayLabel(days[d])), 0, d + 1);
        var rowIndex = 1;
        if (byTeacher)
        {
            foreach (var teacher in ScheduleData.Choices(School, "teachers").Where(t => assignments.Any(a => ScheduleData.S(a, "teacher_id") == t.Id)))
            {
                Add(NativeLayout.Cell(teacher.Name), rowIndex, 0);
                for (var d = 0; d < days.Length; d++) Add(NativeLayout.Cell(string.Join("\n", assignments.Where(a => ScheduleData.S(a, "teacher_id") == teacher.Id && ScheduleData.S(a, "day") == days[d]).Select(a => ScheduleData.Name(School, "duty_posts", ScheduleData.S(a, "post_id")) + (ScheduleData.S(a, "segment") switch { "first" => " (1η)", "second" => " (2η)", _ => "" })))), rowIndex, d + 1);
                rowIndex++;
            }
        }
        else foreach (var post in ScheduleData.Objects(School["duty_posts"]))
        {
            foreach (var segment in ScheduleData.B(post, "split_enabled") && ScheduleData.Periods(School) >= 2 ? new[] { "first", "second" } : new[] { "full" })
            for (var slot = 0; slot < ScheduleData.I(post, "required_teachers", 1); slot++)
            {
                var slotIndex = slot; var postId = ScheduleData.S(post, "id");
                Add(NativeLayout.Cell(ScheduleData.S(post, "name") + $" · Θέση {slot + 1}" + (segment switch { "first" => " · 1η βάρδια", "second" => " · 2η βάρδια", _ => "" })), rowIndex, 0);
                for (var d = 0; d < days.Length; d++)
                {
                    var day = days[d]; var assignment = assignments.FirstOrDefault(a => ScheduleData.S(a, "post_id") == postId && ScheduleData.S(a, "day") == day && ScheduleData.S(a, "segment") == segment && ScheduleData.I(a, "slot_index") == slotIndex);
                    var choices = new[] { new EntityChoice("", "— (κενό)") }.Concat(ScheduleData.Choices(School, "teachers")).ToArray();
                    var picker = new ComboBox { ItemsSource = choices, Width = 152, SelectedItem = choices.FirstOrDefault(t => t.Id == ScheduleData.S(assignment, "teacher_id")) ?? choices[0] };
                    Avalonia.Automation.AutomationProperties.SetName(picker, ScheduleData.S(post, "name") + " " + ScheduleData.DayLabel(day) + " " + segment + " " + (slot + 1));
                    picker.SelectionChanged += async (_, _) => { try { await Command("set-duty-assignment", new() { ["post_id"] = postId, ["day"] = day, ["slot_index"] = slotIndex, ["segment"] = segment, ["teacher_id"] = (picker.SelectedItem as EntityChoice)?.Id }); } catch (Exception ex) { await Services.Dialogs.ErrorAsync(ex.Message); } };
                    Add(picker, rowIndex, d + 1);
                }
                rowIndex++;
            }
        }
        return new StackPanel { Spacing = 10, Children = { Ui.Secondary(byTeacher ? "Ποια μέρα έχει εφημερία ο κάθε καθηγητής (και σε ποιο πόστο)." : "Ημέρες σε στήλες, πόστα σε γραμμές. Πάτησε σε ένα κελί για να αλλάξεις τον καθηγητή."), new ScrollViewer { Content = grid, HorizontalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto } } };
    }
}
