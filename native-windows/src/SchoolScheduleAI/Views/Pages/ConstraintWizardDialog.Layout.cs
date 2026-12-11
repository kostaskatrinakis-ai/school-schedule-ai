using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using System.Text.Json.Nodes;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class ConstraintWizardDialog
{
    private readonly WrapPanel _footer = new() { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 14, 0, 0) };

    private Control BuildShell()
    {
        var layout = new Grid { Margin = new Thickness(24), RowDefinitions = new RowDefinitions("Auto,*,Auto") };
        var cancel = Ui.Button("Ακύρωση", () => { Close(); return Task.CompletedTask; });
        var header = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto"), Margin = new Thickness(0, 0, 0, 14) };
        header.Children.Add(new StackPanel { Spacing = 8, Children = { new TextBlock { Text = "Νέος περιορισμός", Classes = { "heading" } }, _stepText, _progress } });
        Grid.SetColumn(cancel, 1); header.Children.Add(cancel); layout.Children.Add(header);
        var scroll = new ScrollViewer { Content = _content }; Grid.SetRow(scroll, 1); layout.Children.Add(scroll);
        Grid.SetRow(_footer, 2); layout.Children.Add(_footer); DraftFooter();
        return layout;
    }

    private void DraftFooter()
    {
        _footer.Children.Clear();
        _footer.Children.Add(Ui.Button("Καθαρισμός", async () =>
        {
            if (_step > 0 && !await _services.Dialogs.ConfirmAsync("Υπάρχει προσχέδιο περιορισμού", "Να καθαριστούν οι επιλογές του νέου περιορισμού;")) return;
            ResetDraft();
        }));
        foreach (var button in new[] { _back, _next, _save }) { Ui.Detach(button); button.Margin = new Thickness(8, 0, 0, 8); _footer.Children.Add(button); }
    }

    private void ResetDraft()
    {
        _saved = false; _step = 0; _createSubject.IsChecked = _createRoom.IsChecked = false;
        _newSubjectName.Text = _newRoomName.Text = ""; RefreshChoices(); ResetScenarioDefaults(); DraftFooter(); Render();
    }

    private void ShowReceipt()
    {
        _content.Children.Clear();
        _content.Children.Add(new TextBlock { Text = "✓ Ο περιορισμός αποθηκεύτηκε.", FontSize = 18, Foreground = Avalonia.Media.Brushes.SeaGreen });
        _content.Children.Add(ReportView.Build(Preview(), school: _school()));
        _content.Children.Add(Ui.Secondary("Οι νέοι κανόνες θα χρησιμοποιηθούν στην επόμενη δημιουργία προγράμματος."));
        _footer.Children.Clear();
        _footer.Children.Add(Ui.Button("Δημιουργία άλλου περιορισμού", () => { ResetDraft(); return Task.CompletedTask; }));
        _footer.Children.Add(Ui.Button("Τέλος", () => { Close(); return Task.CompletedTask; }));
    }

    private static bool SameRule(JsonObject existing, JsonObject rule) => rule.All(pair => pair.Key == "id" || JsonNode.DeepEquals(existing[pair.Key], pair.Value));
}
