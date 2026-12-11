"""Synchronize a primary subject with the complementary subjects in two groups."""
from collections import defaultdict

from src.services.teaching_rotation import rotation_groups


def add_rotation_constraints(model, payload, lessons, lesson_vars, num_days, num_periods):
    requirements = {row.id: row for row in payload.teaching_requirements}
    lesson_requirements = {row.id: requirements[row.requirement_id] for row in lessons}
    variables = defaultdict(list)
    for (lesson_id, day, period, _room), var in lesson_vars.items():
        requirement = lesson_requirements[lesson_id]
        variables[(requirement.section_id, requirement.subject_id, day, period)].append(var)
    for sections in rotation_groups(payload).values():
        config = sections[0].rotation
        primary = config.primary_subject_id
        for day in range(num_days):
            for period in range(num_periods):
                # At most one group has Informatics (or the configured primary).
                # Complete rotations retain equal group activity. In incomplete
                # rotations an empty partner position is not a lesson or supervision.
                primary_vars = [var for section in sections
                                for var in variables[(section.id, primary, day, period)]]
                model.Add(sum(primary_vars) <= 1)
                if config.separate_primary_hours and period + 1 < num_periods:
                    for section in sections:
                        adjacent = (variables[(section.id, primary, day, period)] +
                                    variables[(section.id, primary, day, period + 1)])
                        model.Add(sum(adjacent) <= 1)
