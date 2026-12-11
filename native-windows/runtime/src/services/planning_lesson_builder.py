from src.data_models import PlanningLesson, SchoolScheduleInput
from src.teaching_group_logic import (
    build_section_name_by_id,
    build_sections_by_id,
    occupied_section_ids_for_requirement,
    parallel_group_key_for_requirement,
)


def build_planning_lessons(input_data: SchoolScheduleInput) -> list[PlanningLesson]:
    input_data.sync_core_from_legacy()
    subject_is_lab = {subject.id: bool(subject.is_lab) for subject in input_data.subjects}
    sections_by_id = build_sections_by_id(input_data.sections)
    section_name_by_id = build_section_name_by_id(input_data.sections)
    lessons: list[PlanningLesson] = []
    for requirement in input_data.teaching_requirements:
        occupied_section_ids = occupied_section_ids_for_requirement(
            requirement,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )
        parallel_group_id = parallel_group_key_for_requirement(
            requirement,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )
        for hour_index in range(int(requirement.hours_per_week)):
            lessons.append(
                PlanningLesson(
                    id=f"{requirement.id}__{hour_index + 1}",
                    requirement_id=requirement.id,
                    teacher_id=requirement.teacher_id,
                    subject_id=requirement.subject_id,
                    section_id=requirement.section_id,
                    occupied_section_ids=list(occupied_section_ids),
                    parallel_group_id=parallel_group_id,
                    room_required=bool(requirement.room_id),
                    lab_required=bool(subject_is_lab.get(requirement.subject_id)),
                )
            )
    return lessons
