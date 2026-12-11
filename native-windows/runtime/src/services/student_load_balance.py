"""Daily student targets from actual staffed coverage, not missing curriculum."""
from src.teaching_group_logic import build_sections_by_id, effective_section_hours
from src.solvers.common import assignment_shadow_ids


def student_daily_targets(data):
    sections=build_sections_by_id(data.sections)
    shadow=assignment_shadow_ids(data)
    requirements=[r for r in data.teaching_requirements if r.id not in shadow]
    count=len(data.schedule_frame.days)
    return {s.id: min(data.schedule_frame.periods_per_day,
                     effective_section_hours(s.id, requirements, sections)//count)
            for s in data.sections if not s.is_teaching_group} if count else {}


def student_shortfall_report(data, student_rows):
    targets=student_daily_targets(data)
    return [{'id':row['id'], 'name':row['name'], 'target':targets[row['id']],
             'daily_loads':row['daily_loads'],
             'shortfall_squared':sum(max(0,targets[row['id']]-v)**2
                                    for v in row['daily_loads'].values())}
            for row in student_rows if row['id'] in targets]
