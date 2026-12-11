using System.Collections.ObjectModel;
using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using SchoolScheduleAI.Models;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Services.Assistant;
using SchoolScheduleAI.Views.Pages;
namespace SchoolScheduleAI.Views.Assistant;
public sealed partial class AssistantHost : UserControl, IDisposable
{
    private const double MinPanelWidth = 420;
    private const double MinPanelHeight = 420;
    private const double DefaultPanelWidth = 700;
    private const double DefaultPanelHeight = 760;
    private const string TelegramTokenKey = "assistant.telegram.bot_token";
    private readonly AppServices _services;
    private readonly AssistantHistoryStore _history;
    private readonly WindowsDictationService _dictation = new();
    private readonly TelegramBridge _telegram;
    private readonly AssistantAppControlRouter _appControl;
    private readonly ObservableCollection<AssistantMessage> _messages = [];
    private readonly ObservableCollection<AssistantAttachment> _attachments = [];
    private readonly Border _panel = new();
    private readonly StackPanel _messageList = new() { Spacing = 10 };
    private readonly StackPanel _attachmentList = new() { Orientation = Orientation.Horizontal, Spacing = 6 };
    private readonly ContentControl _body = new() { HorizontalContentAlignment = HorizontalAlignment.Stretch, VerticalContentAlignment = VerticalAlignment.Stretch };
    private readonly WrapPanel _headerActions = new() { HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly TextBox _composer = new() { AcceptsReturn = true, MinHeight = 74, TextWrapping = TextWrapping.Wrap, Watermark = "Γράψε στον assistant..." };
    private readonly TextBlock _status = new() { Classes = { "secondary" }, TextWrapping = TextWrapping.Wrap };
    private readonly Canvas _canvas = new();
    private readonly ComboBox _model = new() { Width = 150, PlaceholderText = "μοντέλο" };
    private readonly ComboBox _effort = new() { Width = 112, PlaceholderText = "σκέψη" };
    private readonly ComboBox _serviceTier = new() { Width = 112, PlaceholderText = "ταχύτητα" };
    private readonly List<CodexModelOption> _modelCatalog = [];
    private readonly SemaphoreSlim _saveGate = new(1, 1);
    private CancellationTokenSource? _telegramRestartDebounce;
    private string _telegramConfigSignature = "";
    private string _modelConfigSignature = "";
    private bool _updatingModelChoices;
    private AssistantHistoryState _state = AssistantHistoryState.Empty();
    private CancellationTokenSource? _sendCts;
    private string _mode = "live";
    private bool _thinking;
    private string? _selectedTelegramConversationId;
    private Point _pointerStart;
    private bool _dragging;
    private bool _resizing;
    private bool _initialized;
    private bool _initializing;
    private string _dictationPrefix = "";
    private double _panelLeft = 620;
    private double _panelTop = 90;
    private double _panelWidth = DefaultPanelWidth;
    private double _panelHeight = DefaultPanelHeight;
    public AssistantHost(AppServices services)
    {
        _services = services;
        _history = new AssistantHistoryStore(AppPaths.AssistantHistoryPath);
        _telegram = new TelegramBridge(services);
        _appControl = new AssistantAppControlRouter(services);
        _telegram.StatusChanged += (_, text) => PostStatus(text);
        _services.AssistantActionHandler = HandleExternalAssistantActionAsync;
        _dictation.TextRecognized += (_, text) => Dispatcher.UIThread.Post(() => _composer.Text = MergeDictationText(text));
        _dictation.StatusChanged += (_, text) => PostStatus(text);
        _services.Preferences.Changed += PreferencesChanged;
        _model.SelectionChanged += (_, _) => ModelSelectionChanged();
        _effort.SelectionChanged += (_, _) => { if (!_updatingModelChoices) _services.Preferences.Set("assistant.reasoning_effort", CurrentEffort()); };
        _serviceTier.SelectionChanged += (_, _) => { if (!_updatingModelChoices) _services.Preferences.Set("assistant.service_tier", CurrentServiceTier()); };
        IsVisible = false;
        HorizontalAlignment = HorizontalAlignment.Stretch;
        VerticalAlignment = VerticalAlignment.Stretch;
        Content = Build();
        SizeChanged += (_, _) => ClampAndPlacePanel(save: true);
        _composer.TextChanged += (_, _) => { SaveDraftSoon(); UpdateComposerState(); };
        AssistantComposerKeyboard.Attach(_composer, () => _ = SendCurrent());
    }
    public async Task InitializeAsync()
    {
        if (_initialized || _initializing)
            return;
        _initializing = true;
        try
        {
            var firstRun = !File.Exists(AppPaths.AssistantHistoryPath);
            _state = await _history.LoadStateAsync();
            if (firstRun)
            {
                var area = _services.Dialogs.Owner?.ClientSize ?? new Size(1040, 820);
                _state.Panel.Left = Math.Max(20, (area.Width - DefaultPanelWidth) / 2);
                _state.Panel.Top = Math.Max(20, (area.Height - DefaultPanelHeight) / 2);
            }
            ApplyState(_state);
            _telegramConfigSignature = TelegramConfigSignature();
            _modelConfigSignature = ModelConfigSignature();
            await StartTelegramIfEnabled();
            _initialized = true;
        }
        finally
        {
            _initializing = false;
        }
    }
    public void Open()
    {
        IsVisible = true;
        RunUi(InitializeAsync);
        ApplySavedModelChoices();
        _composer.Focus();
        RunUi(RefreshContext);
    }
    public void Toggle()
    {
        if (!IsVisible)
        {
            Open();
            return;
        }
        SaveDraftSoon();
        IsVisible = false;
    }
    private Control Build()
    {
        _canvas.Background = null;
        _panel.Width = _panelWidth;
        _panel.Height = _panelHeight;
        _headerActions.MaxWidth = Math.Max(MinPanelWidth - 36, _panelWidth - 36);
        _panel.Classes.Add("card");
        _panel.Bind(Border.BackgroundProperty, new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("AssistantSurfaceBrush"));
        _panel.Padding = new Thickness(16);
        _panel.CornerRadius = new CornerRadius(28);
        _panel.Bind(Border.BorderBrushProperty, new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("GlassBorderBrush"));
        _panel.BorderThickness = new Thickness(1);
        DragDrop.SetAllowDrop(_panel, true);
        _panel.AddHandler(DragDrop.DragOverEvent, PanelDragOver);
        _panel.AddHandler(DragDrop.DropEvent, PanelDrop);
        var content = new Grid { RowDefinitions = new RowDefinitions("Auto,*,Auto") };
        content.Children.Add(Row(Header(), 0));
        content.Children.Add(Row(_body, 1));
        content.Children.Add(Row(Composer(), 2));
        var surface = new Grid(); surface.Children.Add(content); AddResizeHandles(surface); _panel.Child = surface;
        _canvas.Children.Add(_panel);
        ClampAndPlacePanel(save: false);
        RenderMode();
        return _canvas;
    }
    private void RunUi(Func<Task> action) => _ = RunUiAsync(action);
    private async Task RunUiAsync(Func<Task> action)
    {
        try { await action(); }
        catch (Exception ex) { PostStatus(ex.Message); }
    }
    private void HeaderPointerPressed(object? sender, PointerPressedEventArgs e)
    {
        if (!e.GetCurrentPoint(_canvas).Properties.IsLeftButtonPressed)
            return;
        _dragging = true;
        _pointerStart = e.GetPosition(_canvas);
        e.Pointer.Capture((IInputElement?)sender);
    }
    private void HeaderPointerMoved(object? sender, PointerEventArgs e)
    {
        if (!_dragging)
            return;
        var point = e.GetPosition(_canvas);
        _panelLeft += point.X - _pointerStart.X;
        _panelTop += point.Y - _pointerStart.Y;
        _pointerStart = point;
        ClampAndPlacePanel(save: false);
    }
    private void ResizePointerPressed(object? sender, PointerPressedEventArgs e)
    {
        if (!e.GetCurrentPoint(_canvas).Properties.IsLeftButtonPressed)
            return;
        _resizing = true;
        _resizeCorner = (sender as Control)?.Tag?.ToString() ?? "br";
        _pointerStart = e.GetPosition(_canvas);
        e.Pointer.Capture((IInputElement?)sender);
    }
    private void ResizePointerMoved(object? sender, PointerEventArgs e)
    {
        if (!_resizing)
            return;
        var point = e.GetPosition(_canvas);
        var dx = point.X - _pointerStart.X; var dy = point.Y - _pointerStart.Y;
        var previousWidth = _panelWidth; var previousHeight = _panelHeight;
        var left = _resizeCorner.Contains('l'); var top = _resizeCorner.Contains('t');
        _panelWidth = Math.Clamp(_panelWidth + (left ? -dx : dx), Math.Min(MinPanelWidth, Bounds.Width - 40), Math.Max(200, Bounds.Width - 40));
        _panelHeight = Math.Clamp(_panelHeight + (top ? -dy : dy), Math.Min(MinPanelHeight, Bounds.Height - 40), Math.Max(200, Bounds.Height - 40));
        if (left) _panelLeft -= _panelWidth - previousWidth;
        if (top) _panelTop -= _panelHeight - previousHeight;
        _pointerStart = point;
        ClampAndPlacePanel(save: false);
    }
    private void OnPointerReleased(object? sender, PointerReleasedEventArgs e)
    {
        if (!_dragging && !_resizing)
            return;
        _dragging = false;
        _resizing = false;
        e.Pointer.Capture(null);
        ClampAndPlacePanel(save: true);
    }
    private void ApplyState(AssistantHistoryState state)
    {
        _messages.Clear();
        foreach (var item in state.ActiveMessages)
            _messages.Add(item);
        _attachments.Clear();
        foreach (var attachment in state.DraftAttachments)
            if (File.Exists(attachment.Path))
                _attachments.Add(attachment);
        _composer.Text = state.DraftText;
        ApplyPanelState(state.Panel);
        RenderMessages();
        RenderAttachments();
        RenderModelDefaults();
        PostStatus("Έτοιμο. Enter ή Ctrl+Enter για αποστολή, Shift+Enter για νέα γραμμή.");
    }
    private void ApplyPanelState(AssistantPanelState panel)
    {
        _panelLeft = panel.Left <= 0 ? 620 : panel.Left;
        _panelTop = panel.Top <= 0 ? 90 : panel.Top;
        _panelWidth = panel.Width <= 0 ? DefaultPanelWidth : panel.Width;
        _panelHeight = panel.Height <= 0 ? DefaultPanelHeight : panel.Height;
        ClampAndPlacePanel(save: false);
    }
    private async Task NewChat()
    {
        if (AssistantBusy())
            return;
        await SaveCurrentStateAsync();
        _messages.Clear();
        _messages.Add(new AssistantMessage { Role = "assistant", Content = "" });
        _attachments.Clear();
        _composer.Text = "";
        _state.ActiveConversationId = "";
        _state.ActiveMessages = _messages.ToList();
        _state.DraftText = "";
        _state.DraftAttachments.Clear();
        RenderMessages();
        RenderAttachments();
        SetAssistantMode("live");
        await SaveCurrentStateAsync();
        PostStatus("Νέα συνομιλία.");
    }
    private async Task ShowHistoryChooser()
    {
        if (AssistantBusy())
            return;
        await SaveCurrentStateAsync();
        if (_state.Conversations.Count == 0)
        {
            await _services.Dialogs.InfoAsync("Ιστορικό", "Δεν υπάρχει αποθηκευμένη συνομιλία ακόμη.");
            return;
        }
        var ordered = _state.Conversations.OrderByDescending(x => x.UpdatedAt).ToArray();
        var lines = ordered.Select((x, i) => $"{i + 1}. {x.Title} · {x.UpdatedAt:g}");
        var answer = await _services.Dialogs.PromptAsync("Ιστορικό συνομιλιών", "Γράψε τον αριθμό συνομιλίας που θέλεις να ανοίξεις:\n\n" + string.Join("\n", lines));
        if (!int.TryParse(answer, out var index) || index < 1 || index > ordered.Length)
            return;
        var selected = ordered[index - 1];
        _state.ActiveConversationId = selected.Id;
        _state.ActiveMessages = selected.Messages.ToList();
        _messages.Clear();
        foreach (var message in selected.Messages)
            _messages.Add(message);
        RenderMessages();
        await SaveCurrentStateAsync();
        PostStatus("Άνοιξε αποθηκευμένη συνομιλία.");
    }
    private async Task AttachFiles()
    {
        var files = await _services.Dialogs.OpenFilesAsync("Επισύναψη αρχείων", ["*.pdf", "*.docx", "*.doc", "*.rtf", "*.odt", "*.ppt", "*.pptx", "*.xlsx", "*.xls", "*.csv", "*.tsv", "*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif", "*.heic", "*.heif", "*.tif", "*.tiff", "*.txt", "*.text", "*.md", "*.htm", "*.html", "*.json", "*.xml"]);
        foreach (var file in files)
        {
            if (_attachments.All(x => !string.Equals(x.Path, file, StringComparison.OrdinalIgnoreCase)))
                _attachments.Add(new AssistantAttachment { Path = file });
        }
        RenderAttachments();
        SaveDraftSoon();
    }
    private void ToggleDictation()
    {
        try
        {
            if (_dictation.IsListening)
            {
                _dictation.Stop();
            }
            else
            {
                _composer.Focus();
                _dictationPrefix = _composer.Text ?? "";
                _dictation.Start();
            }
        }
        catch (Exception ex)
        {
            PostStatus(ex.Message);
        }
    }
    private async Task SendCurrent()
    {
        var prompt = (_composer.Text ?? "").Trim();
        if (prompt.Length == 0 && _attachments.Count == 0)
            return;
        if (prompt.Length > 0 && await TryHandleAssistantPanelPromptBeforeSend(prompt))
            return;
        if (_sendCts is not null)
            return;
        _sendCts = new CancellationTokenSource();
        if (prompt.Length == 0)
            prompt = "Ανάλυσε τα συνημμένα αρχεία.";
        var sentAttachments = _attachments.Select(CloneAttachment).ToList();
        var user = new AssistantMessage { Role = "user", Content = UserVisiblePrompt(prompt), CreatedAt = DateTimeOffset.Now };
        user.Attachments.AddRange(sentAttachments);
        _messages.Add(user);
        _composer.Text = "";
        _thinking = true;
        RenderMessages();
        void Progress(object? sender, JsonObject update) => PostStatus(update["message"]?.ToString() ?? update["stage"]?.ToString() ?? "Επεξεργάζομαι το αίτημα...");
        try
        {
            _services.Engine.Progress += Progress;
            await SaveCurrentStateAsync();
            PostStatus("Επεξεργάζομαι το αίτημα...");
            if (await TryHandleOwnedAssistantWorkflow(prompt, _sendCts.Token))
                return;
            var payload = BuildChatPayload(prompt);
            var result = await _services.Engine.CodexAsync("chat", payload, _sendCts.Token);
            var answer = MessageFromResult(result);
            _messages.Add(new AssistantMessage { Role = "assistant", Content = answer, CreatedAt = DateTimeOffset.Now });
            _attachments.Clear();
            RenderMessages();
            RenderAttachments();
            PostStatus(StatusFromResult(result, "Η απάντηση ολοκληρώθηκε."));
            if (string.Equals(result["saved"]?.ToString(), "True", StringComparison.OrdinalIgnoreCase) || string.Equals(result["saved"]?.ToString(), "true", StringComparison.OrdinalIgnoreCase))
                Dispatcher.UIThread.Post(_services.Refresh);
        }
        catch (OperationCanceledException)
        {
            _messages.Add(new AssistantMessage { Role = "assistant", Content = "Η απάντηση ακυρώθηκε.", CreatedAt = DateTimeOffset.Now });
            RenderMessages();
            PostStatus("Ακυρώθηκε.");
        }
        catch (Exception ex)
        {
            _messages.Add(new AssistantMessage { Role = "assistant", Content = "Παρουσιάστηκε πρόβλημα: " + ex.Message, CreatedAt = DateTimeOffset.Now });
            RenderMessages();
            PostStatus("Σφάλμα assistant.");
        }
        finally
        {
            _services.Engine.Progress -= Progress;
            _sendCts?.Dispose();
            _sendCts = null;
            _thinking = false;
            RenderMessages();
            await SaveCurrentStateAsync();
        }
    }
    private JsonObject BuildChatPayload(string prompt)
    {
        var conversation = new JsonArray(_messages
            .Where(x => !ReferenceEquals(x, _messages.LastOrDefault()) && (x.Role == "user" || x.Role == "assistant") && !string.IsNullOrWhiteSpace(x.Content))
            .TakeLast(14)
            .Select(x => (JsonNode?)new JsonObject { ["role"] = x.Role, ["content"] = x.Content })
            .ToArray());
        var attachments = new JsonArray(_attachments
            .Where(x => File.Exists(x.Path))
            .Select(x => (JsonNode?)new JsonObject { ["path"] = x.Path })
            .ToArray());
        var payload = new JsonObject
        {
            ["origin"] = "app",
            ["prompt"] = prompt,
            ["conversation"] = conversation,
            ["attachments"] = attachments,
            ["model"] = CurrentModel(),
            ["reasoning_effort"] = CurrentEffort(),
            ["service_tier"] = CurrentServiceTier(),
        };
        return payload;
    }
    private bool AssistantBusy()
    {
        if (_sendCts is null)
            return false;
        PostStatus("Περίμενε να ολοκληρωθεί ή ακύρωσε την τρέχουσα απάντηση πριν αλλάξεις συνομιλία.");
        return true;
    }

    private void Cancel()
    {
        _sendCts?.Cancel();
        if (_dictation.IsListening)
            _dictation.Stop();
    }
    private async Task CodexStatus() => PostStatus(StatusFromResult(await _services.Engine.CodexAsync("status", new JsonObject()), "Το Codex είναι διαθέσιμο."));
    private async Task CodexCommand(string command)
    {
        try
        {
            var result = await _services.Engine.CodexAsync(command, new JsonObject());
            var message = StatusFromResult(result, command == "login" ? "Η σύνδεση ολοκληρώθηκε." : "Η αποσύνδεση ολοκληρώθηκε.");
            _messages.Add(new AssistantMessage { Role = "assistant", Content = message, CreatedAt = DateTimeOffset.Now });
            RenderMessages();
            await SaveCurrentStateAsync();
            PostStatus(message);
        }
        catch (Exception ex)
        {
            PostStatus(ex.Message);
        }
    }
    private async Task LoadModels()
    {
        try
        {
            var result = await _services.Engine.CodexAsync("models", new JsonObject());
            var models = ExtractModels(result).ToArray();
            if (models.Length > 0)
            {
                _modelCatalog.Clear();
                _modelCatalog.AddRange(models);
                ApplyModelCatalogSelection();
                PostStatus($"Φορτώθηκαν {models.Length} διαθέσιμα μοντέλα.");
            }
            else
            {
                ApplySavedModelChoices();
                PostStatus(StatusFromResult(result, "Δεν βρέθηκε λίστα μοντέλων."));
            }
        }
        catch (Exception ex)
        {
            ApplySavedModelChoices();
            PostStatus(ex.Message);
        }
    }
    private async Task ToggleTelegram()
    {
        if (_telegram.IsRunning)
        {
            _telegram.Stop();
            _services.Preferences.Set("assistant.telegram_relay_enabled", false);
            return;
        }
        var token = _services.SecureStorage.Get(TelegramTokenKey) ?? "";
        if (string.IsNullOrWhiteSpace(token))
        {
            token = await _services.Dialogs.PromptAsync("Telegram", "Βάλε το bot token. Θα αποθηκευτεί με Windows DPAPI.", secret: true) ?? "";
            if (string.IsNullOrWhiteSpace(token))
                return;
            _services.SecureStorage.Set(TelegramTokenKey, token.Trim());
        }
        var chatId = _services.Preferences.Get("assistant.telegram_chat_id", "");
        if (string.IsNullOrWhiteSpace(chatId))
        {
            chatId = await _services.Dialogs.PromptAsync("Telegram", "Βάλε το μοναδικό chat id που επιτρέπεται να χειρίζεται τον assistant.") ?? "";
            if (string.IsNullOrWhiteSpace(chatId))
                return;
            _services.Preferences.Set("assistant.telegram_chat_id", chatId.Trim());
        }
        await _telegram.StartAsync(TelegramAssistantReply, token, chatId);
        _services.Preferences.Set("assistant.telegram_relay_enabled", true);
    }
    private async Task RestartTelegramFromPreferences()
    {
        if (!_initialized)
            return;
        if (!_services.Preferences.Get("assistant.telegram_relay_enabled", false))
        {
            if (_telegram.IsRunning)
                _telegram.Stop();
            return;
        }
        if (_telegram.IsRunning)
            _telegram.Stop();
        await StartTelegramIfEnabled();
    }
    private async Task StartTelegramIfEnabled()
    {
        if (!_services.Preferences.Get("assistant.telegram_relay_enabled", false))
            return;
        var token = _services.SecureStorage.Get(TelegramTokenKey) ?? "";
        var chatId = _services.Preferences.Get("assistant.telegram_chat_id", "");
        if (string.IsNullOrWhiteSpace(token) || string.IsNullOrWhiteSpace(chatId))
        {
            PostStatus("Το Telegram relay είναι ενεργό στις ρυθμίσεις, αλλά λείπει token ή chat id.");
            return;
        }
        await _telegram.StartAsync(TelegramAssistantReply, token, chatId);
    }
    private void RenderMessages()
    {
        UpdateComposerState();
        _messageList.Children.Clear();
        if (!_messages.Any(m => !string.IsNullOrWhiteSpace(m.Content) || m.Attachments.Count > 0))
            _messageList.Children.Add(Controls.NativeLayout.Empty("Assistant", "Γράψε μήνυμα για το σχολικό πρόγραμμα.", "assistant"));
        foreach (var message in _messages.Where(x => !string.IsNullOrWhiteSpace(x.Content) || x.Attachments.Count > 0))
            _messageList.Children.Add(Bubble(message));
        if (_services.Session["source_import_preview"] is JsonObject preview) _messageList.Children.Add(SourcePreviewCard(preview));
        if (_thinking)
            _messageList.Children.Add(ThinkingBubble());
        if (_mode == "live")
            RenderMode();
    }
    private Control Bubble(AssistantMessage message)
    {
        var smaller = new Button { Content = "A-", FontSize = 11, MinHeight = 24, Height = 24, Padding = new Thickness(6, 2) };
        var larger = new Button { Content = "A+", FontSize = 11, MinHeight = 24, Height = 24, Padding = new Thickness(6, 2) };
        var copy = new Button { Content = "Αντιγραφή", FontSize = 11, MinHeight = 24, Height = 24, Padding = new Thickness(6, 2) };
        var user = string.Equals(message.Role, "user", StringComparison.OrdinalIgnoreCase);
        var bubbleText = user ? message.Content : AssistantTextFormatter.NaturalReply(message.Content);
        var text = new TextBlock
        {
            Text = bubbleText,
            TextWrapping = TextWrapping.Wrap,
            FontSize = 16 * message.FontScale,
        };
        if (user)
            text.Foreground = Brushes.White;
        smaller.Click += (_, _) =>
        {
            message.FontScale = Math.Max(0.75, Math.Round(message.FontScale - 0.1, 2));
            text.FontSize = 16 * message.FontScale;
            SaveDraftSoon();
        };
        larger.Click += (_, _) =>
        {
            message.FontScale = Math.Min(1.8, Math.Round(message.FontScale + 0.1, 2));
            text.FontSize = 16 * message.FontScale;
            SaveDraftSoon();
        };
        copy.Click += async (_, _) =>
        {
            var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
            if (clipboard is not null)
            {
                await clipboard.SetTextAsync(user ? message.Content : bubbleText);
                PostStatus("Αντιγράφηκε το μήνυμα.");
            }
        };
        var content = new StackPanel { Spacing = 8 };
        if (!string.IsNullOrWhiteSpace(message.Content))
            content.Children.Add(text);
        if (message.Attachments.Count > 0)
            content.Children.Add(MessageAttachmentPreview(message.Attachments));
        content.Children.Add(new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6, HorizontalAlignment = HorizontalAlignment.Right, Children = { copy, smaller, larger } });
        return new Border
        {
            HorizontalAlignment = user ? HorizontalAlignment.Right : HorizontalAlignment.Left,
            MaxWidth = Math.Max(240, Math.Min(500, _panelWidth - 92)),
            Background = user ? new SolidColorBrush(Color.Parse("#367DF2")) : Brushes.Transparent,
            BorderBrush = user ? new SolidColorBrush(Color.Parse("#367DF2")) : new SolidColorBrush(Color.Parse("#55888888")),
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(22, 22, user ? 8 : 22, user ? 22 : 8),
            Padding = new Thickness(16, 12),
            Child = content
        };
    }
    private void RenderAttachments()
    {
        UpdateComposerState();
        _attachmentList.Children.Clear();
        foreach (var attachment in _attachments.ToArray())
        {
            var remove = new Button { Content = "×" };
            var copyPath = new Button { Content = "Αντιγραφή διαδρομής" };
            var chip = new Border
            {
                Classes = { "card" },
                Padding = new Thickness(8, 4),
                Child = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6, Children = { new TextBlock { Text = attachment.Name }, copyPath, remove } }
            };
            copyPath.Click += async (_, _) =>
            {
                var clipboard = TopLevel.GetTopLevel(this)?.Clipboard;
                if (clipboard is not null)
                {
                    await clipboard.SetTextAsync(attachment.Path);
                    PostStatus("Αντιγράφηκε η διαδρομή συνημμένου.");
                }
            };
            remove.Click += (_, _) => { _attachments.Remove(attachment); RenderAttachments(); SaveDraftSoon(); };
            _attachmentList.Children.Add(chip);
        }
    }
    private void ClampAndPlacePanel(bool save)
    {
        var canvasWidth = Bounds.Width > 0 ? Bounds.Width : 1240;
        var canvasHeight = Bounds.Height > 0 ? Bounds.Height : 820;
        var maxWidth = Math.Max(240, Math.Min(1100, canvasWidth - 40));
        var maxHeight = Math.Max(280, canvasHeight - 40);
        _panelWidth = Math.Clamp(_panelWidth, Math.Min(MinPanelWidth, maxWidth), maxWidth);
        _panelHeight = Math.Clamp(_panelHeight, Math.Min(MinPanelHeight, maxHeight), maxHeight);
        _panelLeft = Math.Clamp(_panelLeft, 20, Math.Max(20, canvasWidth - _panelWidth - 20));
        _panelTop = Math.Clamp(_panelTop, 20, Math.Max(20, canvasHeight - _panelHeight - 20));
        _panel.Width = _panelWidth;
        _panel.Height = _panelHeight;
        _headerActions.MaxWidth = Math.Max(MinPanelWidth - 36, _panelWidth - 36);
        Canvas.SetLeft(_panel, _panelLeft);
        Canvas.SetTop(_panel, _panelTop);
        if (save)
            SaveDraftSoon();
    }
    private void SaveDraftSoon()
    {
        if (!_initialized)
            return;
        _ = SaveCurrentStateAsync();
    }
    private async Task SaveCurrentStateAsync()
    {
        if (!_initialized)
            return;

        var activeMessages = _messages.Select(CloneMessage).ToList();
        _state = AssistantHistoryState.FromMessages(activeMessages, _state);
        _state.DraftText = _composer.Text ?? "";
        _state.DraftAttachments.Clear();
        _state.DraftAttachments.AddRange(_attachments.Select(CloneAttachment));
        _state.Panel = new AssistantPanelState
        {
            Left = _panelLeft,
            Top = _panelTop,
            Width = _panelWidth,
            Height = _panelHeight,
        };
        var snapshot = CloneHistoryState(_state);

        await _saveGate.WaitAsync();
        try
        {
            await _history.SaveStateAsync(snapshot);
        }
        catch (Exception ex)
        {
            PostStatus("Δεν αποθηκεύτηκε το ιστορικό assistant: " + ex.Message);
        }
        finally
        {
            _saveGate.Release();
        }
    }

    private static AssistantHistoryState CloneHistoryState(AssistantHistoryState source)
    {
        var clone = new AssistantHistoryState
        {
            ActiveConversationId = source.ActiveConversationId,
            ActiveMessages = source.ActiveMessages.Select(CloneMessage).ToList(),
            DraftText = source.DraftText,
            Panel = new AssistantPanelState
            {
                Left = source.Panel.Left,
                Top = source.Panel.Top,
                Width = source.Panel.Width,
                Height = source.Panel.Height,
            },
            UpdatedAt = source.UpdatedAt,
        };
        clone.DraftAttachments.AddRange(source.DraftAttachments.Select(CloneAttachment));
        foreach (var conversation in source.Conversations)
        {
            var copy = new AssistantConversation
            {
                Id = conversation.Id,
                Title = conversation.Title,
                CreatedAt = conversation.CreatedAt,
                UpdatedAt = conversation.UpdatedAt,
            };
            copy.Messages.AddRange(conversation.Messages.Select(CloneMessage));
            clone.Conversations.Add(copy);
        }
        return clone;
    }

    private static AssistantMessage CloneMessage(AssistantMessage message)
    {
        var clone = new AssistantMessage
        {
            Id = message.Id,
            Role = message.Role,
            Content = message.Content,
            CreatedAt = message.CreatedAt,
            FontScale = message.FontScale,
        };
        clone.Attachments.AddRange(message.Attachments.Select(CloneAttachment));
        return clone;
    }

    private static AssistantAttachment CloneAttachment(AssistantAttachment attachment) => new() { Path = attachment.Path };

    private string MergeDictationText(string recognized)
    {
        var prefix = _dictationPrefix.TrimEnd();
        var text = recognized.Trim();
        if (prefix.Length == 0)
            return text;
        if (text.Length == 0)
            return prefix;
        return prefix + " " + text;
    }

    private static string MessageFromResult(JsonObject result)
    {
        foreach (var key in new[] { "message", "response", "answer", "output" })
        {
            var value = result[key]?.ToString();
            if (!string.IsNullOrWhiteSpace(value))
                return value;
        }

        if (result["errors"] is JsonArray errors)
        {
            var text = string.Join("\n", errors.Select(x => x?.ToString()).Where(x => !string.IsNullOrWhiteSpace(x)));
            if (!string.IsNullOrWhiteSpace(text))
                return text;
        }

        if (string.Equals(result["status"]?.ToString(), "error", StringComparison.OrdinalIgnoreCase))
            return "Η ενέργεια απέτυχε χωρίς επιπλέον μήνυμα.";
        return "Ο assistant ολοκλήρωσε την ενέργεια χωρίς επιπλέον μήνυμα.";
    }

    private static string StatusFromResult(JsonObject result, string fallback)
    {
        var message = MessageFromResult(result);
        bool? authenticated = null;
        if (bool.TryParse(result["authenticated"]?.ToString(), out var authenticatedValue))
            authenticated = authenticatedValue;
        if (authenticated is not null)
            return authenticated == true ? message + " Συνδεδεμένο." : message + " Δεν υπάρχει ενεργή σύνδεση.";
        var status = result["status"]?.ToString();
        if (string.Equals(status, "error", StringComparison.OrdinalIgnoreCase))
            return message;
        return string.IsNullOrWhiteSpace(message) ? fallback : message;
    }

    private void PostStatus(string text) => Dispatcher.UIThread.Post(() => _status.Text = text);

    private static T Row<T>(T control, int row) where T : Control { Grid.SetRow(control, row); return control; }

    private static T At<T>(T control, int column) where T : Control { Grid.SetColumn(control, column); return control; }

    public void Dispose()
    {
        SaveDraftSoon();
        _sendCts?.Cancel();
        _sendCts?.Dispose();
        if (ReferenceEquals(_services.AssistantActionHandler?.Target, this))
            _services.AssistantActionHandler = null;
        _services.Preferences.Changed -= PreferencesChanged;
        _telegramRestartDebounce?.Cancel();
        _telegramRestartDebounce?.Dispose();
        _saveGate.Dispose();
        _dictation.Dispose();
        _telegram.Dispose();
    }
}
