"""External FET CLI capability gate. Never silently weaken school constraints."""
from pathlib import Path
import os,re,subprocess

SUPPORTED_CONSTRAINTS={'teacher_day_off','teacher_max_period','max_continuous_hours','max_daily_hours','teacher_avoid_first_period','avoid_first_period'}

def consecutive_requirement(data, constraint):
    """The current school's exact two-hour block has interchangeable lesson IDs."""
    if constraint.day is not None or constraint.min_consecutive_periods != 2 or not constraint.subject_id or not constraint.section_id:
        return None
    matches=[r for r in data.teaching_requirements if r.teacher_id==constraint.teacher_id and r.subject_id==constraint.subject_id and r.section_id==constraint.section_id]
    return matches[0] if len(matches)==1 and matches[0].hours_per_week==2 else None


def probe_fet(executable):
    path=Path(executable or '').expanduser()
    if not path.is_absolute() or not path.is_file() or not os.access(path,os.X_OK):
        return {'available':False,'executable':str(path),'message':'Απαιτείται πλήρης διαδρομή σε εκτελέσιμο fet-cl.'}
    try:
        result=subprocess.run([str(path),'--version'],capture_output=True,text=True,timeout=6)
        output=result.stdout+'\n'+result.stderr
        match=re.search(r'FET version (7\.\d+\.\d+)',output)
        if result.returncode or not match:raise ValueError('Το εκτελέσιμο δεν αναγνωρίστηκε ως FET CLI 7.x.')
        return {'available':True,'executable':str(path.resolve()),'version':match.group(1),'message':'Εξωτερικό FET CLI διαθέσιμο.'}
    except (OSError,ValueError,subprocess.TimeoutExpired) as error:
        return {'available':False,'executable':str(path),'message':str(error)}


def fet_capabilities(data,executable=None,probe=True,replanning_request=None):
    from src.solvers.common import is_slot_availability_constraint
    unsupported=[]
    if data.external_teaching or data.teacher_workload_targets or data.teacher_travel:
        unsupported.append("Διδασκαλία σε άλλα σχολεία, μετακίνηση και συνολικό ημερήσιο ωράριο απαιτούν τη μηχανή OR-Tools.")
    if replanning_request is not None:unsupported.append('Έκτακτη αναπροσαρμογή / κλειδωμένες χειροκίνητες κινήσεις δεν υποστηρίζονται ακόμη από FET.')
    if any(s.is_teaching_group or s.member_section_ids or s.rotation for s in data.sections):
        unsupported.append('Υποομάδες, συνθέσεις και rotations: απαιτείται αντιστοίχιση ατομικών συνόλων μαθητών· δεν μεταφράζονται ακόμη.')
    from src.services.editable_schedule_rules import active_constraints
    for constraint in active_constraints(data):
        kind=constraint.constraint_type.value
        if not constraint.is_hard:
            unsupported.append(f'{constraint.id}: προτίμηση {kind} με βάρος· η πιθανοτική βαρύτητα FET δεν είναι ισοδύναμη.')
        elif kind=='teacher_consecutive_subject':
            if consecutive_requirement(data,constraint) is None:unsupported.append(f'{constraint.id}: συνεχόμενο block υποστηρίζεται μόνο για μία συγκεκριμένη δίωρη ανάθεση, min=2, χωρίς ειδική ημέρα.')
        elif kind in {'max_continuous_hours','max_daily_hours'} and constraint.day is not None:
            unsupported.append(f'{constraint.id}: ημερήσια εξειδίκευση {kind} δεν υποστηρίζεται ακόμη.')
        elif constraint.scope.value!='teacher' or (kind not in SUPPORTED_CONSTRAINTS and not is_slot_availability_constraint(constraint)):
            unsupported.append(f'{constraint.id}: {kind} δεν έχει πιστή μετάφραση FET.')
    rules=data.solver_rules
    if rules.optimize_gap_fairness:
        unsupported.append('Η σταθμισμένη ισοκατανομή κενών δεν έχει ισοδύναμη μετάφραση FET. Χρησιμοποίησε OR-Tools.')
    from src.services.subject_distribution import distribution_plans
    try:
        plans = distribution_plans(data)
        for plan in plans:
            if any(cap > 1 for cap in plan["daily_caps"].values()):
                exact_pair = len(plan["requirement_ids"]) == 1 and plan["weekly_hours"] == 2 and plan["block_rule_ids"]
                if not exact_pair:
                    unsupported.append(f"{plan['label']}: η γενική κατανομή με επαναλήψεις/ελάχιστες ημέρες δεν έχει πιστή μετάφραση FET. Χρησιμοποίησε OR-Tools.")
    except ValueError as exc:
        unsupported.extend(str(exc).splitlines())
    if not all([rules.enforce_teacher_conflicts,rules.enforce_section_conflicts,rules.enforce_room_conflicts]):
        unsupported.append('Το FET επιβάλλει υποχρεωτικά όλες τις συγκρούσεις· οι αντίστοιχοι κανόνες πρέπει να είναι ενεργοί.')
    if not rules.enforce_assignment_coverage:unsupported.append('Μερική κάλυψη αναθέσεων: FET trial απαιτεί πλήρη υπάρχουσα κάλυψη.')
    if any(r.is_co_teaching and not r.co_teacher_id for r in data.teaching_requirements):unsupported.append('Συνδιδασκαλία χωρίς δεύτερο εκπαιδευτικό.')
    binary=probe_fet(executable if executable is not None else getattr(rules,'fet_executable',None)) if probe else {'available':None}
    return {'engine':'fet','binary':binary,'supported':not unsupported and (binary['available'] is True if probe else True),
            'unsupported':list(dict.fromkeys(unsupported)),
            'translated':['Πλήρης κάλυψη υπαρχουσών αναθέσεων','Συγκρούσεις καθηγητή/συνδιδασκαλίας/βασικού τμήματος/αίθουσας','Συμβατές διαθέσιμες αίθουσες','Υποχρεωτικά ρεπό και μη διαθέσιμες ώρες καθηγητή','Μέγιστες συνεχόμενες ώρες','Απαγόρευση πρώτης ώρας καθηγητή','Συγκεκριμένη δίωρη συνεχόμενη ανάθεση','Υποχρεωτική παρουσία διαθέσιμων ημερών','Κατανομή όλων των μαθημάτων χωρίς ημερήσιες επαναλήψεις (όπου μεταφράζεται πιστά)','Μηδενικά εσωτερικά ή αρχικά μαθητικά κενά'],
            'quality_note':'Οι στόχοι ποιότητας και η ισοκατανομή αξιολογούνται ανεξάρτητα μετά τη λύση· δεν μεταφέρονται αυτούσιοι στο FET.'}
