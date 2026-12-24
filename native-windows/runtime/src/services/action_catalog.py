"""Ενιαίος κατάλογος app-control ενεργειών με risk tiers.

Source of truth για το ποιες εντολές του control bridge επιτρέπεται να
εκτελούν οι AI διαδρομές (Codex bridge, τοπικός assistant) και πόση
προσοχή απαιτεί η καθεμία:

- read: μόνο ανάγνωση, εκτελείται άμεσα.
- mutate: αλλάζει δεδομένα με ελεγχόμενο τρόπο, εκτελείται όταν το ζήτησε
  ρητά ο χρήστης.
- destructive: σβήνει/αντικαθιστά δεδομένα ή δημοσιεύει· απαιτεί ρητό,
  συγκεκριμένο αίτημα χρήστη (όχι συμπερασματικά) και προσεκτική διατύπωση.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ActionSpec:
    command: str
    risk: str  # read | mutate | destructive
    description: str
    payload_hint: str = ""


ACTION_CATALOG: list[ActionSpec] = [
    ActionSpec("last-improvement-result", "read", "Ανάγνωση της αποθηκευμένης σύνοψης βελτίωσης μόνο όταν συμφωνεί με το ενεργό πρόγραμμα."),
    ActionSpec("activate-improvement-checkpoint", "mutate", "Ενεργοποίηση ήδη ολοκληρωμένου, συμβατού και αυστηρά καλύτερου αποτελέσματος βελτίωσης χωρίς νέα επίλυση, με διατήρηση προηγούμενου προγράμματος και έλεγχο ταυτόχρονων αλλαγών."),
    ActionSpec("save-teacher-travel", "mutate", "Χειροκίνητη μετακίνηση σε συγκεκριμένες ώρες. Δεσμεύει τις ώρες, χωρίς να προσθέτει διδασκαλία ή τοπικές αναθέσεις.", '{"travel":{"teacher_id":"T_ID","day":"Monday","periods":[3]}}'),
    ActionSpec("delete-teacher-travel", "destructive", "Αφαίρεση συγκεκριμένης χειροκίνητης μετακίνησης μετά από σαφές αίτημα.", '{"id":"TRAVEL_ID"}'),
    ActionSpec("external-school-overview", "read", "Χωριστές τοπικές και εξωτερικές ώρες, συνολικό διδακτικό ωράριο και μετακινήσεις. Δεν αλλάζει το ωράριο του σχολείου.", '{"teacher_id":"T_ID"}'),
    ActionSpec("save-external-school", "mutate", "Δήλωση άλλου σχολείου με συστέγαση ή περιόδους μετακίνησης. Μην επινοείς σχολείο.", '{"school":{"id":"S_ID","name":"...","co_located":true,"travel_periods":0}}'),
    ActionSpec("save-external-teaching", "mutate", "Διδασκαλία σε άλλο σχολείο ως χωριστή υποχρεωτική δέσμευση. Οι εξωτερικές ώρες δεν αυξάνουν τις τοπικές αναθέσεις. replace_unavailability μόνο αν ο χρήστης προσδιόρισε ότι οι συγκεκριμένες απαγορεύσεις ήταν εξωτερικά μαθήματα.", '{"commitment":{"id":"E_ID","teacher_id":"T_ID","school_id":"S_ID","day":"Monday","periods":[1,2],"all_day":false,"teaching_hours_known":true},"replace_unavailability":false}'),
    ActionSpec("set-teacher-workload-target", "mutate", "Στόχος συνολικής διδασκαλίας ανά ημέρα, χωρίς αλλαγή max_weekly_hours ή τοπικών αναθέσεων. Η μετακίνηση δεν είναι μάθημα.", '{"target":{"teacher_id":"T_ID","daily_hours":4,"hard":false,"weight":100}}'),
    ActionSpec("delete-external-teaching", "destructive", "Αφαίρεση συγκεκριμένης εξωτερικής δέσμευσης μόνο κατόπιν σαφούς αιτήματος.", '{"id":"E_ID"}'),
    ActionSpec("delete-external-school", "destructive", "Διαγραφή αχρησιμοποίητου εξωτερικού σχολείου μόνο κατόπιν σαφούς αιτήματος.", '{"id":"S_ID"}'),
    ActionSpec("external-import-preview", "read", "Προεπισκόπηση εξωτερικού προγράμματος από κείμενο/επισυναπτόμενα αρχεία. Αβεβαιότητες, συγκρούσεις και διπλοεγγραφές απαιτούν έλεγχο.", '{"school_id":"S_ID","teacher_id":"T_ID","text":"...","files":[]}'),
    ActionSpec("external-import-apply", "mutate", "Καταχώριση μόνο των βέβαιων επιλεγμένων εξωτερικών μαθημάτων μιας έγκυρης προεπισκόπησης. Όχι αντικατάσταση τοπικού προγράμματος.", '{"preview_id":"...","selected_ids":["..."]}'),
    ActionSpec("import-asc-xml", "mutate", "Εισαγωγή XML aSc με προεπισκόπηση αντιστοιχίσεων, σφαλμάτων και μη μεταφερόμενων στοιχείων. apply μόνο μετά την επιλογή του χρήστη, με expected_revision και file_digest της προεπισκόπησης. Διατηρεί υπάρχοντα δεδομένα και εφημερίες.", '{"path":"...xml","import_schedule":false,"clear_schedule":false,"mapping":{"teachers":{"externalID":"internalID"}},"apply":false}'),
    ActionSpec("export-asc-xml", "read", "Εξαγωγή XML aSc με ενσωματωμένη δήλωση και πραγματικά bytes UTF-8. format=timetable: μορφή αναφοράς με εκπαιδευτικούς, τμήματα, μαθήματα, αίθουσες, ομάδες και απευθείας κάρτες μόνο του αποθηκευμένου προγράμματος. format=standard: παλαιότερη μορφή lessons/lessonid. Χωριστή αναφορά μη μεταφερόμενων πεδίων και μη τοποθετημένων ωρών.", '{"path":"...xml","format":"timetable"}'),
    ActionSpec("inspect-school", "read", "Ανάγνωση εγγραφών με IDs, χωρίς διάκριση τόνων, και σελιδοποίηση. collections: teachers, subjects, sections, rooms, teaching_requirements (alias assignments), constraints, external_schools, external_teaching, teacher_workload_targets, teacher_travel, solver_rules, schedule_frame, base_schedule, emergency_plans, duty_posts, duty_assignments, duty_excluded_teacher_ids, assistant_settings (μόνο μη απόρρητα πεδία).", '{"collection":"assignments","query":"","offset":0,"limit":50}'),
    ActionSpec("preview-intent", "read", "Έλεγχος προτεινόμενων αλλαγών χωρίς αποθήκευση.", '{"actions":[...]}'),
    ActionSpec("recommend-constraint-weights", "read", "Υπολογισμένες προτάσεις βαρών ενεργών προτιμήσεων με δοκιμαστικές επιλύσεις, πριν/μετά και receipt. Προαιρετικό emergency_plan_id για επιλεγμένο έκτακτο· κλείδωμα καθηγητών μόνο για κανονικό. Δεν αλλάζει κανόνες ή πρόγραμμα.", '{"locked_teacher_ids":[],"emergency_plan_id":null}'),
    ActionSpec("apply-constraint-weight-recommendations", "mutate", "Εφαρμογή επιλεγμένων υπολογισμένων βαρών με έλεγχο αρχικού στιγμιοτύπου και νέα κοινή επίλυση. Μόνο μετά την επιλογή χρήστη· όλοι οι αυστηροί κανόνες παραμένουν. Προαιρετική αποθήκευση του ελεγμένου προγράμματος με ρητή επιλογή.", '{"receipt":{...},"selected_constraint_ids":["..."],"update_schedule":false}'),
    ActionSpec("improve-unlocked-teachers", "mutate", "Κλείδωμα ολόκληρου προγράμματος επιλεγμένων καθηγητών και πρόταση βελτίωσης των υπολοίπων. Οι συνδιδασκαλίες παγώνουν μαζί, διατηρούνται όλες οι ώρες και οι αυστηροί περιορισμοί. Αποδοχή της πρότασης χωριστά.", '{"locked_teacher_ids":["..."]}'),
    ActionSpec("load-agent-skill", "read", "Φόρτωση μιας διαθέσιμης δεξιότητας του agent.", '{"name":"school-constraints"}'),
    ActionSpec("schema", "read", "Εσωτερική περιγραφή των εντολών και των απαιτούμενων πεδίων."),
    # ── Read-only ─────────────────────────────────────────────────────
    ActionSpec("status", "read", "Συνολική κατάσταση δεδομένων και προγράμματος."),
    ActionSpec("schedule-workflow", "read", "Έλεγχος αν υπάρχει έγκυρο πρόγραμμα και αν επιτρέπεται Δημιουργία/Βελτίωση."),
    ActionSpec("compare-schedules", "read", "Σύγκριση δύο εβδομαδιαίων προγραμμάτων ή αρχειοθετημένων εκδόσεων, πριν/μετά και φίλτρα καθηγητή/τμήματος. Διαβάζει τα ονόματα κάθε στιγμιοτύπου χωρίς επαναφορά.", '{"before":{"source":"archive","path":"..."},"after":{"source":"base"},"teacher_id":"...","section_id":"..."}'),
    ActionSpec("validation-report", "read", "Έλεγχος πληρότητας/ορθότητας δεδομένων."),
    ActionSpec("constraint-compliance", "read", "Πόσο καλά τηρήθηκαν οι περιορισμοί στο τρέχον πρόγραμμα."),
    ActionSpec("school-type", "mutate", "Επιλογή προγράμματος σπουδών σε κενό προφίλ.", '{"school_type":"gel"}'),
    ActionSpec("gel-plans", "read", "Υπάρχουσες κατανομές ΓΕΛ και αναθεώρηση δεδομένων."),
    ActionSpec("gel-groups", "mutate", "Ομάδες προσανατολισμού, ξένων γλωσσών ή Θρησκευτικών/Ηθικής με πραγματικούς ανώνυμους αριθμούς μαθητών.", '{"grade":"2","kind":"orientation","section_ids":["B1"],"groups":[{"track":"humanities","name":"Β Ανθρωπιστικών","members":{"B1":"1-12"}},{"track":"science","name":"Β Θετικών","members":{"B1":"13-23"}}],"preview":true}'),
    ActionSpec("assignment-audit", "read", "Έλεγχος αναθέσεων (ώρες, κενά, διπλοεγγραφές)."),
    ActionSpec("schedule-report", "read", "Αναφορά τρέχοντος προγράμματος.", '{"kind":"summary"}'),
    ActionSpec("preference-memory", "read", "Τι έχει μάθει το σύστημα από προηγούμενες αξιολογήσεις."),
    ActionSpec("schedule-preference-fit", "read", "Σκορ προσαρμογής τρέχοντος προγράμματος στις προτιμήσεις."),
    ActionSpec("duty-summary", "read", "Σύνοψη εφημεριών ανά εκπαιδευτικό."),
    ActionSpec("list-schedule-archives", "read", "Λίστα αποθηκευμένων snapshots προγράμματος.", '{"kind":"base"}'),
    ActionSpec("curriculum-coverage", "read", "Κάλυψη ωρολογίου προγράμματος σπουδών ανά τάξη."),
    ActionSpec("subject-curriculum", "read", "Πρότυπο πρόγραμμα σπουδών ανά τύπο σχολείου."),
    ActionSpec("sync-app-database", "read", "Συγχρονισμός του SQLite mirror από το school_data.json."),
    # ── Mutating ──────────────────────────────────────────────────────
    ActionSpec("apply-intent", "mutate", "CRUD σε καθηγητές/μαθήματα/τμήματα/αίθουσες/αναθέσεις/περιορισμούς/ρυθμίσεις.", '{"actions":[...]}'),
    ActionSpec("generate-schedule", "mutate", "Δημιουργία όταν δεν υπάρχει έγκυρο εβδομαδιαίο πρόγραμμα· αλλιώς χρησιμοποίησε Βελτίωση."),
    ActionSpec("generate-schedule-candidate", "mutate", "Πρόταση προγράμματος χωρίς αποθήκευση."),
    ActionSpec("accept-schedule-candidate", "mutate", "Αποδοχή εκκρεμούς πρότασης προγράμματος.", '{"candidate":{...}}'),
    ActionSpec("refine-schedule-candidate", "mutate", "Βελτίωση πρότασης με κλειδωμένες ώρες/αλλαγές.", '{"candidate":{...},"locked_entries":[...]}'),
    ActionSpec("optimize-schedule-candidate", "mutate", "Βελτίωση υπάρχοντος προγράμματος με ελεγμένο σχέδιο και κοινό όριο· κενή οδηγία συνεχίζει από την καλύτερη ελεγμένη λύση με νέα αναζήτηση/hints.", '{"prompt":"","locked_teacher_ids":[]}'),
    ActionSpec("prepare-emergency-request", "read", "Ερμηνεία απλής φυσικής εντολής απουσίας: επίλυση ονόματος, πραγματικής ημερομηνίας και διδακτικών ωρών. Επιστρέφει payload ή μία ερώτηση, χωρίς αλλαγές.", '{"text":"αύριο θα λείπει ο Δοκιμάκης τις 2 πρώτες ώρες, βγάλε έκτακτο"}'),
    ActionSpec("generate-emergency-schedule", "mutate", "Έκτακτο με απόντες εκπαιδευτικούς και βασικά τμήματα ή κλειστές αίθουσες (αποθηκεύει χωριστά).", '{"day":"Monday","absent_teacher_ids":[],"absent_teacher_periods":{"TEACHER_ID":[1,2]},"allow_day_extension":true,"target_date":"YYYY-MM-DD","absent_section_ids":[],"solver_workers":2,"time_budget_seconds":180}'),
    ActionSpec("generate-emergency-schedule-candidate", "mutate", "Πρόταση έκτακτου· 1/2/4/8 workers CP-SAT και κοινό όριο 60/180/300/600 δευτ. Διατηρεί τα διαθέσιμα μαθήματα παρόντων μαθητών μικτών ομάδων.", '{"day":"Monday","absent_teacher_ids":[],"absent_teacher_periods":{"TEACHER_ID":[1,2]},"allow_day_extension":true,"target_date":"YYYY-MM-DD","absent_section_ids":[],"solver_workers":2,"time_budget_seconds":180}'),
    ActionSpec("accept-emergency-schedule-candidate", "mutate", "Αποδοχή εκκρεμούς έκτακτης πρότασης.", '{"emergency_plan":{...}}'),
    ActionSpec("refine-emergency-schedule-candidate", "mutate", "Βελτίωση έκτακτης πρότασης.", '{"emergency_plan":{...},"feedback":"..."}'),
    ActionSpec("move-schedule-entry", "mutate", "Μετακίνηση/ανταλλαγή ώρας στο αποθηκευμένο πρόγραμμα.", '{"assignment_id":"...","from":{...},"to":{...}}'),
    ActionSpec("reoptimize-around-moves", "mutate", "Επαναβελτιστοποίηση γύρω από χειροκίνητες μετακινήσεις.", '{"locked_entries":[...]}'),
    ActionSpec("generate-duties", "mutate", "Αυτόματη δίκαιη ανάθεση εφημεριών."),
    ActionSpec("set-duty-assignment", "mutate", "Χειροκίνητη ανάθεση/αλλαγή εφημερίας.", '{"post_id":"...","day":"Monday","teacher_id":"..."}'),
    ActionSpec("set-duty-exclusions", "mutate", "Εξαιρέσεις εκπαιδευτικών από εφημερίες.", '{"teacher_ids":[...]}'),
    ActionSpec("set-teacher-gap-rule", "mutate", "Κανόνας κενών εκπαιδευτικού: ημερήσια max_gaps/desired_gaps, εβδομαδιαία max_weekly_gaps, no_gaps ή none. Τα ημερήσια και εβδομαδιαία όρια συνυπάρχουν. Προτιμήσεις με βάρος, χωρίς αλλαγή αυστηρών κανόνων.", '{"teacher_id":"...","rule":"max_weekly_gaps","value":2,"is_hard":false,"weight":10}'),
    ActionSpec("set-constraint-weight", "mutate", "Αλλαγή βάρους/σκληρότητας περιορισμού.", '{"constraint_id":"...","weight":50,"is_hard":false}'),
    ActionSpec("set-availability-grid", "mutate", "Αντικαθιστά το πλήρες πλέγμα διαθεσιμότητας του στόχου. Διατήρησε όλα τα υπάρχοντα κελιά· μην στείλεις μερικό πλέγμα για μεμονωμένη αλλαγή. external_changes μόνο για ρητά αλλαγμένα κελιά εκπαιδευτικού. Για στοχευμένο άλλο σχολείο/μετακίνηση προτίμησε τις αντίστοιχες εντολές save.", '{"scope":"teacher","target_id":"T_ID","grid":{"Monday":{"1":"external","2":"travel"}},"external_changes":[{"day":"Monday","period":1,"status":"external"},{"day":"Monday","period":2,"status":"travel"}]}'),
    ActionSpec("record-schedule-review", "mutate", "Καταγραφή αξιολόγησης προγράμματος για preference learning.", '{"rating":4,"comments":"..."}'),
    ActionSpec("build-general-sections", "mutate", "Δημιουργία βασικών τμημάτων μίας τάξης. Για 3 τμήματα των 25 μαθητών: σύνολο 75. Μία εντολή ανά τάξη (1=Α, 2=Β, 3=Γ).", '{"grade_num":"1","total_students":75,"max_students_per_section":25}'),
    ActionSpec("build-teaching-groups", "mutate", "Δημιουργία συγχρονισμένων ομάδων γλωσσών ή εναλλαγής Γυμνασίου.", '{"preset":"language","member_section_ids":["B1","B2"],"french_count":24,"german_count":26,"french_member_counts":{"B1":12,"B2":12},"german_member_counts":{"B1":13,"B2":13},"preview_only":true}'),
    ActionSpec("convert-legacy-language-sections", "mutate", "Μετατροπή παλιών split-language τμημάτων σε teaching groups."),
    # ── Destructive ───────────────────────────────────────────────────
    ActionSpec("clear-schedule", "destructive", "Καθαρισμός αποθηκευμένου προγράμματος.", '{"include_emergency_plans":false}'),
    ActionSpec("clear-duties", "destructive", "Καθαρισμός όλων των αναθέσεων εφημερίας."),
    ActionSpec("delete-emergency-plan", "destructive", "Διαγραφή αποθηκευμένου έκτακτου πλάνου.", '{"plan_id":"..."}'),
    ActionSpec("restore-schedule-archive", "destructive", "Επαναφορά snapshot (το τρέχον αρχειοθετείται πρώτα).", '{"path":"..."}'),
    ActionSpec("delete-schedule-archive", "destructive", "Οριστική διαγραφή snapshot.", '{"path":"..."}'),
    ActionSpec("bulk-save-teachers", "destructive", "Αντικατάσταση ΟΛΩΝ των εκπαιδευτικών.", '{"rows":[...]}'),
    ActionSpec("bulk-save-subjects", "destructive", "Αντικατάσταση ΟΛΩΝ των μαθημάτων.", '{"rows":[...]}'),
    ActionSpec("bulk-save-sections", "destructive", "Αντικατάσταση ΟΛΩΝ των τμημάτων.", '{"rows":[...]}'),
    ActionSpec("bulk-save-assignments", "destructive", "Αντικατάσταση ΟΛΩΝ των αναθέσεων.", '{"rows":[...]}'),
    ActionSpec("bulk-save-rooms", "destructive", "Αντικατάσταση ΟΛΩΝ των αιθουσών.", '{"rows":[...]}'),
    ActionSpec("bulk-save-constraints", "destructive", "Αντικατάσταση ΟΛΩΝ των περιορισμών.", '{"rows":[...]}'),
    ActionSpec("bulk-save-duty-posts", "destructive", "Αντικατάσταση ΟΛΩΝ των πόστων εφημερίας.", '{"rows":[...]}'),
    ActionSpec("update-settings", "destructive", "Αλλαγή ρυθμίσεων εφαρμογής (assistant/Telegram).", '{"assistant_settings":{...}}'),
    ActionSpec("seed-defaults", "destructive", "Φόρτωση προεπιλεγμένων δεδομένων επίδειξης."),
]


ACTIONS_BY_COMMAND: dict[str, ActionSpec] = {spec.command: spec for spec in ACTION_CATALOG}

# Εντολές που μένουν εκτός AI bridges:
# - assistant-local / parse-constraints-rules: εσωτερική αναδρομή assistant.
# - import-excel / export-excel / export-public-html / export-ics / export-fet:
#   γράφουν/διαβάζουν αυθαίρετα paths· τα χειρίζεται το native UI με dialogs
#   ή ο ελεγχόμενος headless export του Telegram bridge.
AI_BLOCKED_COMMANDS = {
    "assistant-local",
    "assistant-local-status",
    "parse-constraints-rules",
    "import-excel",
    "import-fet",
    "export-excel",
    "export-constraints-report",
    "export-public-html",
    "export-ics",
    "export-fet",
}


def allowed_ai_commands() -> set[str]:
    return {spec.command for spec in ACTION_CATALOG if spec.command not in AI_BLOCKED_COMMANDS}


def risk_for_command(command: str) -> str:
    spec = ACTIONS_BY_COMMAND.get(str(command or "").strip().lower())
    return spec.risk if spec else "destructive"


def catalog_prompt_lines() -> list[str]:
    """Γραμμές για system prompt AI bridges, ομαδοποιημένες ανά risk tier."""
    lines: list[str] = []
    sections = [
        ("read", "Read-only (εκτέλεσε ελεύθερα για ερωτήσεις):"),
        ("mutate", "Mutating (εκτέλεσε μόνο όταν το ζήτησε ο χρήστης):"),
        ("destructive", "Destructive (ΜΟΝΟ με ρητό, συγκεκριμένο αίτημα χρήστη· ποτέ συμπερασματικά):"),
    ]
    for risk, header in sections:
        lines.append(header)
        for spec in ACTION_CATALOG:
            if spec.risk != risk or spec.command in AI_BLOCKED_COMMANDS:
                continue
            hint = f" payload: {spec.payload_hint}" if spec.payload_hint else ""
            lines.append(f"- {spec.command}: {spec.description}{hint}")
    return lines
