"""Read-only rule evidence over the selected timetable, never a causal proof."""
from __future__ import annotations

from collections import defaultdict

from src.services.editable_schedule_rules import active_constraints, leadership_ids
from src.services.emergency_rule_audit import audit_registered_rules, DAY_NAMES, RULE_TITLES
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement


def value(item):
    return getattr(item, 'value', str(item or ''))


def rule_target(data, rule):
    scope = value(rule.scope)
    target = str(getattr(rule, scope + '_id', '') or '')
    if scope=='global' and rule.constraint_type.value in {'subject_set_daily_limit','teacher_time_region_days'}:
        names={r.id:r.name for rows in (data.teachers,data.sections,data.subjects) for r in rows}
        ids=[i for key in ['teacher_ids','subject_ids','section_ids'] for i in getattr(rule,key,[])]
        return '', ' + '.join(names.get(i,i) for i in ids)
    rows = getattr(data, {'teacher': 'teachers', 'subject': 'subjects', 'section': 'sections', 'room': 'rooms'}.get(scope, ''), [])
    return target, next((row.name or row.id for row in rows if row.id == target), target) or 'Σχολείο'


def rule_detail(rule):
    """Operational fields only. Personal notes and reasons never enter reports."""
    if value(rule.constraint_type) == "teacher_daily_hours_target":
        from src.services.teacher_daily_hours_target import target_hours_description
        return target_hours_description(rule, include_teacher=False)
    bits = []
    if getattr(rule, 'day', None):
        bits.append(DAY_NAMES.get(value(rule.day), value(rule.day)))
    if value(rule.constraint_type) in {'teacher_no_gaps', 'teacher_desired_gaps', 'teacher_max_gaps',
                                      'teacher_avoid_first_period', 'avoid_first_period', 'avoid_last_period',
                                      'max_daily_hours', 'min_daily_hours'}:
        bits.append('Ο τύπος ελέγχεται σε κάθε ημέρα του πλαισίου.')
    periods = getattr(rule, 'periods', None) or ([rule.period] if getattr(rule, 'period', None) else [])
    if periods:
        bits.append('Ώρες: ' + ', '.join(map(str, sorted(set(periods)))))
    for key, label in [('max_period', 'Τελευταία ώρα'), ('min_days', 'Ελάχιστες ημέρες'),
                       ('min_hours', 'Ελάχιστες ώρες'), ('max_hours', 'Μέγιστες ώρες'),
                       ('min_days_apart', 'Απόσταση ημερών'), ('min_consecutive_periods', 'Συνεχόμενες ώρες'),
                       ('desired_gaps', 'Κενά ανά ημέρα'), ('max_weekly_gaps', 'Κενά ανά εβδομάδα'),
                       ('max_count', 'Κοινό όριο περιόδων ανά ημέρα'), ('max_days', 'Μέγιστες ημέρες στη χρονική περιοχή'),
                       ('min_daily_periods', 'Ελάχιστες περίοδοι μαθητών')]:
        item = getattr(rule, key, None)
        if item is not None:
            bits.append(f'{label}: {item}')
    if value(rule.constraint_type) == 'section_subject_sequence':
        bits.append('Μία πλήρης σειρά μέσα στην εβδομάδα, χωρίς ενδιάμεσο κενό.')
    for key in ['teacher_ids','subject_ids','section_ids']:
        if getattr(rule,key,[]):bits.append(key+': '+', '.join(getattr(rule,key)))
    if getattr(rule,'time_slots',[]):bits.append('Χρονικός χάρτης: '+', '.join(f'{DAY_NAMES.get(s.day.value,s.day.value)} {s.period}η' for s in rule.time_slots))
    return ' · '.join(bits) or 'Εφαρμόζεται στο δηλωμένο πεδίο του κανόνα.'


def audit_rule_evidence(data, schedule):
    """Reuse the independent evaluator with its exact daily/isolated-gap semantics.

    An unknown future rule or an evaluator failure remains unevaluated. A failed
    bulk audit is retried rule by rule so one unknown rule cannot hide the rest.
    """
    rules = active_constraints(data)
    known = [rule for rule in rules if value(rule.constraint_type) in RULE_TITLES]
    results = {}
    copy = data.model_copy(deep=False)
    copy.constraints = known
    try:
        results = {row['rule_id']: row for row in audit_registered_rules(copy, schedule)}
    except Exception:
        for rule in known:
            copy = data.model_copy(deep=False)
            copy.constraints = [rule]
            try:
                results[rule.id] = audit_registered_rules(copy, schedule)[0]
            except Exception:
                pass
    rows = []
    for rule in rules:
        target_id, target = rule_target(data, rule)
        audit = results.get(rule.id)
        units = int(audit['violation_units']) if audit is not None else None
        status = 'not_evaluated' if units is None else 'violated' if units else 'satisfied'
        message = ('Δεν υπάρχει ολοκληρωμένος ανεξάρτητος έλεγχος για αυτόν τον κανόνα.' if units is None
                   else f'Ο έλεγχος στο επιλεγμένο πρόγραμμα εντόπισε {units} μονάδες απόκλισης.' if units
                   else 'Ο έλεγχος στο επιλεγμένο πρόγραμμα δεν εντόπισε απόκλιση.')
        if audit and audit.get('minimum_preference_units'):
            message += f" Ο χωριστός στόχος μαθητών με ελλείψεις στελέχωσης αποκλίνει κατά {audit['minimum_preference_units']} περιόδους."
        rows.append(dict(constraint_id=rule.id, constraint_type=value(rule.constraint_type), scope=value(rule.scope),
                         target_id=target_id, target=target, label=RULE_TITLES.get(value(rule.constraint_type), 'Άλλος ενεργός κανόνας'),
                         detail=rule_detail(rule), weight=rule.weight, is_hard=rule.is_hard, status=status,
                         violation_units=units, days=(audit or {}).get('days', []), message=message,
                         minimum_preference_units=(audit or {}).get('minimum_preference_units', 0),
                         relation='direct', source='Καταχωρισμένος ενεργός κανόνας'))
    return rows


def relevant_rule_ids(data, teacher_id, entries):
    """Include shared rules for this teacher's actual assignments/used resources.

    Their audit status concerns the whole declared target, not the individual's
    personal contribution. Never expose another teacher's availability rules.
    """
    requirements = [r for r in data.teaching_requirements if teacher_id in {r.teacher_id, r.co_teacher_id}]
    sections = build_sections_by_id(data.sections)
    section_ids = {r.section_id for r in requirements} | {e.section_id for e in entries}
    for requirement in requirements:
        section_ids.update(occupied_section_ids_for_requirement(requirement, sections))
    subject_ids = {r.subject_id for r in requirements} | {e.subject_id for e in entries}
    room_ids = {r.room_id for r in requirements} | {e.room_id for e in entries}
    room_ids.update(s.required_room_id for s in data.subjects if s.id in subject_ids)
    requirement_ids = {r.id for r in requirements}
    selected = {}
    for rule in active_constraints(data):
        scope, kind = value(rule.scope), value(rule.constraint_type)
        if scope == 'teacher':
            if rule.teacher_id == teacher_id:
                selected[rule.id] = 'direct'
        elif scope in ['subject', 'section', 'room']:
            if kind == 'section_subject_sequence':
                if requirement_ids.intersection(rule.sequence_requirement_ids):
                    selected[rule.id] = 'shared'
                continue
            ids = {'subject': subject_ids, 'section': section_ids, 'room': room_ids}[scope]
            if getattr(rule, scope + '_id', None) in ids:
                selected[rule.id] = 'shared'
        elif scope == 'global':
            if kind == 'teacher_time_region_days' and teacher_id not in rule.teacher_ids:
                continue
            if kind == 'subject_set_daily_limit' and (not section_ids.intersection(rule.section_ids) or not subject_ids.intersection(rule.subject_ids)):
                continue
            if kind == 'staff_no_overlap' and teacher_id not in leadership_ids(data, rule):
                continue
            if kind == 'lesson_adjacency' and not requirement_ids.intersection(
                {rule.anchor_requirement_id} | {link.requirement_id for link in rule.adjacency_links}
            ):
                continue
            if requirements or entries:
                selected[rule.id] = 'shared'
    return selected


def derived_teacher_evidence(data, teacher, days, entries, available_days, assigned_hours, missing_hours, extra_hours=0):
    rows = []
    def add(key, title, units, detail, hard=True, target=None):
        rows.append(dict(constraint_id='derived:' + key, constraint_type=key, scope='teacher', target_id=teacher.id,
                         target=target or teacher.name, label=title, detail=detail, weight=0, is_hard=hard,
                         status='not_evaluated' if units is None else 'violated' if units else 'satisfied',
                         violation_units=units, days=[], relation='direct', source='Κανόνας από ρυθμίσεις ή ανάθεση',
                         message='Δεν ελέγχθηκε για αυτό το πρόγραμμα.' if units is None else
                         f'Ο έλεγχος εντόπισε {units} μονάδες απόκλισης.' if units else 'Δεν εντοπίστηκε απόκλιση.'))
    by_slot = defaultdict(list)
    for entry in entries:
        by_slot[value(entry.slot.day), entry.slot.period].append(entry)
    rules = data.solver_rules
    frame_days = {value(d) for d in data.schedule_frame.days}
    add('schedule_frame', 'Πλαίσιο ωρών και ημερών',
        sum(value(e.slot.day) not in frame_days or not 1 <= e.slot.period <= data.schedule_frame.periods_per_day for e in entries),
        f'Ενεργό πλαίσιο: {len(frame_days)} ημέρες, {data.schedule_frame.periods_per_day} περίοδοι ανά ημέρα.')
    if rules.enforce_teacher_conflicts:
        add('enforce_teacher_conflicts', 'Μη ταυτόχρονη διδασκαλία εκπαιδευτικού',
            sum(max(0, len(values) - 1) for values in by_slot.values()), 'Ελέγχονται οι πραγματικές τοποθετήσεις μαζί με τη συνδιδασκαλία.')
    if rules.enforce_assignment_coverage:
        add('enforce_assignment_coverage', 'Ακριβής κάλυψη αναθέσεων εκπαιδευτικού', missing_hours + extra_hours,
            f'Ακάλυπτες ώρες: {missing_hours} · Επιπλέον τοποθετήσεις: {extra_hours}. Η έλλειψη στελέχωσης καταγράφεται χωριστά.')
    if rules.enforce_teacher_daily_presence:
        applicable = bool(available_days) and assigned_hours >= len(available_days)
        missing_days = [d for d in days if d['day'] in available_days and not d['lesson_periods']]
        add('enforce_teacher_daily_presence', 'Διδασκαλία σε διαθέσιμες ημέρες', len(missing_days) if applicable else 0,
            f'Εφαρμόζεται όταν οι ανατεθειμένες ώρες ({assigned_hours}) επαρκούν για τις {len(available_days)} διαθέσιμες ημέρες.' +
            ('' if applicable else ' Δεν ενεργοποιείται για αυτόν τον εκπαιδευτικό.'))
    if rules.enforce_max_continuous:
        excess = 0
        for day in days:
            run = 0
            previous = None
            for period in day['lesson_periods']:
                run = run + 1 if previous is not None and period == previous + 1 else 1
                excess += int(run > rules.max_continuous_hours)
                previous = period
        add('enforce_max_continuous', 'Μέγιστες συνεχόμενες ώρες', excess, f'Όριο: {rules.max_continuous_hours} συνεχόμενες διδακτικές περίοδοι.')
    for subject in data.subjects:
        own = [e for e in entries if e.subject_id == subject.id]
        if subject.required_room_id and (own or any(r.subject_id == subject.id and teacher.id in {r.teacher_id, r.co_teacher_id} for r in data.teaching_requirements)):
            room = next((r.name for r in data.rooms if r.id == subject.required_room_id), subject.required_room_id)
            add('subject_room:' + subject.id, 'Υποχρεωτική αίθουσα μαθήματος',
                sum(e.room_id != subject.required_room_id for e in own), f'{subject.name}: {room}', target=subject.name)
    for room in data.rooms:
        own = [e for e in entries if e.room_id == room.id]
        if room.availability_enabled and room.unavailable_slots and own:
            blocked = {(value(s.day), s.period) for s in room.unavailable_slots}
            add('room_calendar:' + room.id, 'Ημερολόγιο διαθεσιμότητας αίθουσας',
                sum((value(e.slot.day), e.slot.period) in blocked for e in own), 'Ελέγχονται οι ώρες χρήσης της αίθουσας.', target=room.name)
    reqs = {r.id: r for r in data.teaching_requirements}
    all_entries = data.base_schedule.entries()
    identity_errors = sum(e.assignment_id not in reqs or teacher.id not in
                          {reqs[e.assignment_id].teacher_id, reqs[e.assignment_id].co_teacher_id} or
                          e.subject_id != reqs[e.assignment_id].subject_id or
                          e.section_id != reqs[e.assignment_id].section_id for e in entries)
    if identity_errors:
        add('entry_identity', 'Αντιστοίχιση τοποθέτησης και ανάθεσης', identity_errors,
            'Οι πραγματικοί εκπαιδευτικοί, το μάθημα και το τμήμα πρέπει να αντιστοιχούν στην καταχωρισμένη ανάθεση.')
    for req in reqs.values():
        own = [e for e in entries if e.assignment_id == req.id]
        if req.room_id and teacher.id in {req.teacher_id, req.co_teacher_id}:
            room = next((r.name for r in data.rooms if r.id == req.room_id), req.room_id)
            subject = next((s.name for s in data.subjects if s.id == req.subject_id), req.subject_id)
            add('assignment_room:' + req.id, 'Σταθερή αίθουσα ανάθεσης', sum(e.room_id != req.room_id for e in own), f'{subject}: {room}')
    if rules.enforce_room_conflicts:
        conflicts = {(value(e.slot.day), e.slot.period, e.room_id) for e in entries if e.room_id and
                     sum(x.room_id == e.room_id and x.slot == e.slot for x in all_entries) > 1}
        add('enforce_room_conflicts', 'Μη ταυτόχρονη χρήση αίθουσας', len(conflicts), 'Ελέγχονται οι αίθουσες των πραγματικών τοποθετήσεων με όλο το πρόγραμμα.')
    if rules.enforce_lab_compatibility:
        from src.solvers.common import room_candidate_cost
        rooms = {r.id: r for r in data.rooms}
        unknown = any(e.assignment_id not in reqs or (e.room_id and e.room_id not in rooms) for e in entries)
        invalid = sum(e.room_id in rooms and e.assignment_id in reqs and
                      room_candidate_cost(data, reqs[e.assignment_id], rooms[e.room_id]) is None for e in entries)
        add('enforce_lab_compatibility', 'Συμβατότητα δηλωμένων αιθουσών', None if unknown else invalid,
            'Έλεγχος καταλληλότητας των δηλωμένων αιθουσών για τις συγκεκριμένες αναθέσεις.')
    sections = build_sections_by_id(data.sections)
    own_requirements = [r for r in reqs.values() if teacher.id in {r.teacher_id, r.co_teacher_id}]
    base_ids = set().union(*(set(occupied_section_ids_for_requirement(r, sections)) for r in own_requirements)) if own_requirements else set()
    if rules.enforce_section_conflicts:
        from src.teaching_group_logic import occupancy_token_for_requirement
        usage = defaultdict(set)
        raw = defaultdict(int)
        for entry in all_entries:
            raw[entry.section_id, value(entry.slot.day), entry.slot.period] += 1
            req = reqs.get(entry.assignment_id)
            if req:
                for sid in occupied_section_ids_for_requirement(req, sections):
                    usage[sid, value(entry.slot.day), entry.slot.period].add(occupancy_token_for_requirement(req, sections))
        collisions = {(sid, day, period) for (sid, day, period), tokens in usage.items() if sid in base_ids and len(tokens) > 1}
        collisions.update((e.section_id, value(e.slot.day), e.slot.period) for e in entries
                          if raw[e.section_id, value(e.slot.day), e.slot.period] > 1)
        add('enforce_section_conflicts', 'Μη ταυτόχρονη διδασκαλία μαθητικών ομάδων', len(collisions),
            'Κοινός έλεγχος των πραγματικών μαθητικών ομάδων των αναθέσεων. Οι δηλωμένες παράλληλες ομάδες μετρούν με τη δική τους ταυτότητα.')
        rows[-1]['relation'] = 'shared'
    if rules.avoid_student_gaps and base_ids:
        from src.services.pupil_coverage import pupil_schedule_rows, pupil_gap_errors
        pupil_rows, errors = pupil_schedule_rows(data, data.base_schedule)
        own_rows = [r for r in pupil_rows if r['section_id'] in base_ids]
        units = None if errors or any(r['uncertain'] for r in own_rows) else len(pupil_gap_errors(own_rows))
        add('avoid_student_gaps', 'Συνέχεια διδασκαλίας μαθητών', units,
            'Κοινός έλεγχος κενών των μαθητικών ομάδων των σχετικών τμημάτων. Αβέβαιη σύνθεση ομάδων δεν πιστοποιείται ως ικανοποιημένη.')
        rows[-1]['relation'] = 'shared'
    if rules.enforce_different_days_for_short_subjects:
        from src.services.subject_distribution import audit_subject_distribution, POLICY_VERSION
        try:
            distribution = audit_subject_distribution(data, data.base_schedule)
        except ValueError as exc:
            add('weekly_subject_distribution', 'Κατανομή όλων των μαθημάτων στην εβδομάδα', None,
                str(exc))
            rows[-1]['relation'] = 'shared'
        else:
            for audited in distribution:
                if teacher.id not in audited['teacher_ids']:
                    continue
                loads = ' · '.join(f"{DAY_NAMES.get(day, day)}: {hours}" for day, hours in audited['daily_loads'].items())
                detail = (f"{audited['weekly_hours']} ώρες · τουλάχιστον {audited['minimum_days']} ημέρες · "
                          f"κανονικό ημερήσιο όριο {audited['daily_cap']} · "
                          f"ρητές εξαιρέσεις συνεχόμενων: {len(audited['block_rule_ids'])}. "
                          f"Η διαθεσιμότητα δεν χαλαρώνει τον υποχρεωτικό κανόνα. {loads}")
                add(audited['rule_id'], 'Κατανομή όλων των μαθημάτων στην εβδομάδα',
                    audited['violation_units'], detail, target=audited['label'])
                rows[-1].update(constraint_type='weekly_subject_distribution', scope='subject',
                    target_id=audited['subject_id'], relation='shared', policy_version=POLICY_VERSION,
                    days=audited['days'], minimum_days=audited['minimum_days'],
                    daily_caps=audited['daily_caps'], daily_loads=audited['daily_loads'],
                    excess_periods=audited['excess_periods'], missing_days=audited['missing_days'])
    return rows
