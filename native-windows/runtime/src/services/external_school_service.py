"""Validated atomic CRUD for other-school teaching, separate from local hours."""
import json
import uuid
from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherWorkloadTarget, TeacherTravel
from src.services.school_data_store import SchoolDataError
from src.services.external_school_calendar import external_input_errors, external_overview, external_schedule_errors, external_configuration_warnings, commitment_blocked_periods

COMMANDS = {"external-school-overview", "save-external-school", "save-external-teaching", "save-external-teaching-plan",
            "delete-external-teaching", "set-teacher-workload-target", "delete-external-school",
            "save-teacher-travel", "delete-teacher-travel"}


def apply_external_action(data, command, parsed):
    """Pure mutation of a caller-owned copy; import and improvement previews use it."""
    if command == "save-external-teaching-plan":
        from src.services.external_teaching_plan import apply_teaching_plan
        candidate = apply_teaching_plan(data, parsed)
        data.external_schools = candidate.external_schools
        data.external_teaching = candidate.external_teaching
        data.constraints = candidate.constraints
    elif command == "save-external-school":
        raw = dict(parsed.get("school") or {})
        raw.setdefault("id", "EXT_SCHOOL_"+uuid.uuid4().hex[:12])
        row = ExternalSchool.model_validate(raw)
        previous = next((s for s in data.external_schools if s.id == row.id), None)
        if previous is not None and not previous.details_known and any(r.school_id == row.id for r in data.external_teaching):
            raise ValueError("Οι ώρες χωρίς στοιχεία σχολείου ανήκουν σε εκπαιδευτικούς που μπορεί να εργάζονται σε διαφορετικά σχολεία. "
                             "Επίλεξε τον εκπαιδευτικό και άνοιξε «Σχολείο & ώρες» για να συμπληρώσεις τα στοιχεία του.")
        data.external_schools = [s for s in data.external_schools if s.id != row.id]+[row]
    elif command == "save-external-teaching":
        raw = dict(parsed.get("commitment") or {})
        raw.setdefault("id", "EXT_TEACH_"+uuid.uuid4().hex[:12])
        row = ExternalTeaching.model_validate(raw)
        data.external_teaching = [r for r in data.external_teaching if r.id != row.id]+[row]
        if parsed.get("replace_unavailability"):
            _remove_replaced_unavailability(data, row)
    elif command == "delete-external-teaching":
        rid = str(parsed.get("id") or "")
        if not any(r.id == rid for r in data.external_teaching):
            raise ValueError("Δεν βρέθηκε η δήλωση εξωτερικής διδασκαλίας.")
        data.external_teaching = [r for r in data.external_teaching if r.id != rid]
    elif command == "delete-external-school":
        sid = str(parsed.get("id") or "")
        if any(r.school_id == sid for r in data.external_teaching):
            raise ValueError("Το σχολείο χρησιμοποιείται σε δηλώσεις διδασκαλίας. Αφαίρεσε πρώτα αυτές τις δηλώσεις.")
        if not any(s.id == sid for s in data.external_schools):
            raise ValueError("Δεν βρέθηκε το σχολείο.")
        data.external_schools = [s for s in data.external_schools if s.id != sid]
    elif command == "save-teacher-travel":
        raw = dict(parsed.get("travel") or {})
        raw.setdefault("id", "TRAVEL_"+uuid.uuid4().hex[:12])
        row = TeacherTravel.model_validate(raw)
        data.teacher_travel = [r for r in data.teacher_travel if r.id != row.id]+[row]
    elif command == "delete-teacher-travel":
        rid = str(parsed.get("id") or "")
        if not any(r.id == rid for r in data.teacher_travel):
            raise ValueError("Δεν βρέθηκε η δήλωση μετακίνησης.")
        data.teacher_travel = [r for r in data.teacher_travel if r.id != rid]
    elif command == "set-teacher-workload-target":
        raw = dict(parsed.get("target") or {})
        tid = str(raw.get("teacher_id") or "")
        if tid not in {t.id for t in data.teachers}:
            raise ValueError("Επίλεξε υπαρκτό εκπαιδευτικό.")
        data.teacher_workload_targets = [t for t in data.teacher_workload_targets if t.teacher_id != tid]
        if raw.get("daily_hours") is not None:
            data.teacher_workload_targets.append(TeacherWorkloadTarget.model_validate(raw))
    else:
        raise ValueError("Άγνωστη ενέργεια εξωτερικής διδασκαλίας.")
    errors = external_input_errors(data)
    if errors:
        raise ValueError("\n".join(errors))
    return data


def _remove_replaced_unavailability(data, row):
    from src.solvers.common import blocked_slots_for_constraint, is_slot_availability_constraint
    day_index = list(data.schedule_frame.days).index(row.day)
    selected = commitment_blocked_periods(row,data.schedule_frame.periods_per_day)
    retained = []
    for constraint in data.constraints:
        if (getattr(constraint, "teacher_id", None) != row.teacher_id or not constraint.is_hard
                or not is_slot_availability_constraint(constraint)):
            retained.append(constraint)
            continue
        slots = blocked_slots_for_constraint(data, constraint)
        if not any(di == day_index and pi+1 in selected for di, pi in slots):
            retained.append(constraint)
            continue
        # Preserve every unselected day/hour and the original rule's metadata.
        for di, day in enumerate(data.schedule_frame.days):
            remaining = sorted(pi+1 for d, pi in slots if d == di and not (di == day_index and pi+1 in selected))
            if remaining:
                clone = constraint.model_copy(deep=True)
                clone.id = constraint.id+"_"+str(di)
                clone.day, clone.periods, clone.period = day, remaining, None
                retained.append(clone)
    data.constraints = retained


def external_school_command(command, payload=None, *, state_manager=None):
    from src.state_manager import StateManager
    manager = state_manager or StateManager()
    try:
        parsed = json.loads(payload) if isinstance(payload, str) else (payload or {})
        if not isinstance(parsed, dict):
            raise ValueError("Απαιτείται δομημένη δήλωση σχολείου ή διδασκαλίας.")
        data = manager.data.model_copy(deep=True)
        if command != "external-school-overview":
            apply_external_action(data, command, parsed)
            manager.save_data(data)
        warnings = external_schedule_errors(data, data.base_schedule) + external_configuration_warnings(data)
        if any(not r.teaching_hours_known for r in data.external_teaching):
            warnings.append("Υπάρχει ημέρα σε άλλο σχολείο με άγνωστες διδακτικές ώρες. Το συνολικό ωράριο εμφανίζεται ως ελλιπές μέχρι να συμπληρωθούν.")
        message = "Οι εξωτερικές ώρες αποθηκεύτηκαν χωριστά από το ωράριο του σχολείου."
        if command == "save-external-teaching-plan":
            message = "Το άλλο σχολείο, οι ώρες και η μετακίνηση αποθηκεύτηκαν μαζί. Θα ληφθούν υπόψη στον επόμενο υπολογισμό προγράμματος."
        elif command == "save-teacher-travel":
            message = "Οι ώρες μετακίνησης αποθηκεύτηκαν. Δεν προσμετρώνται ως διδασκαλία."
        elif command == "delete-teacher-travel":
            message = "Η χειροκίνητη δήλωση μετακίνησης αφαιρέθηκε."
        public_data = data.model_dump(mode="json")
        return {"status": "ok", "saved": command != "external-school-overview", "data": public_data,
                "overview": external_overview(data, parsed.get("teacher_id")), "warnings": warnings,
                "message": message, "errors": []}
    except (TypeError, ValueError, SchoolDataError) as exc:
        return {"status": "error", "saved": False, "errors": [str(exc)]}
