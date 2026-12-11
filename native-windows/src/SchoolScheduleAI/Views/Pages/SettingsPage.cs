using System.Text.Json;
using System.Text.Json.Nodes;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class SettingsPage : UserControl
{
    private const string TelegramTokenKey = "assistant.telegram.bot_token";
    private readonly AppServices _services;
    private readonly ContentControl _output = new();
    private JsonObject _school = new();
    private bool _built;

    public SettingsPage(AppServices services)
    {
        _services = services;
        _output.Content = Ui.Secondary("Εδώ θα εμφανίζονται τα αποτελέσματα των ενεργειών.");
        Content = Ui.Scroller(new StackPanel { Spacing = 14, Children = { new TextBlock { Text = "Ρυθμίσεις", Classes = { "heading" } }, Ui.Secondary("Φόρτωση ρυθμίσεων…") } });
        AttachedToVisualTree += async (_, _) => await ReloadViewAsync();
    }

    private async Task ReloadViewAsync()
    {
        try
        {
            _school = await _services.Store.LoadAsync();
            if (_built) return;
            _built = true;
            Ui.Detach(_output);
            Content = Ui.Scroller(new StackPanel
            {
                Spacing = 14,
                Children =
                {
                    NativeAssistantCard(), Ui.Card("Ενημερώσεις εφαρμογής", Ui.Secondary(RuntimeSettingsTools.UpdateStatus)),
                    Ui.Card("Κανόνες Solver", new StackPanel { Spacing = 12, Children = { ConstraintTools.SolverRulesEditor(_services, () => _school, message => _output.Content = Ui.Secondary(message)), FetConnectionTools.Build(_services) } }),
                    NativeRuntimeCard()
                }
            });
        }
        catch (Exception ex)
        {
            if (!_built) Content = Ui.Scroller(new StackPanel { Spacing = 14, Children = { new TextBlock { Text = "Ρυθμίσεις", Classes = { "heading" } }, Ui.Card("Δεν φορτώθηκαν τα δεδομένα", Ui.Secondary(ex.Message)) } });
            else _output.Content = Ui.Secondary(ex.Message);
        }
    }

    private async Task LoadAsync() => _school = await _services.Store.LoadAsync();
    private async Task RebuildViewAsync() { _built = false; await ReloadViewAsync(); }

    private Control AppearanceCard()
    {
        var theme = new ComboBox { ItemsSource = new[] { new EntityChoice("system", "Σύστημα"), new EntityChoice("light", "Φωτεινό"), new EntityChoice("dark", "Σκούρο") }, Width = 180 };
        Select(theme, _services.Preferences.Get("theme", "system"));
        theme.SelectionChanged += (_, _) => _services.Preferences.Set("theme", SelectedId(theme, "system"));
        var reduce = new CheckBox { Content = "Μείωση διαφάνειας / συμπαγές φόντο", IsChecked = _services.Preferences.Get("reduce_transparency", false) };
        reduce.IsCheckedChanged += (_, _) => _services.Preferences.Set("reduce_transparency", reduce.IsChecked == true);
        return Ui.Card("Εμφάνιση", new StackPanel { Spacing = 10, Children = { theme, reduce } });
    }

    private Control SchoolCard()
    {
        var name = Ui.Box();
        var type = new ComboBox { ItemsSource = new[] { new EntityChoice("gymnasium", "Γυμνάσιο"), new EntityChoice("gel", "ΓΕΛ"), new EntityChoice("epal", "ΕΠΑΛ"), new EntityChoice("other", "Άλλο") }, Width = 180 };
        var periods = Num(1, 12, 7);
        var director = new ComboBox { MinWidth = 220 };
        var deputy = new ComboBox { MinWidth = 220 };
        var days = new Dictionary<string, CheckBox>();
        var dayPanel = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var day in new[] { "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday" })
        {
            var check = new CheckBox { Content = ScheduleData.DayLabel(day), Tag = day, Margin = new Avalonia.Thickness(0, 0, 10, 4) };
            days[day] = check; dayPanel.Children.Add(check);
        }
        name.Text = S(_school, "school_name", "My School");
        Select(type, S(_school, "school_type", "gymnasium"));
        periods.Value = I(_school["schedule_frame"], "periods_per_day", 7);
        director.ItemsSource = ScheduleData.Choices(_school, "teachers", true); deputy.ItemsSource = ScheduleData.Choices(_school, "teachers", true);
        Select(director, S(_school, "director_teacher_id")); Select(deputy, S(_school, "deputy_teacher_id"));
        var active = ScheduleData.Days(_school).ToHashSet(); foreach (var pair in days) pair.Value.IsChecked = active.Contains(pair.Key);
        return Ui.Card("Σχολείο και ωρολόγιο πλαίσιο", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Αποθηκεύει τα βασικά στοιχεία του σχολείου, τις ημέρες λειτουργίας, τις ώρες ανά ημέρα και τους ρόλους διεύθυνσης."),
                Field("Όνομα σχολείου", name), Row(Field("Τύπος", type), Field("Ώρες ανά ημέρα", periods)), dayPanel,
                Row(Field("Διευθυντής", director), Field("Υποδιευθυντής", deputy)),
                Row(Ui.Button("Αποθήκευση στοιχείων σχολείου", async()=>
                {
                    var current = await _services.Store.LoadAsync();
                    current["school_name"] = name.Text ?? "My School";
                    current["school_type"] = SelectedId(type, "gymnasium");
                    current["director_teacher_id"] = director.SelectedItem is EntityChoice d ? NullIfBlank(d.Id) : null;
                    current["deputy_teacher_id"] = deputy.SelectedItem is EntityChoice dep ? NullIfBlank(dep.Id) : null;
                    current["schedule_frame"] = new JsonObject { ["days"] = new JsonArray(days.Where(x=>x.Value.IsChecked==true).Select(x=>JsonValue.Create(x.Key)).ToArray<JsonNode?>()), ["periods_per_day"] = (int)(periods.Value ?? 7) };
                    await _services.Store.SaveAsync(current); await ShowText("Αποθηκεύτηκαν τα στοιχεία σχολείου."); _services.Refresh(); await LoadAsync();
                }), Ui.Button("Φόρτωση προεπιλογών τύπου σχολείου", async()=> await Show(await _services.Engine.ControlAsync("seed-defaults", new JsonObject { ["school_type"] = SelectedId(type, "gymnasium") }))))
            }
        });
    }

    private Control SolverCard()
    {
        return Ui.Card("Solver / FET", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                ConstraintTools.SolverRulesEditor(_services, () => _school, message => _output.Content = Ui.Secondary(message)),
                FetConnectionTools.Build(_services),
                Row(Ui.Button("Εξαγωγή FET", ExportFetAsync), Ui.Button("Εισαγωγή FET", ImportFetAsync))
            }
        });
    }

    private Control LocalSystemCard()
    {
        return Ui.Card("Τοπικό σύστημα", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Έλεγχος λειτουργίας και συγχρονισμός της τοπικής βάσης δεδομένων."),
                Row(Ui.Button("Κατάσταση", async () => await Show(await _services.Engine.ControlAsync("status", new JsonObject()))), Ui.Button("Συγχρονισμός τοπικής βάσης", async () => await Show(await _services.Engine.ControlAsync("sync-app-database", new JsonObject()))))
            }
        });
    }

    private Control CodexCard()
    {
        var adminWrite = new CheckBox { Content = "Δικαίωμα αλλαγών από τον βοηθό", IsChecked = B(_school["assistant_settings"], "codex_admin_write", true) };
        var allowNetwork = new CheckBox { Content = "Να επιτρέπεται σύνδεση δικτύου", IsChecked = B(_school["assistant_settings"], "codex_allow_network", true) };
        return Ui.Card("Βοηθός AI / Codex", new StackPanel
        {
            Spacing = 10, Children =
            {
                Ui.Secondary("Οι επιλογές μοντέλου, σκέψης και ταχύτητας φορτώνονται από την ενεργή σύνδεση Codex στον βοηθό."),
                Row(Ui.Button("Άνοιγμα βοηθού", () => _services.RequestAssistantActionAsync("open")),
                    Ui.Button("Μοντέλα και επιλογές…", () => _services.RequestAssistantActionAsync("models"))),
                Row(Ui.Button("Κατάσταση σύνδεσης", async () => await Show(await _services.Engine.CodexAsync("status"))),
                    Ui.Button("Σύνδεση Codex", async () => await Show(await _services.Engine.CodexAsync("login"))),
                    Ui.Button("Αποσύνδεση", async () => await Show(await _services.Engine.CodexAsync("logout")))),
                adminWrite, allowNetwork,
                Ui.Button("Αποθήκευση ρυθμίσεων βοηθού", async () =>
                {
                    var current = await _services.Store.LoadAsync();
                    var settings = current["assistant_settings"] as JsonObject;
                    if (settings is null) { settings = new JsonObject(); current["assistant_settings"] = settings; }
                    settings["provider"] = "codex_sdk_auth0"; settings["codex_require_auth0"] = true;
                    settings["codex_admin_write"] = adminWrite.IsChecked == true; settings["codex_allow_network"] = allowNetwork.IsChecked == true;
                    await _services.Store.SaveAsync(current); await ShowText("Αποθηκεύτηκαν οι ρυθμίσεις του βοηθού."); _services.Refresh();
                })
            }
        });
    }

    private Control TelegramCard()
    {
        var enabled = new CheckBox { Content = "Ενεργή σύνδεση Telegram", IsChecked = _services.Preferences.Get("assistant.telegram_relay_enabled", false) };
        var token = Ui.Box(_services.SecureStorage.Get(TelegramTokenKey) ?? "");
        token.PasswordChar = '●';
        var chat = Ui.Box(_services.Preferences.Get("assistant.telegram_chat_id", ""));
        var offset = Num(0, int.MaxValue, (int)Math.Min(_services.Preferences.Get("assistant.telegram_offset", 0L), int.MaxValue));
        return Ui.Card("Σύνδεση Telegram", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Το bot token αποθηκεύεται με προστασία των Windows. Το chat id και η τελευταία ενημέρωση κρατιούνται στις προτιμήσεις του χρήστη."),
                enabled, Field("Bot token", token), Field("Chat id", chat), Field("Τελευταίο update id", offset),
                Ui.Button("Αποθήκευση Telegram", async()=>
                {
                    var current = await _services.Store.LoadAsync();
                    var settings = current["assistant_settings"] as JsonObject;
                    if (settings is null) { settings = new JsonObject(); current["assistant_settings"] = settings; }
                    settings["telegram_relay_enabled"] = enabled.IsChecked == true; settings["telegram_chat_id"] = chat.Text?.Trim() ?? ""; settings["telegram_bot_token"] = ""; settings["telegram_last_update_id"] = (int)(offset.Value ?? 0);
                    await _services.Store.SaveAsync(current);
                    if (string.IsNullOrWhiteSpace(token.Text)) _services.SecureStorage.Delete(TelegramTokenKey); else _services.SecureStorage.Set(TelegramTokenKey, token.Text.Trim());
                    _services.Preferences.Set("assistant.telegram_chat_id", chat.Text?.Trim() ?? "");
                    _services.Preferences.Set("assistant.telegram_relay_enabled", enabled.IsChecked == true);
                    _services.Preferences.Set("assistant.telegram_offset", (long)(offset.Value ?? 0));
                    await ShowText("Αποθηκεύτηκαν οι ρυθμίσεις Telegram με προστατευμένη αποθήκευση token."); _services.Refresh();
                }),
                Row(Ui.Button("Έλεγχος σύνδεσης", () => _services.RequestAssistantActionAsync("telegram-test")),
                    Ui.Button("Επανεκκίνηση σύνδεσης", () => _services.RequestAssistantActionAsync("telegram-restart")),
                    Ui.Button("Μηδενισμός θέσης ανάγνωσης", () => _services.RequestAssistantActionAsync("telegram-reset")))
            }
        });
    }

    private Control TransferCard()
    {
        var excelKinds = new[] { new EntityChoice("teachers", "Εκπαιδευτικοί"), new EntityChoice("subjects", "Μαθήματα"), new EntityChoice("sections", "Τμήματα"), new EntityChoice("rooms", "Αίθουσες"), new EntityChoice("assignments", "Αναθέσεις"), new EntityChoice("constraints", "Κανόνες"), new EntityChoice("schedule_full", "Πλήρες πρόγραμμα"), new EntityChoice("schedule_by_section", "Πρόγραμμα ανά τμήμα"), new EntityChoice("schedule_by_teacher", "Πρόγραμμα ανά εκπαιδευτικό"), new EntityChoice("schedule_by_day", "Πρόγραμμα ανά ημέρα"), new EntityChoice("schedule", "Πρόγραμμα"), new EntityChoice("duties", "Εφημερίες") };
        var reportTeacher = new ComboBox { ItemsSource = ScheduleData.Choices(_school, "teachers"), SelectedIndex = 0, MinWidth = 240 };
        return Ui.Card("Εισαγωγές / Εξαγωγές", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Ανταλλαγή δεδομένων με JSON, Excel, aSc XML, ημερολόγιο, HTML και αναφορές μέσα από τις ενέργειες της εφαρμογής."),
                Row(Ui.Button("Εξαγωγή JSON", ExportJsonAsync), Ui.Button("Εισαγωγή JSON", ImportJsonAsync)),
                Row(Ui.Button("Εξαγωγή aSc XML (UTF-8)", ExportAscAsync), Ui.Button("Εισαγωγή aSc XML…", async () => { await new AscImportDialog(_services).ShowAsync(); await RebuildViewAsync(); })),
                Ui.Secondary("Το aSc XML περιέχει το αποθηκευμένο βασικό πρόγραμμα και γράφεται αυτόματα σε UTF-8, χωρίς μετατροπή του αρχείου."),
                Row(Ui.Button("Εξαγωγή ημερολογίου", ExportIcsAsync), Ui.Button("Εξαγωγή δημόσιας HTML", ExportHtmlAsync)),
                Row(Ui.Button("Αναφορά περιορισμών", ExportConstraintReportAsync), reportTeacher, Ui.Button("Αναφορά εκπαιδευτικού", async()=>
                {
                    if (reportTeacher.SelectedItem is not EntityChoice teacher) return;
                    var schedule = await _services.Engine.ControlAsync("schedule-report", new JsonObject());
                    if (schedule["report"] is JsonObject report) await TeacherEvidenceDialog.ShowAsync(_services, _school, teacher.Id, report);
                    else await Show(schedule);
                }))
            }
        }, ExcelActionsMenu.CreateCatalog(excelKinds, ExportExcelAsync, ImportExcelAsync));
    }

    private Control RecoveryCard()
    {
        var backup = Ui.Box(); var revision = Ui.Box();
        return Ui.Card("Ανάκτηση δεδομένων", new StackPanel
        {
            Spacing = 10,
            Children =
            {
                Ui.Secondary("Εμφανίζει το τελευταίο επιβεβαιωμένο αντίγραφο ασφαλείας και κάνει επαναφορά μόνο όταν ταιριάζει η αναμενόμενη έκδοση."),
                Row(Ui.Button("Κατάσταση ανάκτησης", async()=>
                {
                    var result = await _services.Engine.ControlAsync("school-recovery-status", new JsonObject());
                    backup.Text = result["backup"]?.ToString() ?? result["extra"]?["backup"]?.ToString() ?? "";
                    revision.Text = result["expected_revision"]?.ToString() ?? result["extra"]?["expected_revision"]?.ToString() ?? "";
                    await Show(result);
                }), Ui.Button("Επαναφορά αντιγράφου", async()=>
                {
                    if (!await _services.Dialogs.ConfirmAsync("Επαναφορά backup", "Να γίνει επαναφορά του επιλεγμένου backup;")) return;
                    await Show(await _services.Engine.ControlAsync("restore-school-backup", new JsonObject { ["backup"] = backup.Text ?? "", ["expected_revision"] = revision.Text ?? "" }));
                    _services.Refresh();
                })),
                Field("Αντίγραφο ασφαλείας", backup), Field("Αναμενόμενη έκδοση", revision)
            }
        });
    }


    private async Task ExportConstraintReportAsync()
    {
        var path = await _services.Dialogs.SaveFileAsync("Αναφορά περιορισμών", "constraints-report.xlsx", ["*.xlsx"]); if (path is null) return;
        var rows = new JsonArray();
        foreach (var c in (_school["constraints"] as JsonArray ?? []).OfType<JsonObject>())
        {
            var scope = S(c, "scope"); var type = S(c, "constraint_type");
            rows.Add(new JsonObject
            {
                ["title"] = type.Replace('_', ' '),
                ["target"] = TargetText(c),
                ["description"] = ConstraintDescription(c),
                ["source"] = "Αποθηκευμένοι κανόνες",
                ["status"] = B(c, "is_enabled", true) ? "Ενεργός" : "Ανενεργός",
                ["strictness"] = B(c, "is_hard", true) ? "Υποχρεωτικός" : "Προτίμηση",
                ["weight"] = B(c, "is_hard", true) ? "—" : S(c, "weight", "10")
            });
        }
        await Show(await _services.Engine.ControlAsync("export-constraints-report", new JsonObject { ["school_name"] = S(_school, "school_name", "Σχολείο"), ["scope"] = "Όλοι οι αποθηκευμένοι κανόνες", ["rows"] = rows, ["output_path"] = path }));
    }
    private async Task ExportExcelAsync(string kind) { var path = await _services.Dialogs.SaveFileAsync("Εξαγωγή Excel", kind + ".xlsx", ["*.xlsx"]); if (path is not null) await Show(await _services.Engine.ControlAsync("export-excel", new JsonObject { ["kind"] = kind, ["output_path"] = path })); }
    private async Task ImportExcelAsync(string kind) { var path = await _services.Dialogs.OpenFileAsync("Εισαγωγή Excel", ["*.xlsx", "*.xls"]); if (path is not null) await Show(await _services.Engine.ControlAsync("import-excel", new JsonObject { ["kind"] = kind, ["input_path"] = path })); }
    private async Task ExportJsonAsync()
    {
        var path = await _services.Dialogs.SaveFileAsync("Εξαγωγή JSON", "school_data.json", ["*.json"]); if (path is null) return;
        var school = await _services.Store.LoadAsync();
        school.Remove("_native_expected_revision");
        if (school["assistant_settings"] is JsonObject settings) settings["telegram_bot_token"] = "";
        await File.WriteAllTextAsync(path, school.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
        await ShowText("Εξήχθη αρχείο JSON χωρίς τοπική έκδοση ή μυστικά: " + path);
    }
    private async Task ImportJsonAsync()
    {
        var path = await _services.Dialogs.OpenFileAsync("Εισαγωγή JSON", ["*.json"]); if (path is null) return;
        if (!await _services.Dialogs.ConfirmAsync("Αντικατάσταση δεδομένων", "Η εισαγωγή JSON θα αντικαταστήσει τα τρέχοντα σχολικά δεδομένα. Να συνεχίσω;")) return;
        var imported = JsonNode.Parse(await File.ReadAllTextAsync(path))?.AsObject(); if (imported is null) return;
        var importedToken = "";
        var importedChatId = "";
        var importedRelayEnabled = false;
        var importedOffset = 0L;
        var hasImportedTelegramSettings = false;
        if (imported["assistant_settings"] is JsonObject importedSettings)
        {
            hasImportedTelegramSettings = true;
            importedToken = importedSettings["telegram_bot_token"]?.ToString() ?? "";
            importedChatId = importedSettings["telegram_chat_id"]?.ToString() ?? "";
            importedRelayEnabled = B(importedSettings, "telegram_relay_enabled");
            if (long.TryParse(importedSettings["telegram_last_update_id"]?.ToString(), out var parsedOffset)) importedOffset = parsedOffset;
            importedSettings["telegram_bot_token"] = "";
        }
        var current = await _services.Store.LoadAsync();
        imported["_native_expected_revision"] = current["_native_expected_revision"]?.DeepClone();
        await _services.Store.SaveAsync(imported);
        if (hasImportedTelegramSettings)
        {
            if (!string.IsNullOrWhiteSpace(importedToken)) _services.SecureStorage.Set(TelegramTokenKey, importedToken.Trim());
            _services.Preferences.Set("assistant.telegram_chat_id", importedChatId);
            _services.Preferences.Set("assistant.telegram_relay_enabled", importedRelayEnabled);
            _services.Preferences.Set("assistant.telegram_offset", importedOffset);
        }
        _services.Refresh();
        await RebuildViewAsync();
        await ShowText("Εισήχθη JSON και αντικαταστάθηκαν τα τρέχοντα δεδομένα: " + path);
    }
    private async Task ExportAscAsync() { var path = await _services.Dialogs.SaveFileAsync("Εξαγωγή aSc XML (UTF-8)", "asc_timetable.xml", ["*.xml"]); if (path is not null) await Show(await _services.Engine.ControlAsync("export-asc-xml", new JsonObject { ["path"] = path, ["format"] = "timetable" })); }
    private Task ExportIcsAsync() => new ScheduleExportDialog(_services, _school, "all", null, "ics").ShowAsync();
    private async Task ExportHtmlAsync() { var path = await _services.Dialogs.SaveFileAsync("Εξαγωγή HTML", "schedule.html", ["*.html"]); if (path is not null) await Show(await _services.Engine.ControlAsync("export-public-html", new JsonObject { ["output_path"] = path })); }
    private async Task ExportFetAsync() { var path = await _services.Dialogs.SaveFileAsync("Εξαγωγή FET", "school.fet", ["*.fet"]); if (path is not null) await Show(await _services.Engine.ControlAsync("export-fet", new JsonObject { ["path"] = path })); }
    private async Task ImportFetAsync() { var path = await _services.Dialogs.OpenFileAsync("Εισαγωγή FET", ["*.fet"]); if (path is not null) await Show(await _services.Engine.ControlAsync("import-fet", new JsonObject { ["path"] = path })); }

    private async Task Show(JsonObject result) { _output.Content = ReportView.Build(result); await LoadAsync(); _services.Refresh(); await Task.CompletedTask; }
    private Task ShowText(string text) { _output.Content = Ui.Secondary(text); return Task.CompletedTask; }
    private static NumericUpDown Num(int min, int max, int value) => new() { Minimum = min, Maximum = max, Value = value, Width = 120 };
    private static WrapPanel Row(params Control[] controls)
    {
        var row = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var c in controls) { Ui.Detach(c); c.Margin = new Avalonia.Thickness(0, 0, 10, 8); row.Children.Add(c); }
        return row;
    }
    private static StackPanel Field(string label, Control input) { Ui.Detach(input); Avalonia.Automation.AutomationProperties.SetName(input,label); return new() { Spacing = 4, Children = { new TextBlock { Text = label }, input } }; }


    private static string TargetText(JsonObject c)
    {
        foreach (var key in new[] { "teacher_id", "subject_id", "section_id", "room_id" }) if (!string.IsNullOrWhiteSpace(S(c, key))) return S(c, key);
        var subjects = c["subject_ids"] is JsonArray s ? string.Join(", ", s.Select(x=>x?.ToString())) : "";
        var sections = c["section_ids"] is JsonArray sec ? string.Join(", ", sec.Select(x=>x?.ToString())) : "";
        return string.Join(" · ", new[] { subjects, sections }.Where(x=>!string.IsNullOrWhiteSpace(x))).Trim() is { Length: > 0 } value ? value : "Όλο το σχολείο";
    }
    private static string ConstraintDescription(JsonObject c)
    {
        var parts = new List<string> { S(c, "constraint_type") };
        if (!string.IsNullOrWhiteSpace(S(c, "day"))) parts.Add(S(c, "day"));
        if (!string.IsNullOrWhiteSpace(S(c, "period"))) parts.Add(S(c, "period") + "η ώρα");
        if (c["periods"] is JsonArray periods && periods.Count > 0) parts.Add("Ώρες: " + string.Join(", ", periods.Select(x=>x?.ToString())));
        return string.Join(" · ", parts.Where(x=>!string.IsNullOrWhiteSpace(x)));
    }

    private static string ReportText(JsonObject result)
    {
        var lines = new List<string>();
        foreach (var key in new[] { "message", "applied", "warnings", "errors" })
        {
            if (result[key] is JsonArray array) lines.AddRange(array.Select(x => "• " + (x?.ToString() ?? "")));
            else if (result[key] is JsonValue value && !string.IsNullOrWhiteSpace(value.ToString())) lines.Add("• " + value);
        }
        if (result["extra"] is JsonObject extra)
            foreach (var pair in extra) if (pair.Value is JsonValue v) lines.Add($"{pair.Key}: {v}");
        return lines.Count == 0 ? "Η ενέργεια ολοκληρώθηκε." : string.Join("\n", lines.Where(x => !string.IsNullOrWhiteSpace(x)));
    }
    private static string S(JsonNode? node, string key, string fallback = "") => node?[key]?.ToString() ?? fallback;
    private static int I(JsonNode? node, string key, int fallback = 0) => int.TryParse(S(node, key), out var value) ? value : fallback;
    private static bool B(JsonNode? node, string key, bool fallback = false) => bool.TryParse(S(node, key), out var value) ? value : fallback;
    private static string? NullIfBlank(string value) => string.IsNullOrWhiteSpace(value) ? null : value;
    private static string SelectedId(ComboBox combo, string fallback) => combo.SelectedItem is EntityChoice choice ? choice.Id : combo.SelectedItem?.ToString() ?? fallback;
    private static void Select(ComboBox combo, string id) { foreach (var item in combo.ItemsSource?.Cast<object>() ?? []) if (item is EntityChoice c && c.Id == id) { combo.SelectedItem = item; return; } combo.SelectedIndex = 0; }
}
