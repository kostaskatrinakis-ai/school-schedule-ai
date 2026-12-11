using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class SettingsPage
{
    private static Control CardContents(Control card)
    {
        if (card is Border { Child: StackPanel panel } && panel.Children.Count > 1) { var body = panel.Children[1]; panel.Children.Remove(body); return body; }
        return card;
    }
    private Control NativeAssistantCard() => Ui.Card("AI Assistant", new StackPanel { Spacing = 14, Children = {
        new Border { Classes = { "inset" }, Padding = new Thickness(12), CornerRadius = new CornerRadius(14), Child = new StackPanel { Spacing = 5, Children = { new TextBlock { Text = "Λειτουργία OpenAI", FontWeight = Avalonia.Media.FontWeight.SemiBold }, Ui.Secondary("Το chat χρησιμοποιεί OpenAI/Codex όταν υπάρχει ενεργή σύνδεση.") } } },
        Ui.Secondary("Η τοπική χρήση έχει δικαιώματα διαχειριστή για τις αλλαγές που ζητάς. Δεν χρειάζεται ξεχωριστή σύνδεση διαχειριστή."),
        new CodexSettingsControl(_services), new Separator(), NativeTelegramSettings(),
        Row(Ui.Button("Άνοιγμα Assistant", () => _services.RequestAssistantActionAsync("open")), Ui.Button("Αποθήκευση", SaveAssistantSettings)) } });

    private async Task SaveAssistantSettings()
    {
        var current = await _services.Store.LoadAsync();
        var settings = current["assistant_settings"] as JsonObject;
        if (settings is null) { settings = new(); current["assistant_settings"] = settings; }
        settings["provider"] = "codex_sdk_auth0";
        await _services.Store.SaveAsync(current); _services.Refresh(); await ShowText("Αποθηκεύτηκαν οι ρυθμίσεις του Assistant.");
    }
    private Control NativeTelegramSettings()
    {
        var enabled = new ToggleSwitch { Content = "Ενεργό", IsChecked = _services.Preferences.Get("assistant.telegram_relay_enabled", false) };
        var token = Ui.Box(_services.SecureStorage.Get(TelegramTokenKey) ?? ""); token.PasswordChar = '●'; token.MinWidth = 220;
        var chat = Ui.Box(_services.Preferences.Get("assistant.telegram_chat_id", "")); chat.MinWidth = 180;
        var status = Ui.Secondary("");
        void UpdateStatus() => status.Text = (enabled.IsChecked == true ? "Η σύνδεση Telegram είναι ενεργοποιημένη." : "Η σύνδεση Telegram είναι ανενεργή.") + "\nΠροορισμός: " + (string.IsNullOrWhiteSpace(chat.Text) ? "Δεν έχει οριστεί" : chat.Text);
        async Task Save()
        {
            var current = await _services.Store.LoadAsync(); var settings = current["assistant_settings"] as JsonObject;
            if (settings is null) { settings = new(); current["assistant_settings"] = settings; }
            settings["telegram_relay_enabled"] = enabled.IsChecked == true; settings["telegram_chat_id"] = chat.Text?.Trim() ?? "";
            settings["telegram_bot_token"] = ""; settings["telegram_last_update_id"] = _services.Preferences.Get("assistant.telegram_offset", 0L);
            await _services.Store.SaveAsync(current);
            if (string.IsNullOrWhiteSpace(token.Text)) _services.SecureStorage.Delete(TelegramTokenKey); else _services.SecureStorage.Set(TelegramTokenKey, token.Text.Trim());
            _services.Preferences.Set("assistant.telegram_chat_id", chat.Text?.Trim() ?? ""); _services.Preferences.Set("assistant.telegram_relay_enabled", enabled.IsChecked == true);
            _services.Refresh(); UpdateStatus(); status.Text += "\nΟι ρυθμίσεις αποθηκεύτηκαν.";
        }
        var test = Ui.Button("Δοκιμή", () => _services.RequestAssistantActionAsync("telegram-test"));
        var restart = Ui.Button("Επανεκκίνηση", () => _services.RequestAssistantActionAsync("telegram-restart"));
        var reset = Ui.Button("Reset offset", () => _services.RequestAssistantActionAsync("telegram-reset"));
        void Ready() { test.IsEnabled = restart.IsEnabled = !string.IsNullOrWhiteSpace(token.Text) && !string.IsNullOrWhiteSpace(chat.Text); reset.IsEnabled = enabled.IsChecked == true; }
        token.TextChanged += (_, _) => Ready(); chat.TextChanged += (_, _) => Ready();
        enabled.IsCheckedChanged += async (_, _) => { Ready(); try { await Save(); } catch (Exception ex) { status.Text = ex.Message; } }; Ready(); UpdateStatus();
        return new StackPanel { Spacing = 10, Children = { Row(new TextBlock { Text = "Telegram σύνδεση Assistant", FontWeight = Avalonia.Media.FontWeight.SemiBold }, enabled), Ui.Secondary("Τα μηνύματα του ρυθμισμένου Telegram chat περνούν στον ίδιο AI Assistant του app."), Row(Field("Telegram Bot Token", token), Field("Telegram Chat ID", chat)), status, Row(Ui.Button("Αποθήκευση Telegram", Save), test, restart, reset) } };
    }
    private Control NativeRuntimeCard() => Ui.Card("Τοπικός .NET runtime", new StackPanel { Spacing = 12, Children = {
        CardContents(RuntimeSettingsTools.Build(_services)), Ui.Secondary("Οι αλλαγές αποθηκεύονται με έλεγχο εγκυρότητας, αντίγραφο ασφαλείας και συγχρονισμό της SQLite."),
        new Expander { Header = "Μεταφορά και ανάκτηση δεδομένων", HorizontalAlignment = HorizontalAlignment.Stretch, Content = new StackPanel { Spacing = 14, Children = { TransferCard(), RecoveryCard(), LocalSystemCard() } } }, _output } });
}
