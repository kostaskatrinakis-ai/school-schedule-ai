"""Independent weight experiments in the selected emergency day's real horizon."""
from types import SimpleNamespace
from src.domain.results import EmergencyPlan
from src.services.emergency_workflow import checked_plan,generate_emergency
from src.services.emergency_occurrences import weekly_overlay

def selected_plan(data,plan_id):
    if plan_id is None:return None
    plan=next((p for p in data.emergency_plans if p.id==plan_id),None)
    if plan is None:raise ValueError('Το επιλεγμένο έκτακτο δεν υπάρχει.')
    return checked_plan(data,plan)

def full_schedule(data,plan=None):
    return weekly_overlay(data,plan.day.value,plan.repaired_schedule.entries()) if plan else data.base_schedule

def experiment(data,weights,locked_ids,seconds,plan=None):
    if plan is None:
        from src.services.constraint_weight_recommendations import simulate
        schedule,status=simulate(data,weights,locked_ids,seconds)
        return schedule,status,None
    if locked_ids:raise ValueError('Το κλείδωμα ολόκληρων καθηγητών αφορά το κανονικό εβδομαδιαίο πρόγραμμα.')
    trial=data.model_copy(deep=True)
    for rule in trial.constraints:
        if rule.id in weights:
            if rule.is_hard or not rule.is_enabled:raise ValueError('Η προσαρμογή αφορά μόνο ενεργές προτιμήσεις.')
            rule.weight=weights[rule.id]
    response=generate_emergency(dict(day=plan.day.value,absent_teacher_ids=plan.absent_teacher_ids,
        absent_teacher_periods=plan.absent_teacher_periods, allow_day_extension=plan.allow_day_extension, target_date=plan.target_date,
        absent_section_ids=plan.absent_section_ids,unavailable_room_ids=plan.unavailable_room_ids,
        solver_workers=1,time_budget_seconds=seconds),SimpleNamespace(data=trial),save=False)
    if response.get('status')!='ok':return None,response.get('solver_status','UNKNOWN'),None
    candidate=checked_plan(trial,EmergencyPlan.model_validate(response['emergency_plan']))
    candidate.id=plan.id;candidate.feedback_history=list(plan.feedback_history)
    return full_schedule(trial,candidate),candidate.solver_status,candidate
