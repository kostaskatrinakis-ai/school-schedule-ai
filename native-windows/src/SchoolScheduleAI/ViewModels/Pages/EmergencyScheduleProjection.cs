using System.Text.Json.Nodes;

namespace SchoolScheduleAI.ViewModels.Pages;

public sealed record EmergencyLessonPresentation(string SubjectId, string SubjectName, string Text);

public sealed record EmergencyDayRow(string Id, string Name, IReadOnlyDictionary<int, string> Cells)
{
    public IReadOnlyDictionary<int, IReadOnlyList<EmergencyLessonPresentation>> Lessons { get; init; }
        = new Dictionary<int, IReadOnlyList<EmergencyLessonPresentation>>();
    public int LastTeachingPeriod => Cells.Keys.DefaultIfEmpty(0).Max();
}

/// <summary>Projects simultaneous teaching groups into one real-section/period cell.</summary>
public static class EmergencyScheduleProjection
{
    public static IReadOnlyList<EmergencyDayRow> Rows(JsonObject school, JsonObject plan, string scope, bool compact)
    {
        var absentSections = Ids(plan["absent_section_ids"]);
        var absentTeachers = Ids(plan["absent_teacher_ids"]);
        var sections = ScheduleData.Objects(school["sections"]).ToDictionary(s => ScheduleData.S(s, "id"));
        var requirements = ScheduleData.Objects(school["teaching_requirements"]).ToDictionary(r => ScheduleData.S(r, "id"));
        var cells = new Dictionary<string, Dictionary<int, List<EmergencyLessonPresentation>>>();
        foreach (var assignment in ScheduleData.Objects(plan["repaired_schedule"]?["scheduled_assignments"]))
        {
            if (!requirements.TryGetValue(ScheduleData.S(assignment, "requirement_id"), out var requirement)) continue;
            var sectionId = ScheduleData.S(requirement, "section_id");
            sections.TryGetValue(sectionId, out var section);
            var gelGroup = ScheduleData.IsGelGroup(school, section);
            var members = section?["member_section_ids"] as JsonArray;
            var expanded = members is { Count: > 0 } ? members.Select(id => id!.ToString()).ToArray() : [sectionId];
            var present = expanded.Where(id => !absentSections.Contains(id) &&
                (!gelGroup || ScheduleData.SectionContains(school, sectionId, id))).ToArray();
            if (present.Length == 0) continue;
            var groupName = gelGroup ? ScheduleData.Name(school, "sections", sectionId) : "";
            var subjectId = ScheduleData.S(requirement, "subject_id");
            var subject = ScheduleData.Name(school, "subjects", subjectId);
            foreach (var entry in ScheduleData.Objects(assignment["entries"]))
            {
                if (ScheduleData.S(entry["slot"], "day") != ScheduleData.S(plan, "day")) continue;
                var period = ScheduleData.I(entry["slot"], "period");
                var teacherId = ScheduleData.S(entry, "teacher_id", ScheduleData.S(requirement, "teacher_id"));
                if (scope == "teacher")
                {
                    var sectionName = members is { Count: > 0 }
                        ? string.Join(" + ", present.Select(id => ScheduleData.Name(school, "sections", id)))
                        : ScheduleData.Name(school, "sections", sectionId);
                    if (gelGroup) sectionName = $"{groupName} ({sectionName})";
                    var text = compact ? sectionName : sectionName + "\n" + subject;
                    var lesson = new EmergencyLessonPresentation(subjectId, subject, text);
                    if (!absentTeachers.Contains(teacherId)) Add(teacherId, period, lesson);
                    // Version 2 null means support was removed for this occurrence.
                    var coTeacher = ScheduleData.S(entry, "co_teacher_id");
                    if (ScheduleData.I(plan, "format_version", 1) < 2 && coTeacher.Length == 0)
                        coTeacher = ScheduleData.S(requirement, "co_teacher_id");
                    if (coTeacher.Length > 0 && !absentTeachers.Contains(coTeacher)) Add(coTeacher, period, lesson);
                }
                else
                {
                    var text = compact ? subject : subject + "\n" + ScheduleData.Name(school, "teachers", teacherId);
                    if (gelGroup) text = groupName + "\n" + text;
                    if (section is not null && ScheduleData.B(section, "is_teaching_group"))
                    {
                        var counts = section["member_student_counts"] as JsonObject;
                        var detail = present.Order().Where(id => ScheduleData.I(counts, id) > 0)
                            .Select(id => $"{ScheduleData.Name(school, "sections", id)}: {ScheduleData.I(counts, id)} μαθητές" +
                                (section["member_student_numbers"]?[id] is JsonArray numbers ? " [" + PupilNumberLabel.Format(numbers.Select(n => n!.GetValue<int>())) + "]" : "")).ToArray();
                        text += "\n" + (detail.Length > 0 ? string.Join(", ", detail)
                            : string.Join(" + ", present.Select(id => ScheduleData.Name(school, "sections", id))));
                    }
                    var lesson = new EmergencyLessonPresentation(subjectId, subject, text);
                    foreach (var id in present) Add(id, period, lesson);
                }
            }
        }
        var entities = ScheduleData.Choices(school, scope == "teacher" ? "teachers" : "sections")
            .Where(entity => cells.ContainsKey(entity.Id));
        if (scope == "teacher") entities = entities.OrderBy(entity => entity.Name, StringComparer.CurrentCulture);
        else entities = entities.Where(entity => !ScheduleData.B(sections[entity.Id], "is_teaching_group"));
        return entities.Select(entity => new EmergencyDayRow(entity.Id, entity.Name,
            cells[entity.Id].ToDictionary(pair => pair.Key,
                pair => string.Join(compact ? " / " : "\n• ", pair.Value.Select(lesson => lesson.Text))))
            { Lessons = cells[entity.Id].ToDictionary(pair => pair.Key,
                pair => (IReadOnlyList<EmergencyLessonPresentation>)pair.Value) }).ToArray();

        void Add(string id, int period, EmergencyLessonPresentation lesson)
        {
            if (!cells.TryGetValue(id, out var periods)) cells[id] = periods = new();
            if (!periods.TryGetValue(period, out var values)) periods[period] = values = [];
            if (!values.Contains(lesson)) values.Add(lesson);
        }
    }

    private static HashSet<string> Ids(JsonNode? node) => node is JsonArray array
        ? array.Where(id => id is not null).Select(id => id!.ToString()).ToHashSet() : [];
}
