# School Schedule AI

**[Ελληνικά](#ελληνικά) · [English](#english)**

> **Το ωρολόγιο πρόγραμμα του σχολείου, φτιαγμένο με απλά λόγια.**
> Λέτε στον βοηθό τι θέλετε και εκείνος κάνει τις καταχωρίσεις, φτιάχνει το πρόγραμμα και μοιράζει τις εφημερίες.
>
> **Your school's timetable, built in plain language.**
> You tell the assistant what you want; it enters the data, builds the timetable and allocates the duty roster.

---

## Στιγμιότυπα · Screenshots

Το σχολείο και τα ονόματα στις εικόνες είναι φανταστικά.
The school and the names in the pictures are fictional.

**Ο βοηθός AI: γράφετε τι θέλετε με απλά λόγια** · The AI assistant: you type what you want in plain language

![Ο βοηθός AI με ένα αίτημα για έκτακτο πρόγραμμα](native-windows/docs/images/05-assistant.png)

**Εβδομαδιαίο πρόγραμμα τμήματος** · Weekly timetable of a class

![Εβδομαδιαίο πρόγραμμα τμήματος](native-windows/docs/images/01-schedule-class.png)

**Συνολικό πρόγραμμα εκπαιδευτικών** · Timetable of all teachers

![Συνολικό πρόγραμμα εκπαιδευτικών](native-windows/docs/images/02-schedule-teachers.png)

**Εφημερίες: δίκαιη κατανομή του φορτίου** · Duty roster: the load is shared fairly

![Κατανομή εφημεριών ανά εκπαιδευτικό](native-windows/docs/images/03-duties.png)

**Περιορισμοί: διαθεσιμότητα ανά ημέρα και ώρα για κάθε εκπαιδευτικό** · Constraints: availability per day and period for each teacher

![Πλέγμα διαθεσιμότητας εκπαιδευτικού](native-windows/docs/images/04-constraints.png)

---

## Ελληνικά

### Με μια ματιά

- **Ο βοηθός AI το χειρίζεται για εσάς.** Συνδέετε τον λογαριασμό σας στο Codex και γράφετε ή υπαγορεύετε τι θέλετε. Ο βοηθός καταχωρίζει εκπαιδευτικούς, τμήματα, μαθήματα, αναθέσεις και περιορισμούς, και φτιάχνει το πρόγραμμα. **Δεν χρειάζεται να μάθετε την εφαρμογή ούτε να συμπληρώσετε φόρμες.**
- **Περιορισμοί και προτιμήσεις για όλους τους εκπαιδευτικούς, χωρίς όριο.** Η εφαρμογή δεν βάζει όριο στον αριθμό εκπαιδευτικών, τμημάτων ή κανόνων.
- **Εφημερίες αυτόματα και δίκαια.** Μοιράζει τις εφημερίες με βάση το πρόγραμμα, ώστε το φορτίο να ισορροπεί.
- **Έκτακτο πρόγραμμα** για την ημέρα που λείπουν εκπαιδευτικοί.
- **Για Γυμνάσιο και ημερήσιο Γενικό Λύκειο (ΓΕΛ).** Επιλέγετε τύπο σχολείου και η εφαρμογή φορτώνει τα μαθήματα και τις εβδομαδιαίες ώρες κάθε τάξης.
- **Όλα στον υπολογιστή σας.** Ο υπολογισμός του προγράμματος γίνεται τοπικά.

> **Νέο στην έκδοση 1.2.1: υποστήριξη ημερήσιου ΓΕΛ.** Δείτε τον [οδηγό ΓΕΛ 2026–2027](native-windows/docs/05-user-guides/gel.md).
>
> **Τι έχει δοκιμαστεί:** το Γυμνάσιο με δεδομένα πραγματικού σχολείου. Το ΓΕΛ με εικονικό σχολείο και στις τρεις τάξεις, όχι ακόμη σε πραγματικό Λύκειο. Τα εσπερινά ΓΕΛ και τα ΕΠΑΛ δεν υποστηρίζονται.

Αυτό το αποθετήριο περιέχει την **έκδοση για Windows**. Υπάρχει και έκδοση για macOS, που θα δημοσιευτεί αργότερα. Το περιβάλλον της εφαρμογής είναι στα ελληνικά.

### Ο βοηθός AI: το πρόγραμμα χωρίς χειροκίνητη δουλειά

Ο βοηθός είναι ο βασικός τρόπος χρήσης της εφαρμογής. Ανοίγει με το πορτοκαλί κουμπί ή με Ctrl+J, και του μιλάτε όπως θα μιλούσατε σε έναν συνάδελφο.

**Τι μπορείτε να του ζητήσετε, για παράδειγμα:**

- «Πρόσθεσε εκπαιδευτικό Παπαδόπουλο, μαθηματικός, 20 ώρες την εβδομάδα.»
- «Η Γεωργίου δεν μπορεί Δευτέρα πρώτη ώρα και θέλει ελεύθερη την Παρασκευή.»
- «Πρόσθεσε ανάθεση Νικολάου, Ιστορία, στο Γ2, δύο ώρες.»
- «Φτιάξε το εβδομαδιαίο πρόγραμμα.»
- «Μοίρασε τις εφημερίες.»
- «Αύριο θα λείπει ο Δημητρίου τις δύο πρώτες ώρες, βγάλε έκτακτο πρόγραμμα.»

**Τι κάνει μόνος του:**

- **Καταχωρίσεις από κείμενο, φωτογραφία ή αρχείο.** Του δίνετε μια φωτογραφία ή ένα αρχείο με τις αναθέσεις (Excel, Word, PDF) ή τη διεύθυνση της ιστοσελίδας του σχολείου, και περνά τα στοιχεία στην εφαρμογή. Όπου κάτι δεν είναι σαφές, ρωτά.
- **Περιορισμούς και προτιμήσεις** από απλή περιγραφή, χωρίς να ψάχνετε σε μενού.
- **Δημιουργία και βελτίωση** του εβδομαδιαίου προγράμματος, έκτακτο πρόγραμμα και εφημερίες.
- **Απαντήσεις σε ερωτήσεις** για το πρόγραμμα, όπως πόσες ώρες έχει ένας εκπαιδευτικός ή πού υπάρχουν κενά.

**Ο έλεγχος μένει σε εσάς.** Πριν από κάθε σημαντική αλλαγή ο βοηθός δείχνει τι πρόκειται να κάνει και περιμένει την έγκρισή σας. Η εφαρμογή ελέγχει κάθε αλλαγή με τους κανόνες του σχολείου πριν την αποθηκεύσει.

Μπορείτε να υπαγορεύσετε αντί να πληκτρολογείτε, και προαιρετικά να στέλνετε εντολές από το κινητό μέσω Telegram.

**Τι χρειάζεται ο βοηθός:** εγκατεστημένο το Codex και σύνδεση με δικό σας λογαριασμό. Η εφαρμογή δεν περιλαμβάνει συνδρομή AI. Όποιος προτιμά μπορεί να κάνει τα πάντα και χειροκίνητα, από τις οθόνες της εφαρμογής, χωρίς τον βοηθό.

### Περιορισμοί και προτιμήσεις, χωρίς όριο

Κάθε εκπαιδευτικός μπορεί να έχει όσους περιορισμούς και προτιμήσεις χρειάζεται, και η εφαρμογή δεν περιορίζει τον αριθμό των εκπαιδευτικών. Κάθε κανόνας ορίζεται είτε ως **υποχρεωτικός** είτε ως **προτίμηση με βάρος**, ώστε το πρόγραμμα να σέβεται πρώτα τα απαραίτητα και μετά όσο περισσότερες επιθυμίες γίνεται.

Ενδεικτικά υποστηρίζονται:

- μη διαθέσιμες ώρες και ημέρες, ελεύθερη ημέρα, αποφυγή συγκεκριμένων ωρών
- να αρχίζει συγκεκριμένη ώρα ή να φεύγει νωρίς
- κενά και συνεχόμενες ώρες, ελάχιστες και ακριβείς ώρες ανά ημέρα
- συνδιδασκαλίες, και εκπαιδευτικοί που δεν πρέπει να διδάσκουν μαζί
- μάθημα σε συγκεκριμένη αίθουσα, εργαστήρια, διαθεσιμότητα αιθουσών
- διαδοχή μαθημάτων, ομάδες και εναλλαγές τμημάτων, κοινή ώρα λήξης σχολείου

Στο ΓΕΛ, οι ομάδες προσανατολισμού, ξένης γλώσσας και Θρησκευτικών ή Ηθικής μπορούν να περιέχουν μαθητές από διαφορετικά τμήματα.

Όταν οι κανόνες δεν μπορούν να ικανοποιηθούν όλοι μαζί, η εφαρμογή εξηγεί ποιος κανόνας εμποδίζει τη λύση.

### Εφημερίες

Η εφαρμογή **φτιάχνει μόνη της το πρόγραμμα εφημεριών**:

- ορίζετε τα πόστα και, αν θέλετε, σπαστές βάρδιες
- επιλέγει μόνο εκπαιδευτικούς που βρίσκονται στο σχολείο εκείνη την ημέρα, σύμφωνα με το ωρολόγιο πρόγραμμα
- κανείς δεν παίρνει πάνω από μία εφημερία την ημέρα
- μοιράζει το φορτίο δίκαια, δίνοντας κάθε φορά την εφημερία σε όποιον έχει τις λιγότερες
- μπορείτε να εξαιρέσετε εκπαιδευτικούς και να αλλάξετε χειροκίνητα οποιαδήποτε ανάθεση
- εξάγονται σε Excel και σε ημερολόγιο (ICS) μαζί με τα μαθήματα

### Τι άλλο κάνει

- **Εβδομαδιαίο πρόγραμμα:** η πρόταση εμφανίζεται πριν αποθηκευτεί, και τη δέχεστε ή την απορρίπτετε.
- **Έκτακτο πρόγραμμα:** αναπληρώσεις για μία ημέρα όταν απουσιάζουν εκπαιδευτικοί ή δεν είναι διαθέσιμες αίθουσες.
- **Χειροκίνητη επεξεργασία:** μετακινήσεις και ανταλλαγές ωρών με έλεγχο των υποχρεωτικών κανόνων, αναίρεση και επανάληψη.
- **Live:** ποιος διδάσκει πού αυτή τη στιγμή.
- **Αποθηκευμένα προγράμματα** με επαναφορά, και **έλεγχος** των δεδομένων πριν τη δημιουργία.
- **Εξαγωγές:** Excel, PDF, HTML, ημερολόγιο (ICS), FET και aSc XML.
- **[Σύγκριση OR-Tools και FET](native-windows/docs/05-user-guides/fet.md)** με προεπισκόπηση εισαγωγής, αντίγραφο ασφαλείας, ανάκτηση λυμένου προγράμματος και επιλογή ανάμεσα σε δύο ελεγμένες λύσεις για συμβατά σχολεία. Η επίλυση με FET απαιτεί εξωτερικό FET CLI 7.x.

Ο υπολογισμός του προγράμματος γίνεται με το Google OR-Tools.

### Τι χρειάζεται

- Windows 10 ή 11, 64-bit (x64). Σε Windows ARM τρέχει μέσω της εξομοίωσης x64.
- Δεν χρειάζεται εγκατάσταση Python ή .NET· η εφαρμογή τα περιέχει.
- Για τον βοηθό AI: εγκατεστημένο το Codex και δικός σας λογαριασμός.

### Εγκατάσταση

1. Κατεβάστε το αρχείο ZIP από τη σελίδα **Releases** του αποθετηρίου.
2. Αποσυμπιέστε το σε δικό του φάκελο με σύντομη διαδρομή, π.χ. `C:\SchoolAI`, ώστε να μην ξεπεραστεί το όριο μήκους διαδρομής των Windows.
3. Ανοίξτε το `SchoolScheduleAI.exe`.

Η εφαρμογή δεν έχει ακόμη ψηφιακή υπογραφή. Την πρώτη φορά τα Windows μπορεί να δείξουν την προειδοποίηση «Τα Windows προστάτευσαν τον υπολογιστή σας». Επιλέξτε **Περισσότερες πληροφορίες** και μετά **Εκτέλεση οπωσδήποτε**.

Η πρώτη εκκίνηση ξεκινά με κενό σχολείο. Αν έχετε αρχείο σχολείου (JSON), το εισάγετε από τις **Ρυθμίσεις**.

### Δεδομένα και ιδιωτικότητα

- Τα δεδομένα του σχολείου αποθηκεύονται μόνο στον υπολογιστή σας, στον φάκελο `%LOCALAPPDATA%\SchoolScheduleAI`.
- Η δημιουργία προγράμματος, οι εφημερίες και οι εξαγωγές λειτουργούν χωρίς σύνδεση στο διαδίκτυο.
- **Όταν χρησιμοποιείτε τον βοηθό AI, το αίτημά σας και τα στοιχεία του σχολείου που χρειάζονται για να απαντηθεί στέλνονται στην υπηρεσία του Codex**, μέσω του δικού σας λογαριασμού. Αν αυτό δεν είναι αποδεκτό για το σχολείο σας, χρησιμοποιήστε την εφαρμογή χωρίς τον βοηθό.
- Η αποστολή μέσω Telegram είναι προαιρετική και χρειάζεται δικό σας bot.

### Για προγραμματιστές

| Φάκελος | Περιεχόμενο |
|---|---|
| `native-windows/src` | Η εφαρμογή Windows (C#, .NET 10, Avalonia). |
| `native-windows/runtime` | Η μηχανή προγράμματος σε Python: επιλυτής, εισαγωγές, εξαγωγές, βοηθός. |
| `native-windows/scripts` | Scripts για build, πακετάρισμα και επαλήθευση. |
| `native-windows/tests` | Έλεγχοι της εφαρμογής και της μηχανής. |
| `native-windows/docs` | Τεκμηρίωση: αρχιτεκτονική, οδηγός χρήσης, οδηγός εγκατάστασης. |

Για build χρειάζονται Windows 10/11, .NET 10 SDK και Python 3.12 x64 με τον launcher `py`:

```powershell
cd native-windows
.\scripts\Build-Windows.ps1
.\scripts\Verify-Windows.ps1
.\dist\SchoolScheduleAI-win-x64\SchoolScheduleAI.exe
```

Περισσότερα στο [native-windows/README.md](native-windows/README.md) και στον [οδηγό εγκατάστασης](native-windows/docs/08-documentation/setup-guide.md).

### Άδεια

Το School Schedule AI είναι **ιδιόκτητο λογισμικό**. © 2026. Με επιφύλαξη παντός δικαιώματος.

Μπορείτε να χρησιμοποιείτε δωρεάν την επίσημη εφαρμογή για το πρόγραμμα του σχολείου σας. **Δεν επιτρέπεται** η αντιγραφή, η τροποποίηση, η αναδιανομή ή η χρήση του κώδικα σε άλλα έργα χωρίς γραπτή άδεια. Οι πλήρεις όροι βρίσκονται στο αρχείο [LICENSE](LICENSE).

Η απαγόρευση αφορά μόνο τον κώδικα του School Schedule AI. Το λογισμικό τρίτων που περιέχει το πακέτο, όπως οι βιβλιοθήκες ανάγνωσης φωτογραφιών HEIC, αντιγράφεται ελεύθερα με τους δικούς του όρους· δείτε το [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

---

## English

### At a glance

- **The AI assistant runs it for you.** You connect your Codex account and type or dictate what you want. The assistant enters teachers, classes, subjects, teaching assignments and constraints, and builds the timetable. **You do not need to learn the app or fill in forms.**
- **Constraints and preferences for every teacher, with no limit.** The app sets no limit on the number of teachers, classes or rules.
- **Duty rosters, automatic and fair.** It allocates supervision duties from the timetable so that the load is balanced.
- **Emergency timetable** for a day when teachers are absent.
- **For Gymnasio and daytime General Lyceum (GEL).** You choose the school type and the app loads the subjects and weekly hours of each grade.
- **Everything on your own computer.** The timetable is computed locally.

> **New in version 1.2.1: support for the daytime General Lyceum (GEL).** See the [2026–2027 GEL guide (in Greek)](native-windows/docs/05-user-guides/gel.md).
>
> **What has been tested:** Gymnasio with data from a real school. GEL with a synthetic school covering all three grades, not yet in a real Lyceum. Evening GEL and vocational schools (EPAL) are not supported.

This repository contains the **Windows version**. A macOS version also exists and will be published later. The app's interface is in Greek.

### The AI assistant: a timetable without manual work

The assistant is the main way to use the app. It opens with the orange button or Ctrl+J, and you talk to it as you would to a colleague.

**Examples of what you can ask (in Greek):**

- "Add teacher Papadopoulos, mathematics, 20 hours a week."
- "Georgiou cannot teach first period on Monday and wants Friday free."
- "Add an assignment: Nikolaou, History, class C2, two hours."
- "Build the weekly timetable."
- "Allocate the duty roster."
- "Tomorrow Dimitriou is absent for the first two periods, produce an emergency timetable."

**What it does on its own:**

- **Data entry from text, a photo or a file.** Give it a photo or a file with the teaching assignments (Excel, Word, PDF), or the address of the school's website, and it enters the data into the app. Where something is unclear, it asks.
- **Constraints and preferences** from a plain description, with no menus to search.
- **Creating and improving** the weekly timetable, the emergency timetable and the duty roster.
- **Answers to questions** about the timetable, such as how many hours a teacher has or where the gaps are.

**You stay in control.** Before any significant change the assistant shows what it is about to do and waits for your approval. The app checks every change against the school's rules before saving it.

You can dictate instead of typing, and optionally send commands from your phone through Telegram.

**What the assistant needs:** Codex installed and a sign-in with your own account. The app does not include an AI subscription. Everything can also be done by hand, from the app's screens, without the assistant.

### Constraints and preferences, with no limit

Every teacher can have as many constraints and preferences as needed, and the app does not limit the number of teachers. Each rule is set either as **mandatory** or as a **weighted preference**, so the timetable respects the essentials first and then as many wishes as possible.

Supported rules include:

- unavailable periods and days, a free day, periods to avoid
- starting at a given period or leaving early
- gaps and consecutive periods, minimum and exact hours per day
- co-teaching, and teachers who must not teach together
- a lesson in a specific room, laboratories, room availability
- lesson order, class groups and rotations, a common end time for the school

In a GEL, groups for orientation subjects, foreign languages and Religious Education or Ethics can include pupils from different classes.

When the rules cannot all be satisfied together, the app explains which rule is blocking a solution.

### Duty rosters

The app **builds the duty roster by itself**:

- you define the duty posts and, if you wish, split shifts
- it picks only teachers who are at school that day, according to the timetable
- nobody gets more than one duty a day
- it shares the load fairly, each time giving the duty to whoever has the fewest
- you can exclude teachers and change any assignment by hand
- rosters export to Excel and to a calendar (ICS) together with the lessons

### What else it does

- **Weekly timetable:** the proposal is shown before it is saved, and you accept or reject it.
- **Emergency timetable:** one-day cover plans when teachers are absent or rooms are unavailable.
- **Manual editing:** moves and swaps with checks on the mandatory rules, undo and redo.
- **Live view:** who is teaching where right now.
- **Saved timetables** with restore, and **data validation** before a timetable is created.
- **Exports:** Excel, PDF, HTML, calendar (ICS), FET and aSc XML.
- **[OR-Tools and FET comparison](native-windows/docs/05-user-guides/fet.md)** with import preview, a verified school backup, solved timetable import and a choice of validated solutions for compatible schools. Solving with FET requires a separate FET CLI 7.x installation.

The timetable is computed with Google OR-Tools.

### Requirements

- Windows 10 or 11, 64-bit (x64). On Windows ARM it runs through x64 emulation.
- No Python or .NET installation is needed; the app includes them.
- For the AI assistant: Codex installed and your own account.

### Installation

1. Download the ZIP file from the repository's **Releases** page.
2. Extract it into a folder of its own with a short path, such as `C:\SchoolAI`, so that the Windows path length limit is not exceeded.
3. Open `SchoolScheduleAI.exe`.

The app is not code-signed yet. The first time, Windows may show the "Windows protected your PC" warning. Choose **More info** and then **Run anyway**.

The first launch starts with an empty school. If you have a school file (JSON), import it from **Settings** (Ρυθμίσεις).

### Data and privacy

- School data is stored only on your computer, in `%LOCALAPPDATA%\SchoolScheduleAI`.
- Creating timetables, duty rosters and exports works offline.
- **When you use the AI assistant, your request and the school data needed to answer it are sent to the Codex service**, through your own account. If that is not acceptable for your school, use the app without the assistant.
- Sending through Telegram is optional and needs your own bot.

### For developers

| Folder | Contents |
|---|---|
| `native-windows/src` | The Windows app (C#, .NET 10, Avalonia). |
| `native-windows/runtime` | The scheduling engine in Python: solver, imports, exports, assistant. |
| `native-windows/scripts` | Build, packaging and verification scripts. |
| `native-windows/tests` | Tests for the app and the engine. |
| `native-windows/docs` | Documentation: architecture, user guide, setup guide. |

Building requires Windows 10/11, the .NET 10 SDK and Python 3.12 x64 with the `py` launcher:

```powershell
cd native-windows
.\scripts\Build-Windows.ps1
.\scripts\Verify-Windows.ps1
.\dist\SchoolScheduleAI-win-x64\SchoolScheduleAI.exe
```

More in [native-windows/README.md](native-windows/README.md) (in Greek) and in the [setup guide](native-windows/docs/08-documentation/setup-guide.md).

### License

School Schedule AI is **proprietary software**. © 2026. All rights reserved.

You may use the official app free of charge for your school's timetable. Copying, modifying, redistributing or reusing the code in other projects is **not permitted** without written permission. The full terms are in [LICENSE](LICENSE).

The restriction covers only School Schedule AI's own code. The third-party software in the package, such as the libraries that read HEIC photos, may be copied freely under its own terms; see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
