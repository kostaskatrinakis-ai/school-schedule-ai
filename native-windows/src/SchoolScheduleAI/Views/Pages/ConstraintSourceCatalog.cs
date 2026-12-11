using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;
namespace SchoolScheduleAI.Views.Pages;

public static class ConstraintSourceCatalog
{
    public static IEnumerable<JsonObject> Rows(JsonObject school)
    {
        JsonObject Row(string title, string target, string description, string source, bool enabled = true, bool hard = true) => new() { ["title"] = title, ["target"] = target, ["description"] = description, ["source"] = source, ["status"] = enabled ? "Ενεργός" : "Ανενεργός — διατηρείται χωρίς εφαρμογή", ["strictness"] = hard ? "Υποχρεωτικός" : "Προτίμηση", ["weight"] = "—" };
        string Teacher(string key) => ScheduleData.S(school, key).Length > 0 ? ScheduleData.Name(school, "teachers", ScheduleData.S(school, key)) : "Δεν έχει οριστεί";
        yield return Row("Ρόλοι διεύθυνσης", "Διευθυντής: " + Teacher("director_teacher_id") + " · Υποδιευθυντής: " + Teacher("deputy_teacher_id"), "Τα πρόσωπα αυτά χρησιμοποιούνται στους κανόνες που ακολουθούν τους ρόλους διεύθυνσης. Η απαγόρευση ταυτόχρονης διδασκαλίας απαιτεί αντίστοιχο καταχωρισμένο κανόνα.", "Τμήματα & Δομή · στοιχεία σχολείου");
        foreach (var subject in ScheduleData.Objects(school["subjects"]).Where(s => ScheduleData.S(s, "required_room_id").Length > 0))
        {
            var row = Row("Υποχρεωτική αίθουσα μαθήματος", ScheduleData.S(subject, "name"), "Το μάθημα γίνεται υποχρεωτικά στην αίθουσα «" + ScheduleData.Name(school, "rooms", ScheduleData.S(subject, "required_room_id")) + "», για όλες τις υπάρχουσες και μελλοντικές αναθέσεις.", "Μαθήματα · υποχρεωτική αίθουσα"); row["subject_id"] = subject["id"]?.DeepClone(); yield return row;
        }
        foreach (var room in ScheduleData.Objects(school["rooms"]).Where(r => r["unavailable_slots"] is JsonArray { Count: > 0 }))
        {
            var slots = ScheduleData.Objects(room["unavailable_slots"]).GroupBy(s => ScheduleData.S(s, "day")).Select(g => ScheduleData.DayLabel(g.Key) + ": " + string.Join(", ", g.Select(s => ScheduleData.I(s, "period") + "η")));
            var row = Row("Μη διαθέσιμες ώρες αίθουσας", ScheduleData.S(room, "name"), "Η αίθουσα δεν χρησιμοποιείται στις περιόδους: " + string.Join(" · ", slots), "Αίθουσες · πλέγμα διαθεσιμότητας", !room.ContainsKey("availability_enabled") || ScheduleData.B(room, "availability_enabled")); row["room_id"] = room["id"]?.DeepClone(); yield return row;
        }
        var rules = school["solver_rules"];
        foreach (var (key, title, description) in new[] {
            ("enforce_teacher_conflicts", "Χωρίς σύγκρουση εκπαιδευτικών", "Κανένας εκπαιδευτικός δεν διδάσκει δύο μαθήματα την ίδια περίοδο. Περιλαμβάνεται η συνδιδασκαλία ΕΑΕ."),
            ("enforce_section_conflicts", "Χωρίς σύγκρουση τμημάτων", "Δεν συμπίπτουν μαθήματα για τους ίδιους μαθητές. Οι δηλωμένες παράλληλες ομάδες ελέγχονται με τη σύνθεσή τους."),
            ("enforce_room_conflicts", "Χωρίς σύγκρουση αιθουσών", "Μία αίθουσα δεν χρησιμοποιείται για διαφορετικά μαθήματα την ίδια περίοδο."),
            ("enforce_assignment_coverage", "Κάλυψη αναθέσεων", "Το πρόγραμμα περιλαμβάνει ακριβώς τις πραγματικές ώρες κάθε ανάθεσης, χωρίς προσθήκη ή απώλεια μαθημάτων."),
            ("enforce_lab_compatibility", "Συμβατότητα εργαστηρίων", "Οι αναθέσεις τοποθετούνται σε κατάλληλες αίθουσες σύμφωνα με τα δηλωμένα στοιχεία τους."),
            ("enforce_max_continuous", "Μέγιστες συνεχόμενες ώρες: {max}", "Κάθε εκπαιδευτικός διδάσκει έως {max} συνεχόμενες περιόδους χωρίς διάλειμμα διδασκαλίας."),
            ("avoid_student_gaps", "Χωρίς κενά μαθητών", "Η πραγματική διδασκαλία κάθε μαθητικής ομάδας αρχίζει από την 1η περίοδο και συνεχίζεται χωρίς ενδιάμεσο κενό έως την αποχώρησή της."),
            ("enforce_teacher_daily_presence", "Καθημερινή παρουσία εκπαιδευτικών", "Όταν οι ανατεθειμένες ώρες επαρκούν, ο εκπαιδευτικός διδάσκει κάθε διαθέσιμη ημέρα του σχολείου, με σεβασμό στις δηλωμένες απουσίες."),
            ("enforce_different_days_for_short_subjects", "Κατανομή όλων των μαθημάτων στην εβδομάδα", "Κάθε μάθημα κατανέμεται σε κάθε τμήμα και δηλωμένη μαθητική ομάδα: 4 ώρες σε 4 ημέρες, 7 ώρες σε πενθήμερο με έως 2 ανά ημέρα και παρουσία και στις 5 ημέρες. Μόνο ενεργό υποχρεωτικό διαδοχικό μάθημα επιτρέπει την αντίστοιχη επανάληψη. Ανεπαρκής διαθεσιμότητα είναι σύγκρουση· δεν χαλαρώνει αυτόματα ο κανόνας."),
            ("optimize_teacher_gaps", "Μείωση κενών εκπαιδευτικών", "Προτιμώνται λιγότερες κενές περίοδοι ανάμεσα στα μαθήματα κάθε εκπαιδευτικού."),
            ("optimize_section_gaps", "Μείωση κενών τμημάτων", "Προτιμάται συνεχής διδασκαλία για τα τμήματα χωρίς κενές περιόδους ανάμεσα στα μαθήματα."),
            ("optimize_fair_distribution", "Δίκαιη κατανομή", "Προτιμάται ισορροπημένη κατανομή του προγράμματος μεταξύ εκπαιδευτικών και τμημάτων."),
            ("optimize_daily_load_balance", "Ισορροπία ημερήσιου φόρτου", "Προτιμάται ισορροπημένος αριθμός ωρών ανά ημέρα για τους εκπαιδευτικούς και τους μαθητές."),
            ("optimize_first_last_period_distribution", "Κατανομή πρώτων και τελευταίων ωρών", "Προτιμάται πιο ισόρροπη κατανομή διδασκαλίας στις πρώτες και τελευταίες περιόδους.")
        }) yield return Row(title.Replace("{max}", ScheduleData.I(rules, "max_continuous_hours", 3).ToString()), "Όλο το σχολείο", description.Replace("{max}", ScheduleData.I(rules, "max_continuous_hours", 3).ToString()), "Ρυθμίσεις · γενικοί κανόνες δημιουργίας", rules?[key] is null || ScheduleData.B(rules, key), !key.StartsWith("optimize_"));
    }
}
