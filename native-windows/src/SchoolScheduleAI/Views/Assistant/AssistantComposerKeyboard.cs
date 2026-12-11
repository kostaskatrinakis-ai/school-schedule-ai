using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Interactivity;

namespace SchoolScheduleAI.Views.Assistant;

internal static class AssistantComposerKeyboard
{
    public static void Attach(TextBox composer, Action send)
    {
        // Intercept before TextBox consumes Return to insert a newline.
        composer.AddHandler(InputElement.KeyDownEvent, (_, e) =>
        {
            if (e.Key != Key.Enter || e.KeyModifiers.HasFlag(KeyModifiers.Shift))
                return;
            if (e.KeyModifiers != KeyModifiers.None && e.KeyModifiers != KeyModifiers.Control)
                return;

            e.Handled = true;
            send();
        }, RoutingStrategies.Tunnel);
    }
}
