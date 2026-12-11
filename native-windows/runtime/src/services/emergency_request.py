"""Conservative local interpretation of a single teacher's dated absence request."""
import re
import unicodedata
from datetime import date, timedelta
from src.services.emergency_absence import WEEKDAYS


def fold(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.casefold()) if not unicodedata.combining(c)).replace('ς', 'σ')


def prepare_emergency_request(data, value, *, today=None):
    text = fold(str(value.get('text') or ''))
    today = today or date.today()
    def question(message):
        return dict(status='needs_clarification', saved=False, needs_clarification=True, clarification_question=message, message=message)
    if re.search(r'\bδε(?:ν)?\s+(?:θα\s+)?λειπ', text) or any(word in text for word in ('αιθουσ', 'τμημα', 'εκτοσ')):
        return question('Προσδιόρισε τις απουσίες και τις ώρες που ισχύουν, ώστε να μη χαθεί κάποιος όρος του αιτήματος.')
    tokens = set(re.findall(r'[α-ωa-z]+', text))
    matches = [t for t in data.teachers if any(len(word) >= 4 and word in tokens for word in re.findall(r'[α-ωa-z]+', fold(t.name)))]
    if len(matches) != 1:
        names = ', '.join(t.name for t in matches)
        return question('Ποιον εκπαιδευτικό εννοείς' + (f' ({names})' if names else '') + ';')
    target = None
    if 'μεθαυριο' in text: target = today + timedelta(days=2)
    elif 'αυριο' in text: target = today + timedelta(days=1)
    elif 'σημερα' in text: target = today
    else:
        iso = re.search(r'\b\d{4}-\d{2}-\d{2}\b', text)
        if iso:
            try: target = date.fromisoformat(iso.group())
            except ValueError: return question('Ποια είναι η σωστή ημερομηνία της απουσίας;')
        else:
            greek = ('δευτερα', 'τριτη', 'τεταρτη', 'πεμπτη', 'παρασκευη', 'σαββατο', 'κυριακη')
            found = [i for i, name in enumerate(greek) if name in text]
            if len(found) == 1:
                target = today + timedelta(days=(found[0] - today.weekday()) % 7)
    if target is None: return question('Για ποια ημέρα ή ημερομηνία θέλεις το έκτακτο πρόγραμμα;')
    day = WEEKDAYS[target.weekday()]
    if day not in [d.value for d in data.schedule_frame.days]:
        return question(f'Η {target.strftime("%d/%m/%Y")} δεν είναι διδακτική ημέρα στο σχολικό ωράριο. Ποια ημέρα εννοείς;')
    number_words = {'μια': '1', 'μιαν': '1', 'μιασ': '1', 'δυο': '2', 'τρεισ': '3', 'τεσσερισ': '4', 'πεντε': '5', 'εξι': '6', 'επτα': '7', 'εφτα': '7'}
    numbered = re.sub(r'\b(' + '|'.join(number_words) + r')\b', lambda m: number_words[m.group()], text)
    first = re.search(r'\b(\d+)\s*πρωτεσ?\s*(?:διδακτικεσ?\s*)?ωρεσ?', numbered)
    maximum_period = data.schedule_frame.periods_per_day
    def period_number(raw):
        try:
            period = int(raw)
        except ValueError:
            return None
        return period if 1 <= period <= maximum_period else None
    def invalid_periods():
        return question(f'Το σχολικό ωράριο έχει {maximum_period} ώρες. Ποιες από αυτές θα λείπει;')
    periods = []
    if first:
        last = period_number(first.group(1))
        if last is None: return invalid_periods()
        periods = list(range(1, last + 1))
    elif re.search(r'\bπρωτη\s*ωρα', text): periods = [1]
    else:
        span = re.search(r'(?:απο\s*)?(\d+)\s*η?\s*(?:εωσ|μεχρι|-)\s*(?:την\s*)?(\d+)\s*η?\s*ωρ', numbered)
        if span:
            start, last = period_number(span.group(1)), period_number(span.group(2))
            if start is None or last is None or start > last: return invalid_periods()
            periods = list(range(start, last + 1))
        else:
            periods = [period_number(p) for p in re.findall(r'\b(\d+)\s*η\b', numbered)]
            if None in periods: return invalid_periods()
    full_day = any(phrase in text for phrase in ('ολη την ημερα', 'ολοκληρη την ημερα', 'ολοημερ'))
    if full_day and periods: return question('Θα λείπει όλη την ημέρα ή μόνο τις συγκεκριμένες ώρες;')
    if not periods and not full_day and 'ωρ' in text:
        return question('Ποιες ακριβώς διδακτικές ώρες θα λείπει; Για παράδειγμα: «την 1η και 2η ώρα».')
    if any(p < 1 or p > maximum_period for p in periods):
        return invalid_periods()
    teacher = matches[0]
    payload = dict(day=day, target_date=target.isoformat(), absent_teacher_ids=[] if periods else [teacher.id],
        absent_teacher_periods={teacher.id: sorted(set(periods))} if periods else {}, allow_day_extension=bool(periods),
        solver_workers=2, time_budget_seconds=180)
    when = 'μόνο την ' + ', '.join(f'{p}η' for p in sorted(set(periods))) + ' ώρα' if periods else 'όλη την ημέρα'
    return dict(status='ok', saved=False, payload=payload,
        message=f'{teacher.name} · {target.strftime("%d/%m/%Y")} · απουσία {when}.',
        interpretation=dict(teacher_id=teacher.id, teacher_name=teacher.name, target_date=target.isoformat(), periods=sorted(set(periods))))
