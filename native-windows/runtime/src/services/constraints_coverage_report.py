"""Read-only, user-facing coverage of current rules against the stored timetable."""
from collections import Counter

from src.services.editable_schedule_rules import active_constraints
from src.services.emergency_rule_audit import DAY_NAMES, RULE_TITLES
from src.services.report_rule_evidence import audit_rule_evidence, relevant_rule_ids, rule_detail, rule_target, value
from src.services.schedule_report import build_schedule_report

PROOF_LIMIT = ('Έλεγχος των σημερινών αποθηκευμένων ρυθμίσεων στο αποθηκευμένο πρόγραμμα. '
               'Η απόκλιση εξηγεί τι δεν καλύφθηκε, όχι ότι ήταν αδύνατο να καλυφθεί. '
               'Δεν υπάρχει καταγεγραμμένη απόδειξη ότι αποκλείεται διαφορετική λύση. '
               'Κοινός κανόνας εμφανίζεται σε όλους τους σχετικούς καθηγητές· δεν αποτελεί ατομική ευθύνη.')


def _requirement_name(data, requirement_id):
    req = next((r for r in data.teaching_requirements if r.id == requirement_id), None)
    if req is None:
        return 'Ανάθεση που λείπει'
    parts = []
    for collection, key in [(data.subjects, req.subject_id), (data.sections, req.section_id), (data.teachers, req.teacher_id)]:
        parts.append(next((x.name or "Χωρίς όνομα" for x in collection if x.id == key), "Στοιχείο που λείπει"))
    return ' / '.join(parts)


def _detail(data, rule):
    """Describe operative parameters, including their exact solver semantics."""
    kind = value(rule.constraint_type)
    text = rule_detail(rule)
    selected = DAY_NAMES.get(value(getattr(rule, 'day', None)), '')
    daily_types = {'teacher_no_gaps', 'teacher_desired_gaps', 'teacher_max_gaps', 'max_daily_hours', 'min_daily_hours'}
    if kind in daily_types:
        text = text.replace('Ο τύπος ελέγχεται σε κάθε ημέρα του πλαισίου.',
                            'Ισχύει μόνο την επιλεγμένη ημέρα.' if selected else 'Ισχύει σε κάθε ημέρα του πλαισίου.')
    if kind == 'teacher_no_gaps':
        text += ' · Αποφεύγεται μία μεμονωμένη κενή ώρα ανάμεσα σε δύο μαθήματα. Μεγαλύτερα διαστήματα ελέγχονται με το όριο κενών.'
    if kind == 'teacher_day_off' and not selected:
        text = 'Τουλάχιστον μία ημέρα χωρίς τοπική διδασκαλία. Την ημέρα επιλέγει η δημιουργία προγράμματος.'
    if kind == 'teacher_max_period':
        text += (' · Κάθε ημέρα με διδασκαλία.' if rule.min_days is None else
                 f' · Πρόωρη αποχώρηση τουλάχιστον {rule.min_days} ημέρες με διδασκαλία.')
    if kind == 'teacher_start_period':
        text = (selected + ' · ' if selected else 'Κάθε ημέρα με διδασκαλία · ') + f'Πρώτη διδασκαλία ακριβώς την {rule.period or 1}η ώρα.'
    for key, collection, label in [('teacher_ids', data.teachers, 'Καθηγητές'),
                                    ('subject_ids', data.subjects, 'Μαθήματα'),
                                    ('section_ids', data.sections, 'Τμήματα')]:
        ids = getattr(rule, key, [])
        if ids:
            names = {r.id: r.name or r.id for r in collection}
            text = text.replace(key + ': ' + ', '.join(ids), label + ': ' + ', '.join(names.get(i, i) for i in ids))
    # Secondary teacher targets also matter (subject/section rules).
    if value(rule.scope) == 'teacher':
        for key, collection, label in [('subject_id', data.subjects, 'Μάθημα'), ('section_id', data.sections, 'Τμήμα')]:
            target = getattr(rule, key, None)
            if target:
                text += ' · ' + label + ': ' + next((r.name or r.id for r in collection if r.id == target), target)
    if kind == 'staff_no_overlap' and rule.use_school_leadership:
        from src.services.editable_schedule_rules import leadership_ids
        names = {r.id: r.name or r.id for r in data.teachers}
        text += ' · Διεύθυνση σχολείου: ' + ', '.join(names.get(i,i) for i in leadership_ids(data, rule))
    if kind == 'section_subject_sequence':
        from src.services.section_subject_sequence import sequence_description
        return sequence_description(data, rule)
    if kind == 'lesson_adjacency':
        anchor = _requirement_name(data, rule.anchor_requirement_id)
        links = []
        for link in rule.adjacency_links:
            other = _requirement_name(data, link.requirement_id)
            order = {'before': 'πριν από', 'after': 'μετά από', 'either': 'δίπλα σε'}.get(link.order, 'δίπλα σε')
            links.append(anchor + ' ' + order + ' ' + other)
        text += ' · ' + '; '.join(links) + ' · Χωρίς ενδιάμεσο κενό, με διαφορετικές εβδομαδιαίες εμφανίσεις ανά σύνδεση.'
    return text


def _observed(teacher, evidence):
    bad_days = set(evidence.get('days') or [])
    days = [d for d in teacher.get('days', []) if not bad_days or d['day'] in bad_days]
    return ' · '.join(
        f"{DAY_NAMES.get(d['day'], d['day'])}: ώρες "
        + (', '.join(map(str, d['lesson_periods'])) or 'καμία')
        + '; εσωτερικά κενά ' + (', '.join(map(str, d['gap_periods'])) or 'κανένα')
        for d in days)



def _shared_observed(data, rule, evidence):
    """Show actual common target slots, without attributing them to one teacher."""
    if value(rule.constraint_type) == 'section_subject_sequence':
        from src.services.section_subject_sequence import sequence_observation
        return sequence_observation(data, rule, data.base_schedule)
    scope = value(rule.scope)
    if scope not in {'subject', 'section', 'room'}:
        return ''
    target = getattr(rule, scope + '_id', None)
    days = set(evidence.get('days') or [])
    entries = [e for e in data.base_schedule.entries()
               if getattr(e, scope + '_id', None) == target and (not days or value(e.slot.day) in days)]
    slots = sorted({(value(e.slot.day), e.slot.period) for e in entries},
                   key=lambda s: (list(DAY_NAMES).index(s[0]) if s[0] in DAY_NAMES else 99, s[1]))
    if not slots:
        return 'Δεν παρατηρούνται τοποθετήσεις για το συγκεκριμένο πεδίο.'
    text = 'Τοποθετήσεις κοινού πεδίου: ' + ', '.join(f'{DAY_NAMES.get(d,d)} {p}η' for d,p in slots[:35])
    return text + (f' (και {len(slots)-35} ακόμη)' if len(slots) > 35 else '')


def _row(data, evidence, has_schedule, teacher=None, rule=None):
    status = evidence['status'] if has_schedule else 'not_evaluated'
    requested = _detail(data, rule) if rule else evidence.get('detail', '')
    target = rule_target(data, rule)[1] if rule else evidence.get('target', '')
    if target:
        requested = target + ' · ' + requested
    units = evidence.get('violation_units')
    if not has_schedule:
        actual = 'Δεν υπάρχει αποθηκευμένο πρόγραμμα για σύγκριση.'
        explanation = 'Δημιουργήστε και αποθηκεύστε πρόγραμμα και επαναλάβετε τον έλεγχο.'
    elif status == 'not_evaluated':
        actual = 'Ο διαθέσιμος έλεγχος δεν παρέχει ασφαλές αποτέλεσμα για αυτόν τον κανόνα.'
        explanation = 'Ο κανόνας δεν χαρακτηρίζεται ως καλυμμένος χωρίς διαθέσιμη τεκμηρίωση.'
    else:
        actual = ('Δεν εντοπίστηκε απόκλιση.' if status == 'satisfied' else
                  'Ο δηλωμένος κανόνας δεν καλύπτεται στο αποθηκευμένο πρόγραμμα.')
        days = evidence.get('days') or []
        if days:
            actual += ' Ημέρες: ' + ', '.join(DAY_NAMES.get(d, d) for d in days) + '.'
        if teacher and evidence.get('relation') != 'shared':
            facts = _observed(teacher, evidence)
            if facts:
                actual += '\n' + facts
        if rule and (evidence.get('relation') == 'shared' or value(rule.constraint_type) == 'section_subject_sequence'):
            facts = _shared_observed(data, rule, evidence)
            if facts:
                actual += '\n' + facts
        explanation = ('Ο έλεγχος του αποθηκευμένου προγράμματος συμφωνεί με τον παραπάνω κανόνα.'
                       if status == 'satisfied' else
                       'Οι παραπάνω τοποθετήσεις δεν ικανοποιούν το δηλωμένο αίτημα. '
                       'Δεν έχει καταγραφεί απόδειξη ότι μια διαφορετική τοποθέτηση είναι αδύνατη. '
                       'Ελέγξτε τις αναθέσεις και τους κοινούς κανόνες πριν αλλάξετε την προτίμηση.')
        if status == 'violated' and evidence.get('is_hard'):
            explanation += ' Πρόκειται για υποχρεωτικό κανόνα: απαιτείται διόρθωση του προγράμματος ή της καταχώρισης.'
        if evidence.get('relation') == 'shared':
            explanation += ' Το αποτέλεσμα αφορά ολόκληρο το πεδίο του κοινού κανόνα, όχι μόνο αυτόν τον καθηγητή.'
    return dict(constraint_id=evidence['constraint_id'],
                teacher_id=teacher['teacher_id'] if teacher else '',
                teacher_name=teacher['teacher_name'] if teacher else 'Σχολείο / κοινός κανόνας',
                title=evidence['label'], status=status, requested=requested, actual=actual,
                explanation=explanation, is_hard=bool(evidence.get('is_hard')),
                weight=evidence.get('weight'), source=evidence.get('source', 'Καταχωρισμένος κανόνας'),
                relation=evidence.get('relation', 'direct'), evidence_level='observed_schedule' if has_schedule else 'no_schedule')


def build_constraints_coverage_report(data):
    report = build_schedule_report(data)
    has_schedule = bool(data.base_schedule.entries())
    rules = {r.id: r for r in data.constraints}
    rows = []
    represented = set()
    for teacher in report['teacher_reports']:
        for evidence in teacher['rules']:
            rows.append(_row(data, evidence, has_schedule, teacher, rules.get(evidence['constraint_id'])))
            represented.add(evidence['constraint_id'])
    for evidence in audit_rule_evidence(data, data.base_schedule):
        if evidence['constraint_id'] not in represented:
            rows.append(_row(data, evidence, has_schedule, rule=rules.get(evidence['constraint_id'])))
    active = {r.id for r in active_constraints(data)}
    for rule in data.constraints:
        if rule.id in active:
            continue
        # Associate disabled rules using a detached view; never enable stored rules.
        view = data.model_copy(deep=True)
        view.constraints = [rule.model_copy(update={'is_enabled': True})]
        for room in view.rooms:
            room.availability_enabled = True
        related = [t for t in report['teacher_reports'] if rule.id in relevant_rule_ids(view, t['teacher_id'],
                   [e for e in data.base_schedule.entries() if t['teacher_id'] in {e.teacher_id, e.co_teacher_id}])]
        evidence = dict(constraint_id=rule.id, label=RULE_TITLES.get(value(rule.constraint_type), value(rule.constraint_type)),
                        status='inactive', is_hard=rule.is_hard, weight=rule.weight,
                        relation='direct' if value(rule.scope) == 'teacher' else 'shared')
        for teacher in related or [None]:
            row = _row(data, evidence, has_schedule, teacher, rule)
            row.update(status='inactive', actual='Ο κανόνας δεν συμμετέχει στον έλεγχο.',
                       explanation='Η καταχώριση είναι απενεργοποιημένη.' if not rule.is_enabled else
                       'Ο έλεγχος διαθεσιμότητας της συγκεκριμένης αίθουσας είναι απενεργοποιημένος.',
                       evidence_level='configuration')
            rows.append(row)
    for objective in report['objectives']:
        rows.append(dict(constraint_id='objective:' + objective['key'], teacher_id='', teacher_name='Σχολείο / στόχος βελτίωσης',
                         title=objective['label'], status='not_evaluated' if objective['enabled'] else 'inactive',
                         requested=objective['message'], actual='Στόχος βελτίωσης χωρίς απόλυτο όριο επιτυχίας.',
                         explanation='Η ενεργοποίηση του στόχου δεν αποδεικνύει ότι επιτεύχθηκε το βέλτιστο αποτέλεσμα. '
                         'Οι επιμέρους μετρήσιμοι κανόνες εμφανίζονται χωριστά.', is_hard=False, weight=None,
                         source='Ρυθμίσεις βελτιστοποίησης', relation='shared', evidence_level='configuration'))
    counts = Counter(r['status'] for r in rows)
    from src.services.display_names import display_report
    return display_report(data, dict(has_schedule=has_schedule, rows=rows,
                summary={**{s: counts[s] for s in ['satisfied', 'violated', 'not_evaluated', 'inactive']}, 'total': len(rows)},
                summary_basis='Γραμμές αναφοράς· ένας κοινός κανόνας μπορεί να αφορά περισσότερους καθηγητές.',
                proof_limit=PROOF_LIMIT, report_basis=report['report_basis']))


def constraints_coverage_report_payload(payload='', *, state_manager=None):
    from src.services.schedule_report import report_input_manager
    from src.services.school_data_store import SchoolDataError
    from src.services.timetable_agent_control import _result_payload, _parse_json_payload
    try:
        manager = state_manager if state_manager is not None else report_input_manager()
        parsed = _parse_json_payload(payload) if payload else {}
        if parsed != {}:
            raise ValueError('Coverage uses only the stored timetable')
        report = build_constraints_coverage_report(manager.data)
        return _result_payload(status='ok', state_manager=manager, extra={'report': report})
    except (OSError, ValueError, TypeError, KeyError, AttributeError, SchoolDataError):
        return dict(status='error', saved=False, errors=['Δεν ήταν δυνατός ο ασφαλής έλεγχος των αποθηκευμένων περιορισμών.'])
