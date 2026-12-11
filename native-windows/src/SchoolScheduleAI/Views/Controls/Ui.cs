using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using SchoolScheduleAI.Services;
using Avalonia.Layout;
using Avalonia.Media;

namespace SchoolScheduleAI.Views.Controls;

public static class Ui
{
    public static void Detach(Control control)
    {
        switch(control.Parent)
        {
            case Panel panel: panel.Children.Remove(control); break;
            case ContentControl content when ReferenceEquals(content.Content,control): content.Content=null; break;
            case Decorator decorator when ReferenceEquals(decorator.Child,control): decorator.Child=null; break;
        }
    }
    public static Border Card(string title, Control body, Control? actions = null, bool collapsible = false, bool initiallyExpanded = true)
        => CardChrome.Build(title, body, actions, collapsible, initiallyExpanded);

    public static Button Button(string text, Func<Task> action)
    {
        var button = new Button { Content = text, Classes = { "glass" }, MinWidth = 0 };
        AutomationProperties.SetName(button, text);
        if (text.StartsWith("Εξαγωγή") || text.StartsWith("Λήψη")) button.Classes.Add("export-action");
        else if (text.StartsWith("Εισαγωγή") || text == "Επαναφορά") button.Classes.Add("import-action");
        else if (text.StartsWith("Διαγραφή")) button.Classes.Add("destructive");
        var running = false;
        button.Click += async (_, _) =>
        {
            if (running) return;
            running = true;
            try { await action(); }
            catch(OperationCanceledException) { }
            catch(Exception ex)
            {
                Diagnostics.Write("User action",ex.Message);
                if(TopLevel.GetTopLevel(button) is Window owner)await new DialogService{Owner=owner}.ErrorAsync(ex.Message);
            }
            finally { running = false; }
        };
        return button;
    }

    public static TextBlock Secondary(string text) => new()
    {
        Text = text,
        Classes = { "secondary" },
        TextWrapping = TextWrapping.Wrap
    };

    public static TextBox Box(string text = "", bool multiline = false) => new()
    {
        Text = text,
        AcceptsReturn = multiline,
        TextWrapping = multiline ? TextWrapping.Wrap : TextWrapping.NoWrap,
        MinHeight = multiline ? 120 : 34,
        FontFamily = multiline ? new FontFamily("Consolas") : FontFamily.Default
    };

    public static ScrollViewer Scroller(Control content) => new()
    {
        Content = content,
        VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
        HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
    };
}
