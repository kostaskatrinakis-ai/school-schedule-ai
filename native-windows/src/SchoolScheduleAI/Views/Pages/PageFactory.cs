using Avalonia.Controls;
using SchoolScheduleAI.Services;

namespace SchoolScheduleAI.Views.Pages;

public static class PageFactory
{
    public static Control Create(string key, AppServices services) => key switch
    {
        "sections" => new DataCollectionPage(services, "Τμήματα & Δομή", "sections", "bulk-save-sections",
            ["id", "name", "grade", "count", "responsible_teacher_id", "is_teaching_group", "member_section_ids", "parallel_group_id", "group_subject_ids"]),
        "teachers" => new DataCollectionPage(services, "Εκπαιδευτικοί", "teachers", "bulk-save-teachers",
            ["id", "name", "specialty", "max_weekly_hours", "is_special_education"]),
        "subjects" => new DataCollectionPage(services, "Μαθήματα", "subjects", "bulk-save-subjects",
            ["id", "name", "is_lab", "required_room_id"]),
        "curriculum" => new DataCollectionPage(services, "Αναθέσεις", "teaching_requirements", "bulk-save-assignments",
            ["id", "teacher_id", "subject_id", "section_id", "hours_per_week", "assignment_type", "is_co_teaching", "co_teacher_id", "room_id"]),
        "constraints" => new DataCollectionPage(services, "Περιορισμοί", "constraints", "bulk-save-constraints",
            ["id", "scope", "constraint_type", "teacher_id", "subject_id", "section_id", "room_id", "day", "period", "periods", "weight", "is_hard", "max_period", "desired_gaps", "max_weekly_gaps", "max_hours", "min_hours", "target_hours", "min_days_apart"]),
        "live" => new LivePage(services),
        "schedule" => new SchedulePage(services),
        "emergency" => new EmergencyPage(services),
        "archives" => new ArchivesPage(services),
        "duties" => new DutiesPage(services),
        "validation" => new ValidationPage(services),
        "settings" => new SettingsPage(services),
        _ => new LivePage(services)
    };
}
