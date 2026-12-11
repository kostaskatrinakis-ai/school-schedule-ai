"""Save one teacher's school and weekly commitments as a single validated change."""
import uuid

from src.domain.external_school import ExternalSchool, ExternalTeaching
from src.services.external_school_calendar import external_input_errors


def apply_teaching_plan(data, parsed):
    """Return a validated copy; a rejected day must never leave a saved school."""
    school_raw = parsed.get("school")
    commitments_raw = parsed.get("commitments")
    replace = parsed.get("replace_unavailability", False)
    if not isinstance(school_raw, dict):
        raise ValueError("Συμπλήρωσε το άλλο σχολείο και αν συστεγάζεται με το σχολείο μας.")
    if not isinstance(commitments_raw, list) or not commitments_raw:
        raise ValueError("Επίλεξε τουλάχιστον μία ημέρα και τις ώρες στο άλλο σχολείο.")
    if not isinstance(replace, bool):
        raise ValueError("Η αντικατάσταση παλιών απαγορεύσεων χρειάζεται ρητή επιλογή.")
    school_raw = dict(school_raw)
    school_raw.setdefault("id", "EXT_SCHOOL_" + uuid.uuid4().hex[:12])
    school = ExternalSchool.model_validate(school_raw)
    if not school.details_known:
        raise ValueError("Δήλωσε αν τα σχολεία συστεγάζονται ή τον απαιτούμενο χρόνο μετακίνησης.")
    if not school.co_located and school.travel_periods < 1:
        raise ValueError("Για άλλη τοποθεσία, επίλεξε τουλάχιστον μία διδακτική περίοδο μετακίνησης.")

    commitments = []
    for raw in commitments_raw:
        if not isinstance(raw, dict):
            raise ValueError("Κάθε ημέρα χρειάζεται έγκυρη δήλωση ωρών.")
        raw = dict(raw)
        raw.setdefault("id", "EXT_TEACH_" + uuid.uuid4().hex[:12])
        raw.setdefault("school_id", school.id)
        row = ExternalTeaching.model_validate(raw)
        if row.school_id != school.id:
            raise ValueError("Οι ώρες της δήλωσης πρέπει να αφορούν το επιλεγμένο σχολείο.")
        commitments.append(row)
    ids = {row.id for row in commitments}
    if len(ids) != len(commitments):
        raise ValueError("Η ίδια δήλωση ημέρας περιλαμβάνεται δύο φορές.")
    if len({row.teacher_id for row in commitments}) != 1:
        raise ValueError("Επίλεξε έναν εκπαιδευτικό για αυτή τη δήλωση.")
    existing = {row.id: row for row in data.external_teaching}
    if any(row.id in existing and existing[row.id].teacher_id != row.teacher_id for row in commitments):
        raise ValueError("Δεν μπορεί να αλλάξει ο εκπαιδευτικός μιας υπάρχουσας δήλωσης.")
    replaced_ids = _weekly_replacement_ids(data, parsed, commitments, school.id)
    if replaced_ids and any(row.id in existing and row.id not in replaced_ids for row in commitments):
        raise ValueError("Μια καταχώριση ανήκει σε άλλο σχολείο. Άνοιξε ξανά τις ώρες του επιλεγμένου σχολείου.")
    previous_school = next((row for row in data.external_schools if row.id == school.id), None)
    if "original_school" in parsed:
        original = ExternalSchool.model_validate(parsed["original_school"])
        if previous_school is None or original != previous_school:
            raise ValueError("Τα στοιχεία του σχολείου άλλαξαν όσο η φόρμα ήταν ανοικτή. "
                             "Άνοιξε ξανά «Σχολείο & ώρες» πριν αποθηκεύσεις.")
    if previous_school is not None and not previous_school.details_known:
        # Grid-created unknown schools may group unrelated teachers. Completing
        # one teacher's details must not assign everyone else to that campus.
        school = school.model_copy(update={"id": "EXT_SCHOOL_" + uuid.uuid4().hex[:12]})
        commitments = [row.model_copy(update={"school_id": school.id}) for row in commitments]

    candidate = data.model_copy(deep=True)
    candidate.external_schools = [row for row in candidate.external_schools if row.id != school.id] + [school]
    candidate.external_teaching = [row for row in candidate.external_teaching if row.id not in ids | replaced_ids] + commitments
    errors = external_input_errors(candidate)
    if errors:
        raise ValueError("\n".join(errors))
    if replace:
        from src.services.external_school_service import _remove_replaced_unavailability
        for row in commitments:
            _remove_replaced_unavailability(candidate, row)
    return candidate


def _weekly_replacement_ids(data, parsed, commitments, school_id):
    """Only replace the exact school week that the user opened for editing."""
    if "original_commitments" not in parsed:
        return set()
    originals = parsed["original_commitments"]
    if not isinstance(originals, list) or not originals or any(not isinstance(row, dict) for row in originals):
        raise ValueError("Δεν βρέθηκαν οι αρχικές ώρες. Άνοιξε ξανά το σχολείο για επεξεργασία.")
    rows = [ExternalTeaching.model_validate(row) for row in originals]
    teacher_id = commitments[0].teacher_id
    if any(row.teacher_id != teacher_id or row.school_id != school_id for row in rows):
        raise ValueError("Οι αρχικές ώρες πρέπει να αφορούν τον ίδιο εκπαιδευτικό και σχολείο.")
    expected = {row.id: row.model_dump(mode="json") for row in rows}
    current = {row.id: row.model_dump(mode="json") for row in data.external_teaching
               if row.teacher_id == teacher_id and row.school_id == school_id}
    if len(expected) != len(rows) or expected != current:
        raise ValueError("Οι ώρες αυτού του σχολείου άλλαξαν όσο η φόρμα ήταν ανοικτή. "
                         "Δεν αποθηκεύτηκε καμία αλλαγή. Άνοιξε ξανά «Σχολείο & ώρες» για να δεις τις τελευταίες καταχωρίσεις.")
    return set(expected)
