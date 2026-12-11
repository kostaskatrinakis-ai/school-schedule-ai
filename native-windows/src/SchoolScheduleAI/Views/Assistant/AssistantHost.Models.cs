using System.Text.Json.Nodes;
using Avalonia.Threading;

namespace SchoolScheduleAI.Views.Assistant;

public sealed partial class AssistantHost
{
    private void RenderModelDefaults() => ApplySavedModelChoices();

    private void PreferencesChanged(object? sender, EventArgs e)
    {
        Dispatcher.UIThread.Post(() =>
        {
            var modelSignature = ModelConfigSignature();
            if (modelSignature != _modelConfigSignature)
            {
                _modelConfigSignature = modelSignature;
                ApplySavedModelChoices();
            }

            DebounceTelegramConfigRestart();
        });
    }

    private void DebounceTelegramConfigRestart()
    {
        var signature = TelegramConfigSignature();
        if (signature == _telegramConfigSignature)
            return;

        _telegramConfigSignature = signature;
        _telegramRestartDebounce?.Cancel();
        var debounce = new CancellationTokenSource();
        _telegramRestartDebounce = debounce;
        _ = Task.Run(async () =>
        {
            try
            {
                await Task.Delay(600, debounce.Token);
                await Dispatcher.UIThread.InvokeAsync(RestartTelegramFromPreferences);
            }
            catch (OperationCanceledException) { }
            catch (Exception ex) { PostStatus(ex.Message); }
        });
    }

    private string ModelConfigSignature() =>
        _services.Preferences.Get("assistant.model", "") + "|" +
        _services.Preferences.Get("assistant.reasoning_effort", "") + "|" +
        _services.Preferences.Get("assistant.service_tier", "");

    private string TelegramConfigSignature()
    {
        var enabled = _services.Preferences.Get("assistant.telegram_relay_enabled", false);
        var chat = _services.Preferences.Get("assistant.telegram_chat_id", "");
        var token = _services.SecureStorage.Get(TelegramTokenKey) ?? "";
        var tokenHash = string.IsNullOrWhiteSpace(token)
            ? ""
            : Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(token)));
        return $"{enabled}|{chat.Trim()}|{tokenHash}";
    }

    private void ApplySavedModelChoices()
    {
        if (_modelCatalog.Count > 0)
        {
            ApplyModelCatalogSelection();
            return;
        }

        _updatingModelChoices = true;
        try
        {
            var savedModel = _services.Preferences.Get("assistant.model", "");
            _model.ItemsSource = string.IsNullOrWhiteSpace(savedModel) ? new[] { "" } : new[] { "", savedModel };
            _model.SelectedItem = savedModel;

            var savedEffort = _services.Preferences.Get("assistant.reasoning_effort", "");
            _effort.ItemsSource = string.IsNullOrWhiteSpace(savedEffort) ? new[] { "" } : new[] { "", savedEffort };
            _effort.SelectedItem = savedEffort;

            var savedTier = _services.Preferences.Get("assistant.service_tier", "");
            _serviceTier.ItemsSource = string.IsNullOrWhiteSpace(savedTier) ? new[] { "" } : new[] { "", savedTier };
            _serviceTier.SelectedItem = savedTier;
        }
        finally
        {
            _updatingModelChoices = false;
        }
    }

    private void ApplyModelCatalogSelection()
    {
        _updatingModelChoices = true;
        try
        {
            var savedModel = _services.Preferences.Get("assistant.model", "");
            var defaultModel = _modelCatalog.FirstOrDefault(x => x.IsDefault) ?? _modelCatalog.FirstOrDefault();
            var selected = _modelCatalog.FirstOrDefault(x => x.Id == savedModel || x.Model == savedModel)
                ?? defaultModel;
            var selectedValue = selected?.Id ?? "";
            _model.ItemsSource = new[] { "" }.Concat(_modelCatalog.Select(x => x.Id)).Distinct().ToArray();
            _model.SelectedItem = string.IsNullOrWhiteSpace(savedModel) && selected is null ? "" : selectedValue;
            UpdateEffortAndTierChoices(selected);
        }
        finally
        {
            _updatingModelChoices = false;
        }
    }

    private void ModelSelectionChanged()
    {
        if (_updatingModelChoices)
            return;

        var model = CurrentModel();
        _updatingModelChoices = true;
        try
        {
            UpdateEffortAndTierChoices(_modelCatalog.FirstOrDefault(x => x.Id == model || x.Model == model));
        }
        finally
        {
            _updatingModelChoices = false;
        }

        _services.Preferences.Set("assistant.model", model);
    }

    private void UpdateEffortAndTierChoices(CodexModelOption? selected)
    {
        var savedEffort = _services.Preferences.Get("assistant.reasoning_effort", "");
        IEnumerable<string> supportedEfforts = selected?.SupportedReasoningEfforts ?? Array.Empty<string>();
        var efforts = new[] { "", selected?.DefaultReasoningEffort ?? "" }
            .Concat(supportedEfforts)
            .Where(x => !string.IsNullOrWhiteSpace(x) || x == "")
            .Distinct()
            .ToArray();
        _effort.ItemsSource = efforts;
        _effort.SelectedItem = efforts.Contains(savedEffort) ? savedEffort : selected?.DefaultReasoningEffort ?? "";

        var savedTier = _services.Preferences.Get("assistant.service_tier", "");
        IEnumerable<string> supportedTiers = selected?.ServiceTiers.Select(x => x.Id) ?? Array.Empty<string>();
        var tiers = new[] { "", selected?.DefaultServiceTier ?? "" }
            .Concat(supportedTiers)
            .Where(x => !string.IsNullOrWhiteSpace(x) || x == "")
            .Distinct()
            .ToArray();
        _serviceTier.ItemsSource = tiers;
        _serviceTier.SelectedItem = tiers.Contains(savedTier) ? savedTier : selected?.DefaultServiceTier ?? "";
    }

    private string ModelWarningText()
    {
        if (_modelCatalog.Count == 0)
            return "";
        var model = CurrentModel();
        if (string.IsNullOrWhiteSpace(model))
            return "";
        var selected = _modelCatalog.FirstOrDefault(x => x.Id == model || x.Model == model);
        if (selected is null)
            return "Το αποθηκευμένο μοντέλο δεν υπάρχει στη σημερινή λίστα Codex. Πάτησε “Ανανέωση μοντέλων” ή άφησε το πεδίο κενό για την προεπιλογή.";

        var effort = CurrentEffort();
        if (!string.IsNullOrWhiteSpace(effort) && selected.SupportedReasoningEfforts.Count > 0 && !selected.SupportedReasoningEfforts.Contains(effort))
            return "Το επιλεγμένο reasoning effort δεν υποστηρίζεται από αυτό το μοντέλο.";

        var tier = CurrentServiceTier();
        if (!string.IsNullOrWhiteSpace(tier) && selected.ServiceTiers.Count > 0 && selected.ServiceTiers.All(x => x.Id != tier))
            return "Το επιλεγμένο service tier δεν υποστηρίζεται από αυτό το μοντέλο.";
        return "";
    }

    private string CurrentModel() => _model.SelectedItem?.ToString() ?? _services.Preferences.Get("assistant.model", "");

    private string CurrentEffort() => _effort.SelectedItem?.ToString() ?? _services.Preferences.Get("assistant.reasoning_effort", "");

    private string CurrentServiceTier() => _serviceTier.SelectedItem?.ToString() ?? _services.Preferences.Get("assistant.service_tier", "");

    private static IEnumerable<CodexModelOption> ExtractModels(JsonObject result)
    {
        var node = result["models"] ?? result["data"];
        if (node is not JsonArray array)
            yield break;

        foreach (var item in array.OfType<JsonObject>())
        {
            var id = item["id"]?.ToString() ?? item["model"]?.ToString() ?? "";
            if (string.IsNullOrWhiteSpace(id))
                continue;

            yield return new CodexModelOption(
                id,
                item["model"]?.ToString() ?? id,
                bool.TryParse(item["is_default"]?.ToString(), out var isDefault) && isDefault,
                ReadStringArray(item["supported_reasoning_efforts"]),
                item["default_reasoning_effort"]?.ToString() ?? "",
                ReadServiceTiers(item["service_tiers"]),
                item["default_service_tier"]?.ToString() ?? "");
        }
    }

    private static IReadOnlyList<string> ReadStringArray(JsonNode? node) => node is JsonArray array
        ? array.Select(x => x?.ToString() ?? "").Where(x => !string.IsNullOrWhiteSpace(x)).Distinct().ToArray()
        : [];

    private static IReadOnlyList<CodexServiceTierOption> ReadServiceTiers(JsonNode? node)
    {
        if (node is not JsonArray array)
            return [];

        return array.Select(item => item is JsonObject obj
                ? new CodexServiceTierOption(obj["id"]?.ToString() ?? "", obj["name"]?.ToString() ?? obj["id"]?.ToString() ?? "")
                : new CodexServiceTierOption(item?.ToString() ?? "", item?.ToString() ?? ""))
            .Where(x => !string.IsNullOrWhiteSpace(x.Id))
            .DistinctBy(x => x.Id)
            .ToArray();
    }
}

internal sealed record CodexModelOption(
    string Id,
    string Model,
    bool IsDefault,
    IReadOnlyList<string> SupportedReasoningEfforts,
    string DefaultReasoningEffort,
    IReadOnlyList<CodexServiceTierOption> ServiceTiers,
    string DefaultServiceTier);

internal sealed record CodexServiceTierOption(string Id, string Name);
