"""Atomic, revision-checked editing of all group memberships of one base class."""
import json
from pathlib import Path
from src.data_models import SchoolScheduleInput
from src.services.pupil_membership import number_label, parse_numbers
from src.services.teaching_group_membership import teaching_group_membership_errors


def pupil_memberships(payload, data_path=None):
    try:
        if isinstance(payload, str):
            payload = json.loads(payload)
        if data_path is None:
            from src.state_manager import DATA_FILE
            data_path = DATA_FILE
        from src.services.school_data_store import SchoolDataStore
        store = SchoolDataStore(Path(data_path))
        raw, revision = store.read()
        data = SchoolScheduleInput.model_validate(raw)
        base = next((s for s in data.sections if s.id == payload.get('base_id') and not s.is_teaching_group), None)
        if base is None:
            raise ValueError('Επίλεξε ένα υπάρχον βασικό τμήμα.')
        groups = [s for s in data.sections if s.is_teaching_group and base.id in s.member_section_ids]
        if payload.get('action', 'read') == 'save':
            if payload.get('expected_revision') != revision:
                raise ValueError('Τα δεδομένα άλλαξαν. Κλείσε και άνοιξε ξανά τη σύνθεση μαθητικών ομάδων.')
            values = payload.get('memberships')
            if not isinstance(values, dict) or set(values) != {s.id for s in groups}:
                raise ValueError('Χρειάζεται η πλήρης λίστα ομάδων του επιλεγμένου τμήματος.')
            for group in groups:
                text = values[group.id]
                if text is None or not str(text).strip():
                    group.member_student_numbers.pop(base.id, None)
                else:
                    group.member_student_numbers[base.id] = parse_numbers(text, base.count)
            errors = teaching_group_membership_errors(data)
            if errors:
                raise ValueError('\n'.join(errors))
            # Preserve every unrelated document field and stored timetable exactly.
            changed = {g.id: g.member_student_numbers for g in groups}
            for row in raw['sections']:
                if row['id'] in changed:
                    row['member_student_numbers'] = changed[row['id']]
            revision = store.write(raw, revision)
        elif payload.get('action', 'read') != 'read':
            raise ValueError('Άγνωστη ενέργεια σύνθεσης ομάδων.')
        return dict(status='ok', saved=payload.get('action') == 'save', base_id=base.id,
            base_name=base.name, pupil_count=base.count, expected_revision=revision,
            groups=[dict(id=g.id, name=g.name, parallel_group_id=g.parallel_group_id,
                expected_count=g.member_student_counts.get(base.id, g.count if len(g.member_section_ids) == 1 else None),
                numbers=g.member_student_numbers.get(base.id),
                text=number_label(g.member_student_numbers.get(base.id, []))) for g in groups],
            applied=['Η σύνθεση μαθητικών ομάδων αποθηκεύτηκε.'] if payload.get('action') == 'save' else [])
    except Exception as exc:
        return dict(status='error', saved=False, errors=str(exc).splitlines())
