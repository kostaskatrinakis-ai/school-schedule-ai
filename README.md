# School Schedule AI

**[Ελληνικά](#ελληνικά) · [English](#english)**

Εφαρμογή για τη δημιουργία εβδομαδιαίου ωρολογίου προγράμματος σχολείου.
A desktop app that builds the weekly timetable of a school.

---

## Ελληνικά

### Τι είναι

Το School Schedule AI φτιάχνει το εβδομαδιαίο ωρολόγιο πρόγραμμα ενός σχολείου. Δηλώνετε τμήματα, εκπαιδευτικούς, μαθήματα, αναθέσεις και περιορισμούς, και η εφαρμογή προτείνει πρόγραμμα που τους σέβεται. Είναι σχεδιασμένη για ελληνικά Γυμνάσια και Λύκεια, και το περιβάλλον της είναι στα ελληνικά.

Αυτό το αποθετήριο περιέχει την **έκδοση για Windows**. Υπάρχει και έκδοση για macOS, που θα δημοσιευτεί αργότερα.

### Τι κάνει

- **Εβδομαδιαίο πρόγραμμα:** δημιουργία και βελτίωση πρότασης, που τη βλέπετε πριν την αποδεχτείτε.
- **Έκτακτο πρόγραμμα:** αναπληρώσεις για μία ημέρα όταν απουσιάζουν εκπαιδευτικοί ή δεν είναι διαθέσιμες αίθουσες.
- **Περιορισμοί:** διαθεσιμότητα εκπαιδευτικών, κενά, αίθουσες, συνδιδασκαλίες, ομάδες και εναλλαγές τμημάτων.
- **Χειροκίνητη επεξεργασία** του προγράμματος, με έλεγχο ότι δεν παραβιάζονται οι υποχρεωτικοί κανόνες.
- **Εφημερίες**, **αποθηκευμένα προγράμματα** και **έλεγχος** των δεδομένων.
- **Εξαγωγές:** Excel, PDF, HTML, ημερολόγιο (ICS), FET και aSc XML.
- **Βοηθός AI (προαιρετικός):** αλλαγές με φυσική γλώσσα και εισαγωγή στοιχείων από φωτογραφίες ή έγγραφα.

Ο υπολογισμός του προγράμματος γίνεται τοπικά, στον υπολογιστή σας, με το Google OR-Tools.

### Τι χρειάζεται

- Windows 10 ή 11, 64-bit (x64). Σε Windows ARM τρέχει μέσω της εξομοίωσης x64.
- Δεν χρειάζεται εγκατάσταση Python ή .NET· η εφαρμογή τα περιέχει.

### Εγκατάσταση

1. Κατεβάστε το αρχείο ZIP από τη σελίδα **Releases** του αποθετηρίου, όταν υπάρχει διαθέσιμη έκδοση.
2. Αποσυμπιέστε το σε έναν φάκελο.
3. Ανοίξτε το `SchoolScheduleAI.exe`.

Η εφαρμογή δεν έχει ακόμη ψηφιακή υπογραφή. Την πρώτη φορά τα Windows μπορεί να δείξουν την προειδοποίηση «Τα Windows προστάτευσαν τον υπολογιστή σας». Επιλέξτε **Περισσότερες πληροφορίες** και μετά **Εκτέλεση οπωσδήποτε**.

Η πρώτη εκκίνηση ξεκινά με κενό σχολείο. Αν έχετε αρχείο σχολείου (JSON), το εισάγετε από τις **Ρυθμίσεις**.

### Δεδομένα και ιδιωτικότητα

- Τα δεδομένα του σχολείου αποθηκεύονται μόνο στον υπολογιστή σας, στον φάκελο `%LOCALAPPDATA%\SchoolScheduleAI`.
- Η δημιουργία προγράμματος και οι εξαγωγές λειτουργούν χωρίς σύνδεση στο διαδίκτυο.
- Ο βοηθός AI είναι προαιρετικός. Χρειάζεται εγκατεστημένο το Codex και σύνδεση με δικό σας λογαριασμό· όταν τον χρησιμοποιείτε, το αίτημά σας στέλνεται σε εκείνη την υπηρεσία.
- Η αποστολή μέσω Telegram είναι επίσης προαιρετική και χρειάζεται δικό σας bot.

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

Το School Schedule AI είναι **ιδιόκτητο λογισμικό**. © 2026 Konstantinos Katrinakis. Με επιφύλαξη παντός δικαιώματος.

Μπορείτε να χρησιμοποιείτε δωρεάν την επίσημη εφαρμογή για το πρόγραμμα του σχολείου σας. **Δεν επιτρέπεται** η αντιγραφή, η τροποποίηση, η αναδιανομή ή η χρήση του κώδικα σε άλλα έργα χωρίς γραπτή άδεια. Οι πλήρεις όροι βρίσκονται στο αρχείο [LICENSE](LICENSE) και οι άδειες του λογισμικού τρίτων στο [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

---

## English

### What it is

School Schedule AI builds the weekly timetable of a school. You enter classes, teachers, subjects, teaching assignments and constraints, and the app proposes a timetable that respects them. It is designed for Greek lower and upper secondary schools (Gymnasio and Lykeio), and its interface is in Greek.

This repository contains the **Windows version**. A macOS version also exists and will be published later.

### What it does

- **Weekly timetable:** create and improve a proposal, which you review before accepting it.
- **Emergency timetable:** one-day cover plans when teachers are absent or rooms are unavailable.
- **Constraints:** teacher availability, gaps, rooms, co-teaching, class groups and rotations.
- **Manual editing** of the timetable, with checks that mandatory rules are not broken.
- **Duty rosters**, **saved timetables** and **data validation**.
- **Exports:** Excel, PDF, HTML, calendar (ICS), FET and aSc XML.
- **AI assistant (optional):** changes in natural language, and data entry from photos or documents.

The timetable is computed locally, on your own computer, with Google OR-Tools.

### Requirements

- Windows 10 or 11, 64-bit (x64). On Windows ARM it runs through x64 emulation.
- No Python or .NET installation is needed; the app includes them.

### Installation

1. Download the ZIP file from the repository's **Releases** page, when a release is available.
2. Extract it into a folder.
3. Open `SchoolScheduleAI.exe`.

The app is not code-signed yet. The first time, Windows may show the "Windows protected your PC" warning. Choose **More info** and then **Run anyway**.

The first launch starts with an empty school. If you have a school file (JSON), import it from **Settings** (Ρυθμίσεις).

### Data and privacy

- School data is stored only on your computer, in `%LOCALAPPDATA%\SchoolScheduleAI`.
- Creating timetables and exporting them works offline.
- The AI assistant is optional. It needs Codex installed and a sign-in with your own account; when you use it, your request is sent to that service.
- Sending through Telegram is also optional and needs your own bot.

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

School Schedule AI is **proprietary software**. © 2026 Konstantinos Katrinakis. All rights reserved.

You may use the official app free of charge for your school's timetable. Copying, modifying, redistributing or reusing the code in other projects is **not permitted** without written permission. The full terms are in [LICENSE](LICENSE), and the licenses of third-party software are in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
