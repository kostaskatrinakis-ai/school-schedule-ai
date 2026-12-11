namespace SchoolScheduleAI.Models;

public sealed record NavigationPage(string Key, string Title, string Glyph)
{
    public static IReadOnlyList<NavigationPage> All { get; } =
    [
        new("sections", "Τμήματα & Δομή", "▦"), new("teachers", "Εκπαιδευτικοί", "♙"),
        new("subjects", "Μαθήματα", "▤"), new("curriculum", "Αναθέσεις (Curriculum)", "≡"),
        new("constraints", "Περιορισμοί", "◈"), new("live", "Live", "⌖"),
        new("schedule", "Πρόγραμμα", "▦"), new("emergency", "Έκτακτο Πρόγραμμα", "◷"),
        new("archives", "Αποθηκευμένα", "▣"), new("duties", "Εφημερίες", "◇"),
        new("validation", "Έλεγχος", "✓"), new("settings", "Ρυθμίσεις", "⚙")
    ];
}
