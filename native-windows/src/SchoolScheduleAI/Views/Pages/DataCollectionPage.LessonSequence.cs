using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Threading;
using Avalonia.VisualTree;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class DataCollectionPage
{
    private Control BuildLessonSequenceShortcut()
    {
        var create = Ui.Button("+ Μαθήματα στη σειρά", async () =>
        {
            if (_recordDraftDirty?.Invoke() == true && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθεί η τρέχουσα φόρμα;")) return;
            _constraintEditor.Content = BuildLessonSequenceForm();
        });
        AutomationProperties.SetAutomationId(create, "new-lesson-sequence");
        return Ui.Card("Μαθήματα στη σειρά", new StackPanel { Spacing = 10, Children = {
            Ui.Secondary("Για ένα τμήμα, επίλεξε δύο ή περισσότερα μαθήματα το ένα μετά το άλλο, χωρίς ενδιάμεσο κενό. Π.χ. Γαλλικά → Τεχνολογία → Οικιακή Οικονομία."), create
        } }, collapsible: true);
    }

    private Control BuildLessonSequenceForm(JsonObject? existing = null)
    {
        var editor = new LessonSequenceEditor(_school, existing);
        var initial = editor.Read();
        _constraintDraftRead = editor.Read;
        _recordDraftDirty = () => !JsonNode.DeepEquals(initial, editor.Read());
        var error = Ui.Secondary("");
        AutomationProperties.SetAutomationId(error, "sequence-save-status");
        var saving = false;
        var save = Ui.Button(existing is null ? "Αποθήκευση περιορισμού" : "Αποθήκευση αλλαγών", async () =>
        {
            if (saving) return;
            error.Text = "";
            try
            {
                var rule = editor.Read();
                LessonSequenceData.Validate(_school, rule);
                if (_hasAvailabilityChanges && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένο πλέγμα", "Η αποθήκευση του κανόνα θα ανανεώσει τη σελίδα. Να απορριφθούν οι αλλαγές του πλέγματος;")) return;
                saving = true; IsEnabled = false;
                var current = await _services.Store.LoadAsync();
                LessonSequenceData.Validate(current, rule);
                var rules = current["constraints"] as JsonArray ?? [];
                if (rules.OfType<JsonObject>().Any(other => Text(other["id"]) != Text(rule["id"]) && LessonSequenceData.SameRule(other, rule)))
                    throw new InvalidOperationException("Αυτή η σειρά μαθημάτων έχει ήδη αποθηκευτεί. Βρες την στους «Περιορισμούς και προτιμήσεις» για να την αλλάξεις.");
                if (existing is not null)
                    EnsureNativeSaved(await _services.Engine.ControlAsync("edit-record", new() { ["kind"] = "constraints", ["original"] = existing.DeepClone(), ["changes"] = LessonSequenceData.EditableChanges(rule) }));
                else { rules.Add(rule); current["constraints"] = rules; await _services.Store.SaveAsync(current); }
                _recordDraftDirty = null; _constraintDraftRead = null; _constraintEditor.Content = null;
                _services.Refresh(); await LoadAsync();
                _status.Text = "Αποθηκεύτηκε: " + LessonSequenceData.Describe(_school, rule) + ". Θα εφαρμοστεί στην επόμενη δημιουργία προγράμματος.";
            }
            catch (Exception ex) { error.Text = ex.Message; }
            finally { saving = false; IsEnabled = true; }
        });
        AutomationProperties.SetAutomationId(save, "sequence-save");
        var cancel = Ui.Button("Ακύρωση", async () =>
        {
            if (_recordDraftDirty?.Invoke() == true && !await _services.Dialogs.ConfirmAsync("Μη αποθηκευμένες αλλαγές", "Να απορριφθούν οι αλλαγές στη σειρά μαθημάτων;")) return;
            _recordDraftDirty = null; _constraintDraftRead = null; _constraintEditor.Content = null;
        });
        AutomationProperties.SetAutomationId(cancel, "sequence-cancel");
        var form = Ui.Card(existing is null ? "Νέα σειρά μαθημάτων" : "Αλλαγή σειράς μαθημάτων", new StackPanel { Spacing = 12, Children = { editor, error, NativeLayout.Row(save, cancel) } }, collapsible: true);
        var positioned = false;
        form.Loaded += (_, _) => Dispatcher.UIThread.Post(() =>
        {
            if (positioned || !ReferenceEquals(_constraintEditor.Content, form)) return;
            var scroll = form.GetVisualAncestors().OfType<ScrollViewer>().FirstOrDefault();
            if (scroll is null) return;
            // Keep restored window focus in this form instead of scrolling back to the saved rule.
            editor.GetVisualDescendants().OfType<ComboBox>().FirstOrDefault()?.Focus();
            if (form.TranslatePoint(new Point(0, 0), scroll) is not { } position) return;
            // Reveal the beginning of this tall form after layout, keeping its first choices on screen.
            scroll.Offset = new Vector(scroll.Offset.X, Math.Max(0, scroll.Offset.Y + position.Y - 16));
            positioned = true;
        }, DispatcherPriority.Loaded);
        return form;
    }
}
