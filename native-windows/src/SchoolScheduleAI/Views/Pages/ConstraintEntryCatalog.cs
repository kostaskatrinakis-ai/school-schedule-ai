namespace SchoolScheduleAI.Views.Pages;

// Supported scope/type pairs mirror domain/constraints.py. Legacy aliases remain guidance only.
internal sealed record ConstraintEntry(string Scope, string Type, string Title, string[] Fields);
internal static class ConstraintEntryCatalog
{
    private static ConstraintEntry Entry(string scope, string type, string title, params string[] fields) => new(scope, type, title, fields);
    internal static readonly ConstraintEntry[] Entries =
    [
        Entry("teacher", "unavailable", "Δεν είναι διαθέσιμος", "teacher_id", "day", "periods", "subject_id", "section_id"),
        Entry("teacher", "mandatory_off", "Υποχρεωτική απουσία", "teacher_id", "day", "periods"),
        Entry("teacher", "specific_period_off", "Αποφυγή επιλεγμένων ωρών", "teacher_id", "day", "periods"),
        Entry("teacher", "teacher_day_off", "Ελεύθερη ημέρα", "teacher_id", "day"),
        Entry("teacher", "teacher_max_period", "Να φεύγει νωρίς", "teacher_id", "day", "max_period", "min_days"),
        Entry("teacher", "teacher_start_period", "Έναρξη συγκεκριμένη ώρα", "teacher_id", "day", "period"),
        Entry("teacher", "teacher_no_gaps", "Αποφυγή μεμονωμένων κενών", "teacher_id", "day"),
        Entry("teacher", "teacher_avoid_first_period", "Αποφυγή πρώτης ώρας εκπαιδευτικού", "teacher_id"),
        Entry("teacher", "avoid_first_period", "Αποφυγή πρώτης ώρας", "teacher_id", "subject_id", "section_id"),
        Entry("teacher", "avoid_last_period", "Αποφυγή τελευταίας ώρας", "teacher_id", "subject_id", "section_id"),
        Entry("teacher", "max_daily_hours", "Μέγιστες ώρες την ημέρα", "teacher_id", "day", "max_hours"),
        Entry("teacher", "min_daily_hours", "Ελάχιστες ώρες την ημέρα", "teacher_id", "day", "min_hours"),
        Entry("teacher", "teacher_daily_hours_target", "Ώρες διδασκαλίας σε μία ημέρα", "teacher_id", "day", "target_hours"),
        Entry("teacher", "min_days_between_subject", "Απόσταση ημερών για μάθημα εκπαιδευτικού", "teacher_id", "subject_id", "section_id", "min_days_apart"),
        Entry("teacher", "teacher_consecutive_subject", "Συνεχόμενες ώρες μαθήματος", "teacher_id", "subject_id", "section_id", "min_consecutive_periods", "day"),
        Entry("teacher", "teacher_break_after_consecutive", "Διάλειμμα μετά από συνεχόμενες ώρες", "teacher_id", "day", "min_consecutive_periods"),
        Entry("teacher", "teacher_section_day", "Εκπαιδευτικός και τμήμα σε ημέρα", "teacher_id", "section_id", "day", "periods"),
        Entry("teacher", "teacher_desired_gaps", "Επιθυμητά κενά την ημέρα", "teacher_id", "day", "desired_gaps"),
        Entry("teacher", "teacher_max_gaps", "Μέγιστα κενά την ημέρα", "teacher_id", "day", "desired_gaps"),
        Entry("teacher", "max_gaps_per_week", "Μέγιστα κενά την εβδομάδα", "teacher_id", "max_weekly_gaps"),
        Entry("subject", "subject_unavailable", "Μη διαθέσιμες ώρες μαθήματος", "subject_id", "day", "periods"),
        Entry("subject", "subject_spread", "Κατανομή μαθήματος σε ημέρες", "subject_id"),
        Entry("subject", "min_days_between_subject", "Απόσταση ημερών μαθήματος", "subject_id", "min_days_apart"),
        Entry("section", "section_unavailable", "Μη διαθέσιμες ώρες τμήματος", "section_id", "day", "periods"),
        Entry("section", "section_early_finish", "Τμήμα να τελειώνει νωρίς", "section_id", "day", "period"),
        Entry("section", "section_subject_sequence", "Μαθήματα στη σειρά", "section_id", "sequence_requirement_ids", "day", "period"),
        Entry("room", "room_unavailable", "Μη διαθέσιμες ώρες αίθουσας", "room_id", "day", "periods"),
        Entry("global", "staff_no_overlap", "Εκπαιδευτικοί να μη διδάσκουν μαζί", "teacher_ids", "use_school_leadership", "day"),
        Entry("global", "school_early_finish", "Κοινή πρόωρη λήξη σχολείου", "max_period", "min_days", "min_daily_periods", "section_ids", "day"),
        Entry("global", "lesson_adjacency", "Διαδοχή αναθέσεων", "anchor_requirement_id", "adjacency_links", "day"),
        Entry("global", "subject_set_daily_limit", "Ημερήσιο όριο ομάδας μαθημάτων", "subject_ids", "section_ids", "max_count", "time_slots"),
        Entry("global", "teacher_time_region_days", "Όριο ημερών σε επιλεγμένες ώρες", "teacher_ids", "time_slots", "max_days")
    ];
    internal static string ScopeLabel(string scope) => scope switch { "teacher" => "Εκπαιδευτικός", "subject" => "Μάθημα", "section" => "Τμήμα", "room" => "Αίθουσα", _ => "Συνδυασμοί / σχολείο" };
    internal static string Title(string scope, string type) => Entries.FirstOrDefault(e => e.Scope == scope && e.Type == type)?.Title ?? type.Replace('_', ' ');
}
