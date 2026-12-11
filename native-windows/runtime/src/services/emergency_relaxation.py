"""Explicit, request-bound exceptions for one emergency; never edit school rules."""
import hashlib
import json
from src.services.editable_schedule_rules import active_constraints
from src.services.emergency_occurrences import source_digest
from src.services.emergency_rule_audit import rule_label
from src.services.emergency_group_rules import is_protected_group_rule

POLICIES = {
    'enforce_teacher_daily_presence': 'Καθημερινή διδακτική παρουσία εκπαιδευτικών',
    'enforce_max_continuous': 'Μέγιστες συνεχόμενες ώρες εκπαιδευτικών',
    'enforce_different_days_for_short_subjects': 'Διαφορετικές ημέρες για ολιγόωρα μαθήματα',
}
AVAILABILITY_TYPES = {'unavailable', 'mandatory_off', 'specific_period_off', 'teacher_day_off',
    'teacher_max_period', 'room_unavailable', 'section_unavailable', 'subject_unavailable'}


def request_digest(value):
    request = {key: sorted(value.get(key) or []) for key in
               ['absent_teacher_ids', 'absent_section_ids', 'unavailable_room_ids']}
    request.update(day=value.get('day'), allow_day_extension=value.get('allow_day_extension', False),
        absent_teacher_periods={key: sorted(periods) for key, periods in (value.get('absent_teacher_periods') or {}).items()})
    return hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def relaxation_choices(data, day):
    choices = []
    for rule in active_constraints(data):
        if not rule.is_hard or (rule.day is not None and rule.day.value != day) or is_protected_group_rule(data, rule):
            continue
        availability = rule.constraint_type.value in AVAILABILITY_TYPES
        choices.append(dict(id='rule:'+rule.id, label=rule_label(data, rule).replace(' · ID '+rule.id, ''), kind='availability' if availability else 'rule',
            detail=('Επίλεξέ το μόνο αν αυτή η πάγια διαθεσιμότητα έχει πράγματι αλλάξει για την ημέρα.' if availability else
                    'Μπορεί να παραβιαστεί μόνο στο συγκεκριμένο έκτακτο. Η κανονική εβδομάδα παραμένει ίδια.')))
    for key, label in POLICIES.items():
        if getattr(data.solver_rules, key):
            choices.append(dict(id='policy:'+key, label=label, kind='policy',
                detail='Η εξαίρεση αφορά μόνο αυτή την έκτακτη πρόταση.'))
    for room in data.rooms:
        periods = sorted(s.period for s in room.unavailable_slots if s.day.value == day)
        if room.availability_enabled and periods:
            choices.append(dict(id='room:'+room.id, label='Ωράριο διαθεσιμότητας αίθουσας: '+room.name,
                kind='availability', detail='Χρήση και στις ώρες '+', '.join(map(str, periods))+'. Επίλεξέ το μόνο αν η αίθουσα είναι πράγματι διαθέσιμη.'))
    return choices


def relaxation_proposal(data, value):
    choices = relaxation_choices(data, str(value.get('day') or ''))
    if not choices:
        return None
    retry = {key: val for key, val in value.items() if key != 'relaxation_approval'}
    return dict(title='Δεν βρέθηκε έκτακτο με τους τρέχοντες περιορισμούς',
        message='Δεν υπάρχει λύση που να τηρεί όλους τους τρέχοντες υποχρεωτικούς κανόνες. '
                'Παρακάτω εμφανίζονται διαθέσιμες εξαιρέσεις, όχι αποδεδειγμένες αιτίες της αποτυχίας. '
                'Επίλεξε μόνο όσες επιτρέπεις για αυτή την ημέρα. Η νέα προσπάθεια δεν εγγυάται λύση. '
                'Οι κανόνες των μαθητικών ομάδων και των παράλληλων μαθημάτων δεν χαλαρώνουν. '
                'Οι έκτακτες απουσίες, οι συγκρούσεις και το όριο της 7ης ώρας δεν καταργούνται.',
        source_digest=source_digest(data), request_digest=request_digest(value),
        choices=choices,
        selected_ids=(value.get('relaxation_approval') or {}).get('selected_ids', []),
        retry_payload_json=json.dumps(retry, ensure_ascii=False))


def approved_input(data, value):
    approval = value.get('relaxation_approval') or {}
    if not approval:
        return data, {}
    if not isinstance(approval, dict) or approval.get('confirmed') is not True:
        raise ValueError('Χρειάζεται επιβεβαίωση των εξαιρέσεων πριν από τη νέα αναζήτηση.')
    if approval.get('source_digest') != source_digest(data) or approval.get('request_digest') != request_digest(value):
        raise ValueError('Τα δεδομένα ή οι απουσίες άλλαξαν μετά την επιλογή εξαιρέσεων. Ξεκίνα νέα πρόταση.')
    ids = approval.get('selected_ids')
    if not isinstance(ids, list) or not ids or any(not isinstance(v, str) for v in ids) or len(set(ids)) != len(ids):
        raise ValueError('Επίλεξε τουλάχιστον μία έγκυρη εξαίρεση χωρίς διπλότυπα.')
    allowed = {r['id'] for r in relaxation_choices(data, value['day'])}
    if set(ids) - allowed:
        raise ValueError('Κάποια εξαίρεση δεν είναι διαθέσιμη για τα τρέχοντα δεδομένα.')
    effective = data.model_copy(deep=True)
    for rule in effective.constraints:
        if 'rule:'+rule.id in ids:
            if rule.constraint_type.value == 'teacher_section_day':
                rule.is_enabled = False  # This rule has no soft representation.
            else:
                rule.is_hard = False
    for key in POLICIES:
        if 'policy:'+key in ids:
            setattr(effective.solver_rules, key, False)
    for room in effective.rooms:
        if 'room:'+room.id in ids:
            room.unavailable_slots = [slot for slot in room.unavailable_slots if slot.day.value != value['day']]
    return effective, dict(confirmed=True, source_digest=approval['source_digest'],
        request_digest=approval['request_digest'], selected_ids=sorted(ids))


def append_exception_audit(original, value, schedule, audit, approval):
    if not approval:
        return
    from src.services.emergency_validation import validate_day_candidate
    original_audit = validate_day_candidate(original, value['day'], value.get('absent_teacher_ids', []),
        value.get('unavailable_room_ids', []), schedule, absent_section_ids=value.get('absent_section_ids', []),
        absent_teacher_periods=value.get('absent_teacher_periods', {}), allow_day_extension=value.get('allow_day_extension', False))
    choices = {c['id']: c for c in relaxation_choices(original, value['day'])}
    audit['authorized_exceptions'] = [choices[i] for i in approval['selected_ids']]
    audit['original_rule_violations'] = [r for r in original_audit['rules'] if r['is_hard'] and r['violation_units']]
    audit['exception_messages'] = ['Εγκεκριμένη εξαίρεση: '+msg for msg in original_audit['errors']]
