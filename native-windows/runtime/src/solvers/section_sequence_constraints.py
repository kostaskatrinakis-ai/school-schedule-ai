"""CP-SAT constraint for a whole sequence, not independent adjacent pairs."""
from src.services.section_subject_sequence import sequence_starts


def add_section_sequence(model, data, rule, requirement_working):
    days = [day.value for day in data.schedule_frame.days]
    choices = []
    for day, start in sequence_starts(data, rule):
        di = days.index(day)
        pick = model.NewBoolVar(f'{rule.id}_sequence_{di}_{start}')
        for offset, rid in enumerate(rule.sequence_requirement_ids):
            model.Add(pick <= requirement_working(rid, di, start - 1 + offset))
        choices.append(pick)
    if rule.is_hard:
        model.Add(sum(choices) == 1)
        return []
    missing = model.NewBoolVar(f'{rule.id}_sequence_missing')
    model.Add(sum(choices) + missing == 1)
    return [rule.weight * missing]
