using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;

namespace SchoolScheduleAI.Views.Pages;

internal static class LessonSequenceData
{
    internal const string Type = "section_subject_sequence";
    private static readonly string[] LanguageSuffixes = ["_FR", "_DE", "_EN", "_IT", "_ES"];
    private static readonly HashSet<string> LanguageSubjects = ["2LANG_GYM", "FR_GYM", "DE_GYM"];
    internal static string[] Ids(JsonObject rule) => (rule["sequence_requirement_ids"] as JsonArray ?? [])
        .Select(value => value?.ToString() ?? "").ToArray();

    internal static bool AppliesToSection(JsonObject school, JsonObject requirement, string sectionId)
    {
        var requiredSection = ScheduleData.S(requirement, "section_id");
        if (sectionId.Length == 0) return false;
        if (requiredSection == sectionId) return true;
        HashSet<string> Occupied(string id, HashSet<string> seen)
        {
            if (!seen.Add(id)) return [];
            var section = ScheduleData.Objects(school["sections"]).FirstOrDefault(s => ScheduleData.S(s, "id") == id);
            var members = (section?["member_section_ids"] as JsonArray ?? []).Select(m => m?.ToString() ?? "").Where(m => m.Length > 0).ToArray();
            if (members.Length == 0 && !ScheduleData.B(section, "is_teaching_group") && LanguageSuffixes.Any(suffix => id.EndsWith(suffix, StringComparison.Ordinal)))
            {
                var baseId = id[..^3];
                if (ScheduleData.Objects(school["sections"]).Any(s => ScheduleData.S(s, "id") == baseId))
                    return Occupied(baseId, seen);
            }
            return members.Length == 0 ? [id] : members.SelectMany(m => Occupied(m, seen)).ToHashSet();
        }
        return Occupied(requiredSection, []).Overlaps(Occupied(sectionId, []));
    }

    internal static EntityChoice[] Choices(JsonObject school, string sectionId)
    {
        var requirements = ScheduleData.Objects(school["teaching_requirements"])
            .Where(r => AppliesToSection(school, r, sectionId) && !IsShadowLanguageAssignment(school, r) && ScheduleData.I(r, "hours_per_week") > 0).ToArray();
        return requirements.Select(r =>
        {
            var subject = ScheduleData.S(r, "subject_id");
            var name = ScheduleData.Name(school, "subjects", subject);
            if (requirements.Count(other => ScheduleData.S(other, "subject_id") == subject) > 1)
            {
                name += " · " + ScheduleData.Name(school, "teachers", ScheduleData.S(r, "teacher_id"));
                name += " · " + ScheduleData.Name(school, "sections", ScheduleData.S(r, "section_id"));
                if (requirements.Count(other => ScheduleData.S(other, "subject_id") == subject &&
                    ScheduleData.S(other, "teacher_id") == ScheduleData.S(r, "teacher_id") &&
                    ScheduleData.S(other, "section_id") == ScheduleData.S(r, "section_id")) > 1)
                    name += " · " + ScheduleData.S(r, "id");
            }
            return new EntityChoice(ScheduleData.S(r, "id"), name);
        }).OrderBy(choice => choice.Name).ToArray();
    }

    private static bool IsShadowLanguageAssignment(JsonObject school, JsonObject requirement)
    {
        var sectionId = ScheduleData.S(requirement, "section_id");
        if (!LanguageSubjects.Contains(ScheduleData.S(requirement, "subject_id").ToUpperInvariant()) ||
            LanguageSuffixes.Any(suffix => sectionId.EndsWith(suffix, StringComparison.Ordinal))) return false;
        return ScheduleData.Objects(school["teaching_requirements"]).Any(other =>
            LanguageSubjects.Contains(ScheduleData.S(other, "subject_id").ToUpperInvariant()) &&
            LanguageSuffixes.Any(suffix => ScheduleData.S(other, "section_id") == sectionId + suffix));
    }

    internal static JsonObject EditableChanges(JsonObject rule)
    {
        // edit-record owns identity and metadata; never send id in its changes payload.
        var changes = new JsonObject();
        foreach (var key in new[] { "section_id", "sequence_requirement_ids", "day", "period", "is_hard", "is_enabled", "weight" })
            changes[key] = rule[key]?.DeepClone();
        return changes;
    }

    internal static string Describe(JsonObject school, JsonObject rule)
    {
        var sectionId = ScheduleData.S(rule, "section_id");
        var choices = Choices(school, sectionId).ToDictionary(c => c.Id, c => c.Name);
        var start = ScheduleData.I(rule, "period");
        var subjects = Ids(rule).Select((id, index) =>
            (start > 0 ? $"{start + index}η ώρα: " : $"{index + 1}ο: ") +
            (choices.TryGetValue(id, out var name) ? name : id.Length > 0 ? "Μη διαθέσιμη ανάθεση" : "Επίλεξε μάθημα"));
        var day = ScheduleData.S(rule, "day");
        return (sectionId.Length > 0 ? ScheduleData.Name(school, "sections", sectionId) : "Επίλεξε τμήμα") +
            " · Μία φορά την εβδομάδα · " + (day.Length > 0 ? ScheduleData.DayLabel(day) : "Οποιαδήποτε ημέρα") +
            " · " + (start > 0 ? "" : "Έναρξη σε ώρα που χωρά η σειρά · ") + string.Join(" → ", subjects) + " · Χωρίς ενδιάμεσο κενό";
    }

    internal static void Validate(JsonObject school, JsonObject rule)
    {
        var sectionId = ScheduleData.S(rule, "section_id");
        if (!ScheduleData.Objects(school["sections"]).Any(s => ScheduleData.S(s, "id") == sectionId))
            throw new InvalidOperationException("Επίλεξε το τμήμα στο οποίο θα γίνουν τα μαθήματα στη σειρά.");
        var ids = Ids(rule);
        if (ids.Length < 2) throw new InvalidOperationException("Πρόσθεσε τουλάχιστον δύο μαθήματα στη σειρά.");
        if (ids.Length > ScheduleData.Periods(school)) throw new InvalidOperationException("Η σειρά έχει περισσότερα μαθήματα από τις ώρες μιας ημέρας. Αφαίρεσε ένα μάθημα.");
        var requirements = ScheduleData.Objects(school["teaching_requirements"]).ToDictionary(r => ScheduleData.S(r, "id"));
        foreach (var id in ids)
        {
            if (id.Length == 0) throw new InvalidOperationException("Επίλεξε μάθημα σε κάθε θέση της σειράς.");
            if (!requirements.TryGetValue(id, out var requirement) || !AppliesToSection(school, requirement, sectionId) || IsShadowLanguageAssignment(school, requirement))
                throw new InvalidOperationException("Ένα μάθημα δεν ανήκει πλέον στις αναθέσεις του τμήματος. Επίλεξέ το ξανά.");
            if (ids.Count(value => value == id) > ScheduleData.I(requirement, "hours_per_week"))
                throw new InvalidOperationException("Το μάθημα «" + ScheduleData.Name(school, "subjects", ScheduleData.S(requirement, "subject_id")) + "» εμφανίζεται περισσότερες φορές από τις εβδομαδιαίες ώρες της ανάθεσής του.");
        }
        var day = ScheduleData.S(rule, "day");
        if (day.Length > 0 && !ScheduleData.Days(school).Contains(day)) throw new InvalidOperationException("Επίλεξε ημέρα από το τρέχον ωράριο του σχολείου.");
        if (rule["period"] is not null && (!int.TryParse(rule["period"]!.ToString(), out var start) || start < 1 || start + ids.Length - 1 > ScheduleData.Periods(school)))
            throw new InvalidOperationException("Η σειρά δεν χωρά από την ώρα έναρξης που επέλεξες. Διάλεξε νωρίτερη ώρα ή «Οποιαδήποτε ώρα».");
    }

    internal static bool SameRule(JsonObject existing, JsonObject rule)
    {
        if (ScheduleData.S(existing, "constraint_type") != Type) return false;
        return ScheduleData.S(existing, "section_id") == ScheduleData.S(rule, "section_id") &&
            Ids(existing).SequenceEqual(Ids(rule)) && ScheduleData.S(existing, "day") == ScheduleData.S(rule, "day") &&
            ScheduleData.S(existing, "period") == ScheduleData.S(rule, "period") &&
            (!existing.ContainsKey("is_hard") || ScheduleData.B(existing, "is_hard")) == (!rule.ContainsKey("is_hard") || ScheduleData.B(rule, "is_hard")) &&
            (!existing.ContainsKey("is_enabled") || ScheduleData.B(existing, "is_enabled")) == (!rule.ContainsKey("is_enabled") || ScheduleData.B(rule, "is_enabled")) &&
            ScheduleData.I(existing, "weight", 10) == ScheduleData.I(rule, "weight", 10);
    }
}
