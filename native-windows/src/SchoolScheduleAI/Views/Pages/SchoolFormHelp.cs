using System.Text.Json.Nodes;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;

namespace SchoolScheduleAI.Views.Pages;

public sealed class ChoiceCheckList : StackPanel
{
    private readonly Dictionary<string, CheckBox> _checks = new();

    public ChoiceCheckList(IEnumerable<EntityChoice> choices, IEnumerable<string>? selected = null, int itemWidth = 210)
    {
        Spacing = 6;
        var selectedSet = new HashSet<string>(selected ?? [], StringComparer.Ordinal);
        var wrap = new WrapPanel { Orientation = Orientation.Horizontal };
        var available = choices.Where(c => !string.IsNullOrWhiteSpace(c.Id)).DistinctBy(c => c.Id).ToList();
        available.AddRange(selectedSet.Where(id => !available.Any(c => c.Id == id)).Select(id => new EntityChoice(id, "Επιλογή που λείπει")));
        foreach (var choice in available)
        {
            var check = new CheckBox { Content = choice.Name, Tag = choice.Id, IsChecked = selectedSet.Contains(choice.Id), Width = itemWidth, Margin = new Thickness(0, 0, 8, 4) };
            _checks[choice.Id] = check;
            wrap.Children.Add(check);
        }
        Children.Add(wrap);
        if (_checks.Count == 0) Children.Add(Ui.Secondary("Δεν υπάρχουν διαθέσιμες επιλογές."));
    }

    public JsonArray SelectedIds() => new(_checks.Where(pair => pair.Value.IsChecked == true).Select(pair => JsonValue.Create(pair.Key)).ToArray<JsonNode?>());
    public IEnumerable<string> SelectedIdValues() => _checks.Where(pair => pair.Value.IsChecked == true).Select(pair => pair.Key);
}

public static class SchoolFormHelp
{
    public static Control ExcelGuide(string key)
    {
        var kind = key == "teaching_requirements" ? "assignments" : key;
        var (required, optional, notes) = Columns(kind);
        var panel = new StackPanel { Spacing = 10 };
        panel.Children.Add(Ui.Secondary("Στην πρώτη γραμμή γράψε τα ονόματα των στηλών όπως δίνονται παρακάτω. Κάθε επόμενη γραμμή αντιστοιχεί σε μία εγγραφή."));
        panel.Children.Add(new TextBlock { Text = "Υποχρεωτικές στήλες", FontWeight = Avalonia.Media.FontWeight.SemiBold });
        panel.Children.Add(Ui.Secondary(string.Join(" · ", required)));
        if (optional.Length > 0)
        {
            panel.Children.Add(new TextBlock { Text = "Προαιρετικές στήλες", FontWeight = Avalonia.Media.FontWeight.SemiBold });
            panel.Children.Add(Ui.Secondary(string.Join(" · ", optional)));
        }
        if (notes.Length > 0)
        {
            panel.Children.Add(new TextBlock { Text = "Σημειώσεις", FontWeight = Avalonia.Media.FontWeight.SemiBold });
            foreach (var note in notes) panel.Children.Add(Ui.Secondary("• " + note));
        }
        panel.Children.Add(Ui.Secondary("Για έτοιμη δομή αρχείου, ξεκίνησε από την εξαγωγή Excel της αντίστοιχης κάρτας."));
        return panel;
    }

    public static string DefaultExcelName(string key) => (key == "teaching_requirements" ? "assignments" : key) + ".xlsx";
    public static string ExcelKind(string key) => key == "teaching_requirements" ? "assignments" : key;

    private static (string[] Required, string[] Optional, string[] Notes) Columns(string kind) => kind switch
    {
        "teachers" => (new[] { "name" }, new[] { "id", "specialty", "max_weekly_hours", "hours", "is_special_education" }, new[] { "Το name είναι το ονοματεπώνυμο. Το max_weekly_hours δέχεται 1–40." }),
        "subjects" => (new[] { "name" }, new[] { "id", "is_lab", "required_room_id" }, new[] { "Το required_room_id πρέπει να ταιριάζει με κωδικό αίθουσας όταν συμπληρώνεται." }),
        "sections" => (new[] { "name", "grade" }, new[] { "id", "count", "is_teaching_group", "member_section_ids", "member_student_counts", "parallel_group_id", "group_subject_ids", "responsible_teacher_id" }, new[] { "Για ομάδες διδασκαλίας γράψε τα member_section_ids χωρισμένα με κόμμα." }),
        "rooms" => (new[] { "name" }, new[] { "id", "room_type", "usage_mode", "capacity", "is_lab", "assigned_section_id", "supported_subject_ids", "day", "period" }, new[] { "Οι στήλες day/period μπορούν να περιγράψουν μη διαθέσιμες ώρες αίθουσας." }),
        "assignments" => (new[] { "section", "subject", "teacher", "hours" }, new[] { "id", "assignment_type", "co_teacher_id", "room_id", "day", "period" }, new[] { "Εναλλακτικά μπορείς να δώσεις section, subject, teacher, day, period για να μετρηθούν αυτόματα οι ώρες.", "Οι τύποι ανάθεσης είναι A, B, C ή A/B." }),
        "constraints" => (new[] { "constraint_type" }, new[] { "scope", "target", "teacher", "subject", "section", "room", "room_id", "day", "period", "periods", "hard", "weight" }, new[] { "Η στήλη type γίνεται επίσης δεκτή αντί για constraint_type." }),
        "schedule" => (new[] { "day", "period" }, new[] { "ID", "section", "subject", "teacher", "room" }, new[] { "Μία γραμμή ανά τοποθέτηση (ημέρα/ώρα).", "Η ανάθεση τμήματος, μαθήματος και καθηγητή πρέπει να υπάρχει ήδη· η εισαγωγή δεν δημιουργεί νέες αναθέσεις.", "Ξεκίνα από Εξαγωγή Excel ώστε να διατηρηθεί το ID για ακριβές ταίριασμα.", "Η εισαγωγή αντικαθιστά το τρέχον αποθηκευμένο πρόγραμμα." }),
        "duties" => (new[] { "name" }, new[] { "required_teachers", "split_enabled", "split_after_period" }, new[] { "Μία γραμμή ανά πόστο. Η εισαγωγή αντικαθιστά τη λίστα πόστων και αφαιρεί αναθέσεις που δεν αντιστοιχούν πλέον.", "Μετά την εισαγωγή πάτησε Δημιουργία εφημεριών για αυτόματη ανάθεση.", "Η Εξαγωγή Excel δίνει το έτοιμο πρόγραμμα εφημεριών: πόστα × ημέρες × καθηγητές." }),
        _ => (new[] { "name" }, new[] { "id" }, Array.Empty<string>())
    };
}
