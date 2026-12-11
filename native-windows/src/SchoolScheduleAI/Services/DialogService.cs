using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Avalonia.Threading;
using System.Text.Json;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Services;
public sealed class DialogService
{
    public Window? Owner { get; set; }
    public string DefaultExportFolder
    {
        get
        {
            var folder = Path.Combine(AppPaths.DataRoot, "exports");
            Directory.CreateDirectory(folder);
            return folder;
        }
    }
    public void Attach(Window owner) => Owner = owner;
    public Task ErrorAsync(string message) => InfoAsync("Σφάλμα", message);
    public async Task InfoAsync(string title, string message)
    {
        if (!Dispatcher.UIThread.CheckAccess()) { await Dispatcher.UIThread.InvokeAsync(() => InfoAsync(title, message)); return; }
        var window = Create(title);
        var button = new Button { Content = "OK", HorizontalAlignment = HorizontalAlignment.Right, IsDefault = true };
        button.Click += (_, _) => window.Close();
        window.Content = Layout(new ScrollViewer { Content = new TextBlock { Text = message, TextWrapping = TextWrapping.Wrap, MaxWidth = 660 }, MaxHeight = 560 }, button);
        await window.ShowFittedDialogAsync(RequireOwner());
    }
    public async Task<bool> ConfirmAsync(string title, string message)
    {
        var window = Create(title);
        var yes = new Button { Content = "Συνέχεια", IsDefault = true };
        var no = new Button { Content = "Ακύρωση", IsCancel = true };
        yes.Click += (_, _) => window.Close(true); no.Click += (_, _) => window.Close(false);
        window.Content = Layout(new TextBlock { Text = message, TextWrapping = TextWrapping.Wrap, MaxWidth = 620 }, Buttons(no, yes));
        return await window.ShowFittedDialogAsync<bool>(RequireOwner());
    }
    public async Task<string?> PromptAsync(string title, string message, string initial = "", bool secret = false)
    {
        var window = Create(title); var input = new TextBox { Text = initial, MinWidth = 360 };
        if (secret) input.PasswordChar = '●';
        var save = new Button { Content = "Αποθήκευση", IsDefault = true }; var cancel = new Button { Content = "Ακύρωση", IsCancel = true };
        save.Click += (_, _) => window.Close(input.Text); cancel.Click += (_, _) => window.Close(null);
        window.Content = Layout(new StackPanel { Spacing = 12, Children = { new TextBlock { Text = message, TextWrapping = TextWrapping.Wrap }, input } }, Buttons(cancel, save));
        window.Opened += (_, _) => input.Focus(); return await window.ShowFittedDialogAsync<string?>(RequireOwner());
    }
    public async Task<string?> OpenFileAsync(string title, string[]? patterns = null) => (await OpenFilesAsync(title, patterns, false)).FirstOrDefault();
    public Task<IReadOnlyList<string>> OpenFilesAsync(string title, string[]? patterns = null) => OpenFilesAsync(title, patterns, true);
    private async Task<IReadOnlyList<string>> OpenFilesAsync(string title, string[]? patterns, bool multiple)
    {
        var files = await RequireOwner().StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions { Title = title, AllowMultiple = multiple, FileTypeFilter = FileTypes(patterns) });
        return files.Select(x => x.TryGetLocalPath()).OfType<string>().ToArray();
    }
    public async Task<string?> SaveFileAsync(string title, string suggestedName, string[]? patterns = null)
    {
        var file = await RequireOwner().StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions { Title = title, SuggestedFileName = suggestedName, ShowOverwritePrompt = true, FileTypeChoices = FileTypes(patterns), DefaultExtension = Path.GetExtension(suggestedName).TrimStart('.') });
        return file?.TryGetLocalPath();
    }
    private static IReadOnlyList<FilePickerFileType>? FileTypes(string[]? patterns) => patterns is { Length: > 0 } ? [new FilePickerFileType("Αρχεία") { Patterns = patterns.Select(p=>p.Contains('*')?p:"*."+p.TrimStart('.')).ToArray() }, FilePickerFileTypes.All] : null;
    private Window RequireOwner()
    {
        var window = Owner ?? throw new InvalidOperationException("Δεν υπάρχει ενεργό παράθυρο.");
        while (window.OwnedWindows.LastOrDefault(child => child.IsVisible) is Window child) window = child;
        return window;
    }
    private static Window Create(string title) => new() { Title = title, SizeToContent = SizeToContent.WidthAndHeight, MinWidth = 420, MaxWidth = 860, CanResize = true, WindowStartupLocation = WindowStartupLocation.CenterOwner };
    private static StackPanel Buttons(params Control[] controls)
    {
        var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 10, HorizontalAlignment = HorizontalAlignment.Right };
        foreach (var control in controls) row.Children.Add(control); return row;
    }
    private static StackPanel Layout(Control body, Control actions) => new() { Margin = new Thickness(24), Spacing = 22, Children = { body, actions } };
}
