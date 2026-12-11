"""Bounded solver experiments; selected soft weights commit against their origin."""
import hashlib
import json
from copy import deepcopy

from src.data_models import SchoolScheduleInput, ReplanningRequest
from src.services.emergency_rule_audit import audit_registered_rules, rule_label
from src.services.schedule_quality import schedule_quality, hard_schedule_errors
from src.services.teacher_schedule_locks import locked_teacher_entries, lock_errors
from src.services.school_data_store import SchoolDataStore, SchoolDataError
from src.solvers.ortools_adapter import ORToolsSolverAdapter

VERSION=1


def origin_digest(data):
    return hashlib.sha256(json.dumps(data.model_dump(mode='json'),sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def measures(data,schedule):
    quality=schedule_quality(data,schedule)
    weekly={t.id:0 for t in data.teachers if any(t.id in {r.teacher_id,r.co_teacher_id} for r in data.teaching_requirements)}
    for row in quality['teacher_days']:
        if row['id'] in weekly:weekly[row['id']]+=row['gap_count']
    return dict(total_gaps=quality['teacher_gap_periods'],gap_range=max(weekly.values(),default=0)-min(weekly.values(),default=0),
        student_shortfall=quality['student_shortfall_squared'],student_load_range=quality['student_load_range_sum'],
        teacher_load_deviation=quality['teacher_load_deviation'])


def balance_key(data,measurement):
    if data.solver_rules.optimize_gap_fairness:
        return (measurement['student_shortfall'],measurement['gap_range'],measurement['total_gaps'],measurement['student_load_range'],measurement['teacher_load_deviation'])
    return (measurement['student_shortfall'],measurement['total_gaps'],measurement['gap_range'],measurement['student_load_range'],measurement['teacher_load_deviation'])


def simulate(data,weights,locked_ids=(),seconds=2):
    trial=data.model_copy(deep=True)
    trial.solver_rules.solver_workers=1
    trial.solver_rules.enforce_assignment_coverage=True
    for rule in trial.constraints:
        if rule.id in weights:
            if rule.is_hard or not rule.is_enabled:raise ValueError('Η προσαρμογή αφορά μόνο ενεργές προτιμήσεις.')
            rule.weight=weights[rule.id]
    locked=locked_teacher_entries(trial,trial.base_schedule,list(locked_ids))
    request=ReplanningRequest(base_schedule=trial.base_schedule,affected_day=trial.schedule_frame.days[0],
                             locked_entries=locked) if locked else None
    result=ORToolsSolverAdapter().solve(payload=trial,replanning_request=request,max_time_seconds=seconds)
    if not result.feasible:return None,result.status
    errors=hard_schedule_errors(trial,result.schedule)+lock_errors(data.base_schedule,result.schedule,locked_ids)
    if errors:return None,'INVALID_CANDIDATE'
    return result.schedule,result.status


def recommend_weights(data,*,locked_teacher_ids=(),max_probes=8,probe_seconds=2,emergency_plan_id=None):
    from src.services.weight_emergency_context import selected_plan,full_schedule,experiment
    plan=selected_plan(data,emergency_plan_id)
    before=measures(data,full_schedule(data,plan))
    receipt=dict(version=VERSION,origin_digest=origin_digest(data),locked_teacher_ids=list(locked_teacher_ids),emergency_plan_id=emergency_plan_id)
    if not plan and hard_schedule_errors(data,data.base_schedule):
        return dict(status='ok',saved=False,receipt=receipt,proposals=[],baseline=before,probes=[],
            messages=['Το τρέχον πρόγραμμα δεν είναι πλήρες και έγκυρο. Η αλλαγή βάρους δεν χαλαρώνει αυστηρούς κανόνες. Απαιτείται πρώτα δημιουργία εφικτού προγράμματος ή η χωριστή διάγνωση αδυναμίας.'])
    if plan and locked_teacher_ids:raise ValueError('Το κλείδωμα καθηγητών αφορά το κανονικό πρόγραμμα.')
    if not plan:locked_teacher_entries(data,data.base_schedule,list(locked_teacher_ids))
    control,control_status,_=experiment(data,{},locked_teacher_ids,probe_seconds,plan)
    reference=measures(data,control) if control is not None else before
    if balance_key(data,reference)>balance_key(data,before):reference=before
    audits={r['rule_id']:r for r in audit_registered_rules(data,full_schedule(data,plan))}
    rules=[r for r in data.constraints if r.is_enabled and not r.is_hard]
    rules.sort(key=lambda r:(-audits.get(r.id,{}).get('violation_units',0),-r.weight,r.id))
    probes=[];proposals=[]
    for rule in rules:
        candidates=[min(100,max(rule.weight+10,rule.weight*2)),max(1,rule.weight//2)]
        best=None
        for weight in dict.fromkeys(candidates):
            if len(probes)>=max_probes:break
            if weight==rule.weight:continue
            schedule,status,_=experiment(data,{rule.id:weight},locked_teacher_ids,probe_seconds,plan)
            measurement=measures(data,schedule) if schedule is not None else None
            improved=measurement is not None and balance_key(data,measurement)<balance_key(data,reference)
            probes.append(dict(constraint_id=rule.id,weight=weight,solver_status=status,measurements=measurement,improved=improved))
            if improved and (best is None or balance_key(data,measurement)<balance_key(data,best['after'])):
                best=dict(constraint_id=rule.id,label=rule_label(data,rule),current_weight=rule.weight,
                    suggested_weight=weight,before=before,after=measurement,solver_status=status,is_hard=False,
                    explanation='Δοκιμαστική επίλυση βρήκε πλήρες πρόγραμμα με καλύτερη ισορροπία και όλους τους αυστηρούς κανόνες. Τα βάρη και το πρόγραμμα δεν άλλαξαν.')
        if best:proposals.append(best)
        if len(probes)>=max_probes:break
    receipt['proposals']=proposals
    return dict(status='ok',saved=False,receipt=receipt,proposals=proposals,baseline=before,probes=probes,
        control_reference=reference,control_status=control_status,
        messages=['Οι δοκιμές είναι περιορισμένες χρονικά και δεν αποδεικνύουν το βέλτιστο δυνατό πρόγραμμα. Το UNKNOWN σημαίνει ότι δεν βρέθηκε λύση εντός χρόνου. Συνδυασμένες επιλογές επανελέγχονται πριν την εφαρμογή.'] if proposals else
                 ['Στις δοκιμές δεν τεκμηριώθηκε αλλαγή βάρους που να βελτιώνει την ισορροπία. Δεν προτείνεται αυθαίρετη αλλαγή.'])


def recommendation_payload(raw,*,path='school_data.json'):
    try:
        payload=json.loads(raw or '{}') if isinstance(raw,str) else raw
        original,_=SchoolDataStore(path).read()
        data=SchoolScheduleInput.model_validate(original)
        return recommend_weights(data,locked_teacher_ids=payload.get('locked_teacher_ids',[]),emergency_plan_id=payload.get('emergency_plan_id'))
    except (ValueError,TypeError,OSError,SchoolDataError) as exc:return dict(status='error',saved=False,errors=[str(exc)])


def apply_recommendation_payload(raw,*,path='school_data.json'):
    try:
        payload=json.loads(raw or '{}') if isinstance(raw,str) else raw
        receipt=payload.get('receipt',{})
        store=SchoolDataStore(path);original,revision=store.read()
        data=SchoolScheduleInput.model_validate(original)
        if receipt.get('version')!=VERSION or receipt.get('origin_digest')!=origin_digest(data):
            raise ValueError('Τα δεδομένα ή το πρόγραμμα άλλαξαν μετά τους υπολογισμούς. Υπολόγισε νέες προτάσεις.')
        ids=payload.get('selected_constraint_ids',[])
        if not isinstance(ids,list) or not ids or len(ids)!=len(set(ids)):raise ValueError('Επίλεξε τις προτάσεις που θέλεις να εφαρμοστούν.')
        proposed={p['constraint_id']:p for p in receipt.get('proposals',[])}
        current={r.id:r for r in data.constraints}
        weights={}
        for rid in ids:
            if rid not in proposed or rid not in current:raise ValueError('Άγνωστη πρόταση αλλαγής βάρους.')
            rule=current[rid];weight=proposed[rid].get('suggested_weight')
            if rule.is_hard or not rule.is_enabled or rule.weight!=proposed[rid].get('current_weight'):
                raise ValueError('Ο περιορισμός δεν είναι πλέον η ίδια ενεργή προτίμηση.')
            if isinstance(weight,bool) or not isinstance(weight,int) or not 1<=weight<=100 or weight==rule.weight:
                raise ValueError('Μη έγκυρο υπολογισμένο βάρος.')
            weights[rid]=weight
        from src.services.weight_emergency_context import selected_plan,full_schedule,experiment
        plan=selected_plan(data,receipt.get('emergency_plan_id'))
        if not plan and hard_schedule_errors(data,data.base_schedule):raise ValueError('Το τρέχον πρόγραμμα δεν είναι πλήρες και έγκυρο.')
        before=measures(data,full_schedule(data,plan))
        schedule,status,emergency_candidate=experiment(data,weights,receipt.get('locked_teacher_ids',[]),8,plan)
        if schedule is None:raise ValueError('Ο συνδυασμός δεν έδωσε ελεγμένη εφικτή λύση: '+status+'. Δεν άλλαξαν τα βάρη.')
        after=measures(data,schedule)
        control,_,_=experiment(data,{},receipt.get('locked_teacher_ids',[]),4,plan)
        reference=measures(data,control) if control is not None else before
        if balance_key(data,reference)>balance_key(data,before):reference=before
        if balance_key(data,after)>=balance_key(data,reference):
            raise ValueError('Ο συνδυασμός επιλογών δεν επιβεβαίωσε καλύτερη ισορροπία. Δεν άλλαξαν τα βάρη.')
        updated=deepcopy(original)
        for row in updated['constraints']:
            if row['id'] in weights:row['weight']=weights[row['id']]
        if payload.get('update_schedule') is True:
            if emergency_candidate:
                updated['emergency_plans']=[({**p,**emergency_candidate.model_dump(mode='json')} if p['id']==emergency_candidate.id else p) for p in updated['emergency_plans']]
            else:
                data.base_schedule=schedule;data.sync_legacy_from_core()
                updated['base_schedule']=data.base_schedule.model_dump(mode='json')
                updated['assignments']=[a.model_dump(mode='json') for a in data.assignments]
        new_revision=store.write(updated,revision)
        return dict(status='ok',saved=True,expected_revision=new_revision,applied_weights=weights,
            schedule_updated=payload.get('update_schedule') is True,base_schedule=schedule.model_dump(mode='json'),
            emergency_plan=emergency_candidate.model_dump(mode='json') if emergency_candidate else None,
            before=before,after=after,solver_status=status,messages=['Εφαρμόστηκαν μόνο οι επιλεγμένες προτιμήσεις μετά από νέο κοινό έλεγχο. Οι αυστηροί κανόνες διατηρήθηκαν.'])
    except (ValueError,TypeError,KeyError,OSError,SchoolDataError) as exc:return dict(status='error',saved=False,errors=[str(exc)])
