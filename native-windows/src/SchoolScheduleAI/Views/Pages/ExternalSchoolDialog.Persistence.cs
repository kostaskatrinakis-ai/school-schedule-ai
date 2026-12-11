using Avalonia.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class ExternalSchoolDialog
{
    private Task Mutate(string command, JsonObject payload, Action? afterReload = null) => WithBusyForm(async () =>
    {
        var response = await _services.Engine.ControlAsync(command, payload);
        Ensure(response);
        _status.Text = WorkspacePage.ResultMessage(response);
        _services.Refresh();
        await Reload();
        afterReload?.Invoke();
    });

    private async Task WithBusyForm(Func<Task> action)
    {
        if (_saving) return;
        var content = _window.Content as Control;
        var wasEnabled = content?.IsEnabled ?? true;
        _saving = true;
        if (content is not null) content.IsEnabled = false;
        try { await action(); }
        finally
        {
            if (content is not null) content.IsEnabled = wasEnabled;
            _saving = false;
        }
    }
}
