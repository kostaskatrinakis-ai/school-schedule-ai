using System.Diagnostics;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using SchoolScheduleAI.Models;
using SchoolScheduleAI.Services.Assistant;

namespace SchoolScheduleAI.Views.Assistant;

public sealed partial class AssistantHost
{
    private void SetAssistantMode(string mode)
    {
        _mode = mode;
        RenderMode();
    }

    private void RenderMode()
    {
        _composerSurface.IsVisible = _mode == "live";
        RefreshModeButtons();
        _body.Content = _mode switch
        {
            "history" => HistoryMode(),
            "codex" => CodexMode(),
            "telegram" => TelegramMode(),
            _ => LiveMode(),
        };
    }

    private Control LiveMode()
    {
        Controls.Ui.Detach(_context); Controls.Ui.Detach(_validationNotice); Controls.Ui.Detach(_messageList);
        var grid = new Grid { RowDefinitions = new RowDefinitions("Auto,Auto,*"), RowSpacing = 10 };
        grid.Children.Add(_context); Grid.SetRow(_validationNotice, 1); grid.Children.Add(_validationNotice);
        var scroll = new ScrollViewer { Content = _messageList, Margin = new Thickness(2, 8, 2, 10), VerticalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto };
        Grid.SetRow(scroll, 2); grid.Children.Add(scroll);
        EventHandler? afterLayout = null;
        afterLayout = (_, _) => { if (scroll.Viewport.Height <= 0) return; scroll.LayoutUpdated -= afterLayout; scroll.ScrollToEnd(); };
        scroll.LayoutUpdated += afterLayout;
        scroll.ScrollChanged += (_, e) => { if (e.ExtentDelta.Y != 0 || e.ViewportDelta.Y != 0) scroll.ScrollToEnd(); };
        return grid;
    }

    private Control HistoryMode()
    {
        var stack = new StackPanel { Spacing = 10, Margin = new Thickness(2, 10) };
        var clear = new Button { Content = "Διαγραφή όλου του ιστορικού" };
        clear.Click += (_, _) => RunUi(ClearAssistantHistory);
        stack.Children.Add(new TextBlock { Text = "Ιστορικό συνομιλιών", FontWeight = FontWeight.SemiBold, FontSize = 17 });
        stack.Children.Add(clear);
        foreach (var conversation in _state.Conversations.OrderByDescending(x => x.UpdatedAt).ToArray())
        {
            var open = new Button { Content = "Άνοιγμα" };
            var delete = Controls.Ui.Button("Διαγραφή συνομιλίας", () => DeleteConversation(conversation.Id));
            delete.Content = Controls.NativeSymbols.Icon("trash", 17, new SolidColorBrush(Color.Parse("#367DF2"))); delete.Padding = new Thickness(6);
            open.Click += (_, _) => RunUi(() => OpenConversation(conversation.Id));
            var heading = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto,Auto"), ColumnSpacing = 8 };
            heading.Children.Add(new TextBlock { Text = conversation.Title, FontWeight = FontWeight.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis, VerticalAlignment = VerticalAlignment.Center });
            Grid.SetColumn(open, 1); heading.Children.Add(open); Grid.SetColumn(delete, 2); heading.Children.Add(delete);
            var preview = conversation.Messages.LastOrDefault()?.Content ?? "";
            if (preview.Length > 160) preview = preview[..160] + "…";
            stack.Children.Add(new Border { Classes = { "card" }, Padding = new Thickness(12), Child = new StackPanel { Spacing = 7, Children = {
                heading, Controls.Ui.Secondary(preview), Controls.Ui.Secondary($"{conversation.Messages.Count} μηνύματα"),
                new TextBlock { Text = conversation.UpdatedAt.ToString("g"), FontSize = 12, Classes = { "secondary" } }
            } } });
        }
        if (_state.Conversations.Count == 0)
            stack.Children.Add(new TextBlock { Text = "Δεν υπάρχει αποθηκευμένη συνομιλία ακόμη.", Classes = { "secondary" } });
        return new ScrollViewer { Content = stack, VerticalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto };
    }

    private Control CodexMode() => new ScrollViewer { Content = new StackPanel { Spacing = 18, Margin = new Thickness(18), Children = {
        new TextBlock { Text = "OpenAI / Codex", FontSize = 20, FontWeight = FontWeight.SemiBold }, new Pages.CodexSettingsControl(_services) } } };

    private Control TelegramMode()
    {
        var stack = new StackPanel { Spacing = 10, Margin = new Thickness(2, 10) };
        var toggle = new Button { Content = _telegram.IsRunning ? "Διακοπή relay" : "Εκκίνηση relay" };
        var test = new Button { Content = "Έλεγχος σύνδεσης" };
        var restart = new Button { Content = "Επανεκκίνηση" };
        var reset = new Button { Content = "Μηδενισμός offset" };
        var clear = new Button { Content = "Καθαρισμός Telegram ιστορικού" };
        toggle.Click += (_, _) => RunUi(ToggleTelegram);
        test.Click += (_, _) => RunUi(TestTelegramConnection);
        restart.Click += (_, _) => RunUi(async () => { _telegram.Stop(); await StartTelegramIfEnabled(); });
        reset.Click += (_, _) => { _telegram.ResetOffset(); PostStatus("Το Telegram offset μηδενίστηκε."); };
        clear.Click += (_, _) => RunUi(ClearTelegramHistory);
        stack.Children.Add(new Expander { Header = "Διαχείριση σύνδεσης Telegram", Content = new StackPanel { Spacing = 8, Children = {
            Controls.Ui.Secondary(_telegram.IsRunning ? "Ενεργό για το επιτρεπόμενο chat." : "Ανενεργό."), Controls.NativeLayout.Row(toggle, test, restart, reset, clear)
        } } });
        var conversations = _telegram.Conversations().OrderByDescending(x => x.UpdatedAt).ToArray();
        foreach (var conversation in conversations)
            stack.Children.Add(TelegramConversationCard(conversation));
        if (conversations.Length == 0)
            stack.Children.Add(new Border { MinHeight = 260, Child = Controls.NativeLayout.Empty("Δεν υπάρχουν Telegram μηνύματα", "Οι συνομιλίες που έρχονται από το Telegram θα αποθηκεύονται εδώ.", "telegram") });
        return new ScrollViewer { Content = stack, VerticalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Auto };
    }

    private Control TelegramConversationCard(TelegramConversationRecord conversation)
    {
        var open = new Button { Content = "Άνοιγμα στο Live" };
        var detail = new Button { Content = _selectedTelegramConversationId == conversation.Id ? "Απόκρυψη" : "Προβολή" };
        var delete = new Button { Content = "Διαγραφή" };
        open.Click += (_, _) => RunUi(() => OpenTelegramConversation(conversation.Id));
        detail.Click += (_, _) => { _selectedTelegramConversationId = _selectedTelegramConversationId == conversation.Id ? null : conversation.Id; RenderMode(); };
        delete.Click += (_, _) => RunUi(() => DeleteTelegramConversation(conversation.Id));
        var body = new StackPanel
        {
            Spacing = 7,
            Children =
            {
                new TextBlock { Text = conversation.Title, FontWeight = FontWeight.SemiBold, TextWrapping = TextWrapping.Wrap },
                new TextBlock { Text = $"{conversation.UpdatedAt:g} · {conversation.Messages.Count} μηνύματα", Classes = { "secondary" } },
                new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, Children = { detail, open, delete } }
            }
        };
        if (_selectedTelegramConversationId == conversation.Id)
        {
            foreach (var message in conversation.Messages.TakeLast(12))
            {
                var text = string.IsNullOrWhiteSpace(message.Text) ? "(χωρίς κείμενο)" : message.Text;
                body.Children.Add(new TextBlock { Text = (message.Role == "user" ? "Χρήστης: " : "Assistant: ") + text, TextWrapping = TextWrapping.Wrap });
                if (message.Attachments.Count > 0)
                    body.Children.Add(MessageAttachmentPreview(message.Attachments.Select(x => new AssistantAttachment { Path = x }).ToArray()));
            }
        }
        return new Border { Classes = { "card" }, Padding = new Thickness(10), Child = body };
    }

    private async Task OpenConversation(string id)
    {
        if (AssistantBusy())
            return;
        await SaveCurrentStateAsync();
        var selected = _state.Conversations.FirstOrDefault(x => x.Id == id);
        if (selected is null)
            return;
        _state.ActiveConversationId = selected.Id;
        _state.ActiveMessages = selected.Messages.Select(CloneMessage).ToList();
        _messages.Clear();
        foreach (var message in _state.ActiveMessages)
            _messages.Add(CloneMessage(message));
        SetAssistantMode("live");
        RenderMessages();
        await SaveCurrentStateAsync();
        PostStatus("Άνοιξε αποθηκευμένη συνομιλία.");
    }

    private async Task DeleteConversation(string id)
    {
        if (AssistantBusy())
            return;
        var selected = _state.Conversations.FirstOrDefault(x => x.Id == id);
        if (selected is null)
            return;
        if (!await _services.Dialogs.ConfirmAsync("Διαγραφή συνομιλίας", "Να διαγραφεί αυτή η συνομιλία από το ιστορικό assistant;"))
            return;
        _state.Conversations.Remove(selected);
        if (_state.ActiveConversationId == id)
        {
            _state.ActiveConversationId = "";
            _messages.Clear();
            _messages.Add(new AssistantMessage { Role = "assistant", Content = "" });
        }
        RenderMessages();
        RenderMode();
        await SaveCurrentStateAsync();
        PostStatus("Διαγράφηκε η συνομιλία.");
    }

    private async Task ClearAssistantHistory()
    {
        if (AssistantBusy())
            return;
        if (!await _services.Dialogs.ConfirmAsync("Καθαρισμός ιστορικού", "Να διαγραφούν όλες οι αποθηκευμένες συνομιλίες assistant;"))
            return;
        _state.Conversations.Clear();
        _state.ActiveConversationId = "";
        _messages.Clear();
        _messages.Add(new AssistantMessage { Role = "assistant", Content = "" });
        RenderMessages();
        RenderMode();
        await SaveCurrentStateAsync();
        PostStatus("Καθαρίστηκε το ιστορικό assistant.");
    }

    private async Task OpenTelegramConversation(string id)
    {
        if (AssistantBusy())
            return;
        await SaveCurrentStateAsync();
        var selected = _telegram.Conversation(id);
        if (selected is null)
            return;
        _messages.Clear();
        foreach (var item in selected.Messages)
        {
            var message = new AssistantMessage { Role = item.Role, Content = item.Text, CreatedAt = item.CreatedAt };
            message.Attachments.AddRange(item.Attachments.Select(x => new AssistantAttachment { Path = x }));
            _messages.Add(message);
        }
        if (_messages.Count == 0)
            _messages.Add(new AssistantMessage { Role = "assistant", Content = "" });
        _state.ActiveConversationId = "telegram-" + selected.Id;
        SetAssistantMode("live");
        RenderMessages();
        await SaveCurrentStateAsync();
        PostStatus("Άνοιξε η Telegram συνομιλία στο Live.");
    }

    private async Task DeleteTelegramConversation(string id)
    {
        if (AssistantBusy())
            return;
        if (!await _services.Dialogs.ConfirmAsync("Διαγραφή Telegram ιστορικού", "Να διαγραφεί αυτή η Telegram συνομιλία από το τοπικό ιστορικό;"))
            return;
        _telegram.DeleteConversation(id);
        RenderMode();
        PostStatus("Διαγράφηκε η Telegram συνομιλία.");
    }

    private async Task ClearTelegramHistory()
    {
        if (AssistantBusy())
            return;
        if (!await _services.Dialogs.ConfirmAsync("Καθαρισμός Telegram ιστορικού", "Να διαγραφούν όλες οι αποθηκευμένες Telegram συνομιλίες;"))
            return;
        _telegram.ClearConversations();
        _selectedTelegramConversationId = null;
        RenderMode();
        PostStatus("Καθαρίστηκε το Telegram ιστορικό.");
    }

    private async Task ExportDiagnosticsBundle()
    {
        var path = await _services.Dialogs.SaveFileAsync("Εξαγωγή diagnostics", "school-schedule-diagnostics.json", ["*.json"]);
        if (path is null)
        {
            PostStatus("Ακυρώθηκε η εξαγωγή diagnostics.");
            return;
        }
        await SchoolScheduleAI.Services.DiagnosticsBundle.ExportAsync(_services, path);
        PostStatus("Εξήχθη το diagnostics bundle.");
    }

    private Control ThinkingBubble() => new Border
    {
        HorizontalAlignment = HorizontalAlignment.Left,
        BorderBrush = new SolidColorBrush(Color.Parse("#55888888")),
        BorderThickness = new Thickness(1),
        CornerRadius = new CornerRadius(14),
        Padding = new Thickness(12),
        Child = new TextBlock { Text = "Σκέφτομαι…", FontStyle = FontStyle.Italic, Classes = { "secondary" } }
    };

    private Control MessageAttachmentPreview(IReadOnlyList<AssistantAttachment> attachments)
    {
        var row = new WrapPanel { HorizontalAlignment = HorizontalAlignment.Left };
        foreach (var attachment in attachments)
        {
            var extension = Path.GetExtension(attachment.Path).TrimStart('.').ToUpperInvariant();
            if (string.IsNullOrWhiteSpace(extension)) extension = "FILE";
            row.Children.Add(new Border
            {
                Classes = { "card" },
                Padding = new Thickness(7, 4),
                Margin = new Thickness(0, 0, 6, 6),
                Child = AttachmentChipContent(attachment, extension)
            });
        }
        return row;
    }

    private Control AttachmentChipContent(AssistantAttachment attachment, string extension)
    {
        var open = new Button { Content = "Άνοιγμα" };
        open.Click += (_, _) => OpenAttachment(attachment.Path);
        return new StackPanel
        {
            Orientation = Orientation.Horizontal,
            Spacing = 6,
            Children =
            {
                AttachmentPreviewIcon(attachment.Path),
                new TextBlock { Text = $"{attachment.Name} · {extension}", TextWrapping = TextWrapping.NoWrap, VerticalAlignment = VerticalAlignment.Center },
                open
            }
        };
    }

    private void OpenAttachment(string path)
    {
        try
        {
            if (!File.Exists(path))
            {
                PostStatus("Το συνημμένο δεν υπάρχει πλέον στον δίσκο.");
                return;
            }
            Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
        }
        catch (Exception ex)
        {
            PostStatus("Δεν άνοιξε το συνημμένο: " + ex.Message);
        }
    }

    private Control AttachmentPreviewIcon(string path)
    {
        if (IsImageAttachment(path) && File.Exists(path))
        {
            try
            {
                return new Image
                {
                    Source = new Avalonia.Media.Imaging.Bitmap(path),
                    Width = 38,
                    Height = 38,
                    Stretch = Stretch.UniformToFill
                };
            }
            catch { }
        }
        return new TextBlock { Text = IsImageAttachment(path) ? "🖼" : "📄", VerticalAlignment = VerticalAlignment.Center };
    }

    private static bool IsImageAttachment(string path) => Path.GetExtension(path).ToLowerInvariant() is ".png" or ".jpg" or ".jpeg" or ".webp" or ".gif" or ".heic" or ".heif" or ".tif" or ".tiff";

    private static string DisplayChoice(string value) => string.IsNullOrWhiteSpace(value) ? "προεπιλογή" : value;
}
