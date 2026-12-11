"""Strict, shared contract for temporary period absences and dated day repairs."""
from datetime import date

WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')


def normalize_period_absences(data, raw=None, full_day=()):
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError('Οι ωριαίες απουσίες χρειάζονται εκπαιδευτικό και συγκεκριμένες διδακτικές ώρες.')
    teachers = {t.id for t in data.teachers}
    result = {}
    for teacher, periods in raw.items():
        if teacher not in teachers:
            raise ValueError('Άγνωστος εκπαιδευτικός στις ωριαίες απουσίες. Επίλεξε ξανά το όνομα.')
        if teacher in full_day:
            raise ValueError('Ο ίδιος εκπαιδευτικός έχει δηλωθεί και για όλη την ημέρα και για συγκεκριμένες ώρες.')
        if not isinstance(periods, list) or not periods or any(
            type(p) is not int or not 1 <= p <= data.schedule_frame.periods_per_day for p in periods
        ):
            raise ValueError('Επίλεξε τουλάχιστον μία έγκυρη διδακτική ώρα απουσίας μέσα στο σχολικό ωράριο.')
        result[teacher] = sorted(set(periods))
    return result


def unavailable_at(entry, period, partial):
    return any(period in partial.get(t, []) for t in (entry.teacher_id, entry.co_teacher_id) if t)


def emergency_options(data, value):
    if data.schedule_frame.periods_per_day > 7:
        raise ValueError("Το έκτακτο υποστηρίζει σχολικό ωράριο έως την 7η ώρα. Διόρθωσε το πλαίσιο πριν από νέα προσπάθεια.")
    partial = normalize_period_absences(data, value.get('absent_teacher_periods'), value.get('absent_teacher_ids') or [])
    extend = value.get('allow_day_extension', False)
    if type(extend) is not bool:
        raise ValueError('Η επιλογή χρήσης μεταγενέστερων ωρών πρέπει να είναι ενεργή ή ανενεργή.')
    target = value.get('target_date')
    if target:
        try:
            parsed = date.fromisoformat(target)
        except (ValueError, TypeError):
            raise ValueError('Η ημερομηνία του έκτακτου πρέπει να είναι έγκυρη (ΕΕΕΕ-ΜΜ-ΗΗ).') from None
        if parsed.isoformat() != target or WEEKDAYS[parsed.weekday()] != value.get('day'):
            raise ValueError('Η ημερομηνία δεν αντιστοιχεί στην επιλεγμένη ημέρα του έκτακτου.')
    return partial, extend, target or None
