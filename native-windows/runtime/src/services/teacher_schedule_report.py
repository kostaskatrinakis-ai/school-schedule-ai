"""Transparent teacher reports from actual selected entries and active inputs."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json

from src.services.editable_schedule_rules import active_constraints
from src.services.report_rule_evidence import DAY_NAMES, derived_teacher_evidence, relevant_rule_ids, value
from src.services.teacher_load_balance import available_teacher_days, assigned_teacher_hours
from src.solvers.common import assignment_shadow_ids
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement


PROOF_LIMIT = ('Τα στοιχεία περιγράφουν το επιλεγμένο πρόγραμμα και τους ενεργούς κανόνες. '
               'Δεν υπάρχει πιστοποιημένο κάτω όριο κενών ανά εκπαιδευτικό· '
               'δεν αποδεικνύεται ότι τα κενά είναι αναπόφευκτα ή ότι η ατομική κατανομή είναι βέλτιστη.')
SHARED_LIMIT = ('Οι κοινοί κανόνες αφορούν ολόκληρο το δηλωμένο μάθημα, τμήμα, αίθουσα ή σχολείο. '
                'Η συσχέτισή τους με τις αναθέσεις δεν αποδεικνύει ότι προκάλεσαν συγκεκριμένο κενό.')


def _digest(raw):
    return hashlib.sha256(json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def report_basis(data, schedule):
    entries = sorted((e.model_dump(mode='json') for e in schedule.entries()),
                     key=lambda row: json.dumps(row, sort_keys=True))
    rules = {'constraints': [c.model_dump(mode='json') for c in active_constraints(data)],
             'solver_rules': data.solver_rules.model_dump(mode='json'),
             'frame': data.schedule_frame.model_dump(mode='json'),
             'requirements': [r.model_dump(mode='json') for r in data.teaching_requirements],
             'rooms': [dict(id=r.id, enabled=r.availability_enabled,
                            unavailable_slots=[s.model_dump(mode='json') for s in r.unavailable_slots]) for r in data.rooms],
             'subject_rooms': {s.id: s.required_room_id for s in data.subjects},
             'leadership': [data.director_teacher_id, data.deputy_teacher_id],
             'sections': [s.model_dump(mode='json') for s in data.sections],
             'teacher_hours': {t.id: t.max_weekly_hours for t in data.teachers}, 'school_type': value(data.school_type),
             'teacher_travel': [s.model_dump(mode='json') for s in data.teacher_travel],
             'external_schools': [s.model_dump(mode='json') for s in data.external_schools],
             'external_teaching': [r.model_dump(mode='json') for r in data.external_teaching],
             'teacher_workload_targets': [t.model_dump(mode='json') for t in data.teacher_workload_targets]}
    return dict(schedule_digest=_digest(entries), rules_digest=_digest(rules), evidence_level='observed_schedule',
                source_label='Επιλεγμένο εβδομαδιαίο πρόγραμμα · ενεργές αποθηκευμένες ρυθμίσεις',
                proof_limit=PROOF_LIMIT, shared_rule_limit=SHARED_LIMIT)


def objective_context(data):
    titles = [('optimize_teacher_gaps', 'Μείωση εσωτερικών κενών εκπαιδευτικών'),
              ('optimize_gap_fairness', 'Ισοκατανομή εβδομαδιαίων κενών εκπαιδευτικών'),
              ('optimize_fair_distribution', 'Ισορροπία φόρτου εκπαιδευτικών στις διαθέσιμες ημέρες'),
              ('optimize_section_gaps', 'Μείωση κενών τμημάτων'),
              ('optimize_daily_load_balance', 'Ισορροπία ημερήσιου φόρτου μαθητών'),
              ('optimize_first_last_period_distribution', 'Κατανομή πρώτων και τελευταίων ωρών')]
    return [dict(key=key, label=title, enabled=bool(getattr(data.solver_rules, key, False)),
                 message='Ενεργός στόχος προτίμησης.' if getattr(data.solver_rules, key, False) else 'Ανενεργός στόχος.')
            for key, title in titles]


def _related_sections(data, requirements, entries):
    sections = build_sections_by_id(data.sections)
    ids = {r.section_id for r in requirements} | {e.section_id for e in entries}
    for req in requirements:
        ids.update(occupied_section_ids_for_requirement(req, sections))
    # Complementary groups share staffing context with their declared base.
    for section in data.sections:
        if ids.intersection(section.member_section_ids):
            ids.add(section.id)
    return ids


def build_teacher_reports(data, schedule, evidence, staffing):
    names = {kind: {row.id: row.name or row.id for row in getattr(data, kind)}
             for kind in ['subjects', 'sections', 'rooms']}
    by_teacher = defaultdict(list)
    for entry in schedule.entries():
        for tid in {entry.teacher_id, entry.co_teacher_id} - {None, ''}:
            by_teacher[tid].append(entry)
    scheduled = schedule.entries_by_assignment()
    required = {r.id: r for r in data.teaching_requirements}
    frame_days = [value(d) for d in data.schedule_frame.days]
    shadow = assignment_shadow_ids(data)
    from src.services.external_school_calendar import external_calendar, actual_transit_periods, external_teaching_hours
    calendar = external_calendar(data)
    from src.services.external_schedule_display import external_teacher_slots
    external_slots = external_teacher_slots(data)
    reports = []
    for teacher in sorted(data.teachers, key=lambda t: (t.name, t.id)):
        entries = by_teacher[teacher.id]
        requirements = [r for r in data.teaching_requirements if r.id not in shadow and teacher.id in {r.teacher_id, r.co_teacher_id}]
        days = []
        actual_days = set(value(e.slot.day) for e in entries)
        for day in frame_days + sorted(actual_days - set(frame_days)):
            own = sorted([e for e in entries if value(e.slot.day) == day], key=lambda e: (e.slot.period, e.assignment_id, e.room_id or ''))
            local_periods = {e.slot.period for e in own}
            cell = calendar.get((teacher.id,day),{})
            external_periods = cell.get("teaching",set())
            periods = sorted(local_periods | external_periods)
            transit = actual_transit_periods(data,cell,periods)
            gaps = [p for p in range(min(periods), max(periods) + 1) if p not in periods and p not in transit] if periods else []
            collisions = [p for p in periods if sum(e.slot.period == p for e in own) > 1]
            lessons = [dict(period=e.slot.period, subject=names['subjects'].get(e.subject_id, e.subject_id),
                            section=names['sections'].get(e.section_id, e.section_id),
                            room=names['rooms'].get(e.room_id, e.room_id or 'Δεν έχει οριστεί'),
                            co_teaching=bool(e.co_teacher_id)) for e in own]
            for period in sorted(external_periods):
                for overlay in external_slots.get((teacher.id, day, period), []):
                    if overlay['external_kind'] == 'teaching':
                        lessons.append(dict(period=period, subject='Άλλο σχολείο' + (' · ' + overlay['subject'] if overlay['subject'] else ''),
                            section=' · '.join(v for v in (overlay['school'], overlay['section']) if v),
                            room='—', co_teaching=False, external=True))
            days.append(dict(day=day, day_label=DAY_NAMES.get(day, day), lesson_periods=periods, gap_periods=gaps,
                             local_periods=sorted(local_periods),external_periods=sorted(external_periods),travel_periods=sorted(transit), manual_travel_periods=sorted(cell.get("manual_travel",set())),load_complete=cell.get('complete',True),
                             total_hours=len(periods), total_gaps=len(gaps), first_period=min(periods) if periods else None,
                             last_period=max(periods) if periods else None, span_periods=max(periods)-min(periods)+1 if periods else 0,
                             collision_periods=collisions, lessons=lessons))
        assignment_rows = []
        for req in requirements:
            count = sum(teacher.id in {e.teacher_id, e.co_teacher_id} for e in scheduled.get(req.id, []))
            assignment_rows.append(dict(subject=names['subjects'].get(req.subject_id, req.subject_id),
                                        section=names['sections'].get(req.section_id, req.section_id),
                                        assigned_hours=req.hours_per_week, scheduled_hours=count,
                                        missing_hours=max(0, req.hours_per_week-count), extra_hours=max(0, count-req.hours_per_week),
                                        co_teaching=req.co_teacher_id == teacher.id))
        missing = sum(row['missing_hours'] for row in assignment_rows)
        unexpected = sum(e.assignment_id not in required or teacher.id not in
                         {required[e.assignment_id].teacher_id, required[e.assignment_id].co_teacher_id} for e in entries)
        extra = sum(row['extra_hours'] for row in assignment_rows) + unexpected
        available = available_teacher_days(data, teacher.id)
        assigned = assigned_teacher_hours(data, teacher.id)
        external_hours = external_teaching_hours(data,teacher.id)
        local_hours = sum(len(d["local_periods"]) for d in days)
        target = (assigned+external_hours) / len(available) if available else 0.0
        total_hours = sum(d['total_hours'] for d in days)
        total_gaps = sum(d['total_gaps'] for d in days)
        selected_rules = relevant_rule_ids(data, teacher.id, entries)
        rules = [dict(row, relation=selected_rules[row['constraint_id']]) for row in evidence if row['constraint_id'] in selected_rules]
        preference_rows = [dict(row, constraint_id=row['constraint_id'] + ':staffing_minimum_preference',
                                label='Ημερήσιος στόχος μαθητών με ελλείψεις στελέχωσης', is_hard=False,
                                status='violated', violation_units=row['minimum_preference_units'],
                                message=f"Ο κοινός στόχος αποκλίνει κατά {row['minimum_preference_units']} διδακτικές περιόδους.",
                                source='Χωριστή προτίμηση του κανόνα πρόωρης λήξης')
                           for row in rules if row.get('minimum_preference_units', 0) > 0]
        rules += preference_rows
        rules += derived_teacher_evidence(data, teacher, days, entries, available, assigned, missing,
                                          extra)
        sections = _related_sections(data, requirements, entries)
        deficits = [dict(section=row['section_name'], subject=row['subject_name'], missing_hours=row['missing_hours'],
                         message=f"{row['section_name']} · {row['subject_name']}: {row['missing_hours']} ώρες χωρίς ανάθεση εκπαιδευτικού.")
                    for row in staffing if row['section_id'] in sections]
        observations = [f'{total_hours} πραγματικές διδακτικές περίοδοι σε {sum(bool(d["lesson_periods"]) for d in days)} ημέρες· {total_gaps} εσωτερικά κενά.',
                        'Ο έλεγχος χρησιμοποιεί τις σημερινές ενεργές αποθηκευμένες ρυθμίσεις. Δεν ανακατασκευάζει παλαιότερα βάρη ή την αιτία επιλογής μιας τοποθέτησης.',
                        'Κενό μετρά μόνο η κενή περίοδος ανάμεσα στην πρώτη και την τελευταία διδασκαλία της ίδιας ημέρας. Δεν περιλαμβάνονται ώρες πριν/μετά ούτε διαλείμματα.',
                        'Η συνδιδασκαλία προσμετράται και στους δύο εκπαιδευτικούς. Ταυτόχρονες τοποθετήσεις μετρούν ως μία περίοδος και επισημαίνονται ως σύγκρουση.',
                        f'Ανατεθειμένες ώρες: {assigned}. Ο αριθμητικός στόχος στις {len(available)} διαθέσιμες ημέρες είναι {target:.2f} ώρες/ημέρα. Είναι μέτρο σύγκρισης, όχι υποχρεωτικό ίσο ωράριο.']
        if any(r.teacher_id==teacher.id for r in [*data.external_teaching, *data.teacher_travel]):
            observations[0] = f'{local_hours} διδακτικές ώρες στο τοπικό σχολείο · {external_hours} σε άλλα σχολεία · {total_hours} συνολικά. Οι {assigned} τοπικές αναθέσεις παραμένουν χωριστές.'
            observations[2] = 'Κενό είναι η ελεύθερη περίοδος ανάμεσα σε πραγματικές διδασκαλίες. Ο αναγκαίος χρόνος μετακίνησης εμφανίζεται χωριστά και δεν μετρά ως διδακτική ώρα ή αποτρέψιμο κενό.'
            observations[-1] = f'Τοπικές αναθέσεις: {assigned} · εξωτερικές ώρες: {external_hours}. Στόχος σύγκρισης συνολικής κατανομής: {target:.2f} ώρες/ημέρα.'
            if any(not d['load_complete'] for d in days):
                observations.append('Το συνολικό διδακτικό ωράριο είναι ελλιπές: συμπλήρωσε τις ακριβείς ώρες στις ολόκληρες ημέρες άλλου σχολείου.')
        if missing:
            observations.append(f'{missing} ώρες καταχωρισμένων αναθέσεων δεν τοποθετήθηκαν. Δεν αποτελούν έλλειψη ανάθεσης εκπαιδευτικού.')
        if unexpected:
            observations.append(f'{unexpected} πραγματικές τοποθετήσεις δεν αντιστοιχούν σε ανάθεση αυτού του εκπαιδευτικού και χρειάζονται έλεγχο.')
        if not entries:
            observations.append('Δεν υπάρχει τοποθετημένη διδασκαλία για τον εκπαιδευτικό στο επιλεγμένο πρόγραμμα.')
        if any(d['collision_periods'] for d in days):
            observations.append('Υπάρχουν ταυτόχρονες τοποθετήσεις εκπαιδευτικού· οι περίοδοι σύγκρουσης εμφανίζονται ανά ημέρα.')
        if any(value(e.slot.day) not in frame_days or e.slot.period > data.schedule_frame.periods_per_day for e in entries):
            observations.append('Υπάρχουν τοποθετήσεις εκτός του ενεργού πλαισίου ωρών/ημερών. Εμφανίζονται ως έχουν και χρειάζονται έλεγχο.')
        reports.append(dict(teacher_id=teacher.id, teacher_name=teacher.name or "Εκπαιδευτικός χωρίς όνομα", total_hours=total_hours, total_gaps=total_gaps,
                            local_hours=local_hours,external_hours=external_hours,load_complete=all(d["load_complete"] for d in days),
                            days_present=sum(bool(d['lesson_periods']) for d in days), assigned_hours=assigned,
                            declared_weekly_hours=teacher.max_weekly_hours, missing_hours=missing,
                            extra_hours=extra, lesson_entry_count=len(entries),
                            available_days=available, target_per_day=round(target, 6),
                            daily_deviation=round(sum(abs(d['total_hours']-target) for d in days if d['day'] in available), 6),
                            days=days, assignments=assignment_rows, rules=rules, staffing_deficits=deficits,
                            observations=observations, proof_limit=PROOF_LIMIT, shared_rule_limit=SHARED_LIMIT))
    return reports
