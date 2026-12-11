using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Interactivity;
using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;
namespace SchoolScheduleAI.Views.Pages;

internal static class LessonInteraction
{
    private static readonly DataFormat<string> Format = DataFormat.CreateStringApplicationFormat("SchoolScheduleAI.EditorLesson");
    public static void Drag(Button button, Lesson lesson)
    {
        Point? start = null;
        // Buttons handle the press themselves; observe it during tunnelling so
        // selecting a lesson does not prevent starting its native drag session.
        button.AddHandler(InputElement.PointerPressedEvent, (_, e) => { if (e.GetCurrentPoint(button).Properties.IsLeftButtonPressed) start = e.GetPosition(button); }, RoutingStrategies.Tunnel, handledEventsToo: true);
        button.AddHandler(InputElement.PointerReleasedEvent, (_, _) => start = null, RoutingStrategies.Tunnel, handledEventsToo: true);
        button.AddHandler(InputElement.PointerMovedEvent, async (_, e) =>
        {
            if (start is not Point origin || !e.GetCurrentPoint(button).Properties.IsLeftButtonPressed || Math.Abs(e.GetPosition(button).X - origin.X) + Math.Abs(e.GetPosition(button).Y - origin.Y) < 6) return;
            start = null; using var data = new DataTransfer(); data.Add(DataTransferItem.Create(Format, new JsonObject { ["id"] = lesson.AssignmentId, ["index"] = lesson.Index }.ToJsonString()));
            await DragDrop.DoDragDropAsync(e, data, DragDropEffects.Move);
        }, RoutingStrategies.Tunnel, handledEventsToo: true);
    }
    public static void Drop(Control cell, IReadOnlyList<Lesson> lessons, Func<Lesson, bool> allowed, Action<Lesson> move)
    {
        Lesson? Read(DragEventArgs e)
        {
            try { var text = e.DataTransfer.TryGetValue(Format); if (text is null) return null; var key = JsonNode.Parse(text); return lessons.FirstOrDefault(l => l.AssignmentId == ScheduleData.S(key, "id") && l.Index == ScheduleData.I(key, "index", -1) && allowed(l)); }
            catch (System.Text.Json.JsonException) { return null; }
        }
        DragDrop.SetAllowDrop(cell, true);
        cell.AddHandler(DragDrop.DragOverEvent, (_, e) => e.DragEffects = Read(e) is null ? DragDropEffects.None : DragDropEffects.Move);
        cell.AddHandler(DragDrop.DropEvent, (_, e) => { if (Read(e) is Lesson lesson) { move(lesson); e.Handled = true; } });
    }
}
