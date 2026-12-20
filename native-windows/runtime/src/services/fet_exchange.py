"""Transactional FET exchange. Parse into a new school, preview, then commit the reviewed revision."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import tempfile
from xml.etree import ElementTree as ET

from src.data_models import SchoolScheduleInput
from src.services.schedule_quality import hard_schedule_errors
from src.services.school_data_store import SchoolDataStore, atomic_bytes, revision, validate
from src.solvers.fet_source import digest_json, problem_fingerprint

FORMAT = "school-schedule-ai/fet-v1"
LOCAL = {"assistant_settings", "wordpress_publish"}
MAX_BYTES = 64 * 1024 * 1024


def _read_file(path):
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Απαιτείται κανονικό αρχείο έως 64 MB.")
    return path.read_bytes()


def _portable(data):
    school = deepcopy(data).model_dump(mode="json", exclude=LOCAL)
    school["solver_rules"].pop("fet_executable", None)
    return school


def _attach_schedule(data, target, mapping):
    """Lock every saved hour on manual export. Solver inputs must remain free to move."""
    schedule = data.base_schedule
    if not schedule.entries():
        return
    errors = hard_schedule_errors(data, schedule, require_coverage=True)
    if errors:
        raise ValueError("Δεν εξάγεται ελλιπής ή αντικρουόμενη λύση. " + " ".join(errors[:4]))
    from src.solvers.fet_xml import constraint
    from src.solvers.fet_source import output_labels
    from src.services.fet_roundtrip import _weight, _value
    days, hours, rooms = ({v: k for k, v in table.items()} for table in output_labels(data))
    tree = ET.parse(target, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    root = tree.getroot()
    def group(tag):
        item = root.find(tag)
        return item if item is not None else ET.SubElement(root, tag)
    times, space = group("Time_Constraints_List"), group("Space_Constraints_List")
    def active_locks(nodes, tag, fields):
        locks = {}
        for node in nodes.findall(tag):
            if _value(node, "Active").lower() in {"false", "0", "no"} or _weight(node) != 100:
                continue
            key = _value(node, "Activity_Id")
            positions = locks.setdefault(key, {})
            for name in fields:
                label = _value(node, name, "Preferred_" + name)
                if label:
                    positions[name] = label
        return locks

    start_tag, room_tag = "ConstraintActivityPreferredStartingTime", "ConstraintActivityPreferredRoom"
    starts = active_locks(times, start_tag, ["Day", "Hour"])
    places = active_locks(space, room_tag, ["Room"])
    grouped = schedule.entries_by_assignment()
    changed = False

    def add_lock(nodes, locks, tag, aid, values):
        previous = locks.get(aid, {})
        if any(values.get(k) != value for k, value in previous.items()):
            raise ValueError(f"Η λύση διαφωνεί με καταχωρημένη δέσμευση FET ({aid}).")
        if previous == values:
            return False
        constraint(nodes, tag, [("Activity_Id", aid), *values.items(), ("Permanently_Locked", "false")])
        return True

    for aid, item in mapping.items():
        first = item["lesson_index"]
        duration = int(item.get("duration", 1))
        block = grouped[item["requirement_id"]][first:first + duration]
        if len(block) != duration or any(
                entry.slot.day != block[0].slot.day or entry.slot.period != block[0].slot.period + i
                or entry.room_id != block[0].room_id for i, entry in enumerate(block)):
            raise ValueError(f"Ασυνεπής διάρκεια ή αίθουσα της δραστηριότητας FET {aid}.")
        e = block[0]
        changed |= add_lock(times, starts, start_tag, aid, {"Day": days[e.slot.day], "Hour": hours[e.slot.period]})
        if e.room_id:
            changed |= add_lock(space, places, room_tag, aid, {"Room": rooms[e.room_id]})
        elif aid in places:
            raise ValueError(f"Λείπει η δεσμευμένη αίθουσα της δραστηριότητας FET {aid}.")
    if not changed:
        return  # Keep an existing complete solution byte-for-byte.
    ET.indent(tree)
    target.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True).replace(b"\r\n", b"\n"))


def export_school(data, path):
    """The plain .fet remains usable alone. Keep app-specific metadata in a separate private file."""
    from src.solvers.fet_xml import export_fet
    path = Path(path)
    if path.suffix.lower() != ".fet":
        raise ValueError("Χρειάζεται κατάληξη .fet.")
    data = deepcopy(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        target = Path(folder) / "school.fet"
        mapping = export_fet(data, target)
        _attach_schedule(data, target, mapping)
        xml = _read_file(target)
        school = _portable(data)
        meta = {"format": FORMAT, "xml_sha256": revision(xml), "school": school,
                "school_sha256": digest_json(school)}
        aux = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode()
        if len(aux) > MAX_BYTES:
            raise ValueError("Το συνοδευτικό αρχείο υπερβαίνει το όριο της εισαγωγής.")
        files = {path.with_suffix(".ssa.json"): aux,
                 path.with_suffix(".mapping.json"): target.with_suffix(".mapping.json").read_bytes(),
                 path: xml}
        prior = {p: _read_file(p) if p.exists() else None for p in files}
        if prior[path.with_suffix(".ssa.json")] is not None:
            if json.loads(prior[path.with_suffix(".ssa.json")]).get("format") != FORMAT:
                raise ValueError("Υπάρχει άλλο συνοδευτικό αρχείο. Επιλέξτε διαφορετικό όνομα.")
        written = []
        try:
            for dest, raw in files.items():
                atomic_bytes(dest, raw)
                written.append(dest)
        except Exception:
            for dest in reversed(written):
                if prior[dest] is None:
                    dest.unlink(missing_ok=True)
                else:
                    atomic_bytes(dest, prior[dest])
            raise
    return mapping


def checked_commit(store, previous, expected, payload):
    """Verify the exact recovery copy before write. The store checks the revision again under lock."""
    if expected == "missing":
        original = json.dumps(previous, ensure_ascii=False, indent=2).encode()
    else:
        original = store.path.read_bytes()
        if revision(original) != expected:
            raise ValueError("Τα δεδομένα άλλαξαν. Επαναλάβετε την προεπισκόπηση.")
    validate(original)
    import uuid
    directory = store.path.parent / "schedule_archives" / "fet"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup = directory / ("school-before-" + uuid.uuid4().hex + ".json")
    atomic_bytes(backup, original)
    if backup.read_bytes() != original:
        raise ValueError("Αποτυχία επαλήθευσης αντιγράφου. Δεν έγινε αλλαγή.")
    store.write(payload, expected)
    return str(backup)


def _new_school(parsed, xml):
    rows = []
    for index, raw in enumerate(parsed.assignments, 1):
        row = dict(raw)
        row.setdefault("id", f"FET_ASN_{index}")
        row["schedule_entries"] = []
        rows.append(row)
    for entry in parsed.scheduled_entries:
        rows[entry["assignment_index"]]["schedule_entries"].append(
            {k: entry.get(k) for k in ("day", "period", "room_id")})
    # Construct legacy inputs and the core model together. Rebuilding legacy rows from an
    # existing school's requirements here previously erased the newly imported hours.
    data = SchoolScheduleInput(
        school_name=parsed.school_name or "FET", days=parsed.days, periods_per_day=parsed.periods_per_day,
        teachers=parsed.teachers, subjects=parsed.subjects, rooms=parsed.rooms,
        sections=parsed.sections, constraints=parsed.constraints, assignments=rows,
        solver_rules={"enforce_teacher_daily_presence": False, "enforce_max_continuous": False,
                      "avoid_student_gaps": False, "enforce_different_days_for_short_subjects": False,
                      "solver_engine": "fet" if parsed.native_only_rules else "ortools"})
    if len(data.base_schedule.entries()) != len(parsed.scheduled_entries):
        raise ValueError("Δεν διατηρήθηκαν όλες οι τοποθετήσεις του FET.")
    data.fet_source = dict(xml=xml.decode("utf-8"), fingerprint=problem_fingerprint(data),
                           native_only_rules=parsed.native_only_rules, activity_map=parsed.activity_map,
                           room_ids=parsed.room_ids_by_name)
    return data


def _counts(data):
    return dict(teachers=len(data.teachers), subjects=len(data.subjects), sections=len(data.sections),
                students=sum(s.count for s in data.sections if not s.is_teaching_group),
                rooms=len(data.rooms), assignments=len(data.teaching_requirements),
                hours=sum(r.hours_per_week for r in data.teaching_requirements),
                constraints=len(data.constraints), scheduled=len(data.base_schedule.entries()))


def _validate(data):
    for group in (data.teachers, data.subjects, data.sections, data.rooms, data.teaching_requirements, data.constraints):
        if len({x.id for x in group}) != len(group):
            raise ValueError("Διπλά αναγνωριστικά. Η εισαγωγή σταμάτησε.")
    people = {t.id for t in data.teachers}
    rooms = {t.id for t in data.rooms}
    subjects = {t.id for t in data.subjects}
    sections = {t.id for t in data.sections}
    for row in data.teaching_requirements:
        if (row.teacher_id not in people or (row.co_teacher_id and row.co_teacher_id not in people)
                or row.subject_id not in subjects or row.section_id not in sections
                or (row.room_id and row.room_id not in rooms)):
            raise ValueError("Υπάρχει ανάθεση με άγνωστη αναφορά.")
    if data.base_schedule.entries():
        errors = hard_schedule_errors(data, data.base_schedule, require_coverage=True)
        if errors:
            raise ValueError("Μη έγκυρο πρόγραμμα. " + " ".join(errors[:5]))


def import_school(payload, *, preview=False, manager=None):
    from src.state_manager import DATA_FILE
    if not isinstance(payload, dict) or not payload.get("path"):
        raise ValueError("Επιλέξτε αρχείο FET.")
    path = Path(payload["path"]).expanduser().resolve()
    xml = _read_file(path)
    if path.suffix.lower() != ".fet" or b"\x00" in xml or b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
        raise ValueError("Μη αποδεκτό αρχείο FET.")
    store = SchoolDataStore(manager.file_path if manager is not None else DATA_FILE)
    previous, expected = store.read()
    old = SchoolScheduleInput.model_validate(previous)
    companion = path.with_suffix(".ssa.json")
    extra = _read_file(companion) if companion.exists() else None
    token = digest_json([str(path), revision(xml), revision(extra), str(store.path), expected])
    if not preview and (payload.get("confirm") is not True or payload.get("preview_token") != token):
        raise ValueError("Χρειάζεται νέα προεπισκόπηση και επιβεβαίωση του αρχείου και του σχολείου.")
    warnings = []
    blocked = []
    restored = False
    if extra is not None:
        package = json.loads(extra)
        if (package.get("format") != FORMAT or package.get("xml_sha256") != revision(xml)
                or package.get("school_sha256") != digest_json(package.get("school"))):
            raise ValueError("Το αρχείο .ssa.json δεν συμφωνεί με το FET. Επιλέξτε το σωστό ζεύγος ή εισαγάγετε ξεχωριστό αντίγραφο μόνο του .fet.")
        data = SchoolScheduleInput.model_validate(package["school"])
        # A matching pair of hashes alone does not show that the school describes this XML.
        # Recreate its external representation without running either solver.
        from src.solvers.fet_xml import export_fet
        with tempfile.TemporaryDirectory() as tmp:
            rebuilt = Path(tmp) / "school.fet"
            mapping = export_fet(data, rebuilt)
            _attach_schedule(data, rebuilt, mapping)
            # Both original hashes were checked above. Older Windows exports use CRLF.
            if rebuilt.read_bytes().replace(b"\r\n", b"\n") != xml.replace(b"\r\n", b"\n"):
                raise ValueError("Τα περιεχόμενα του .ssa.json δεν αντιστοιχούν στο πρόγραμμα FET.")
        restored = True
    else:
        from src.services.fet_import import parse_fet_file
        # Parse exactly the bytes bound to this preview, even if the source is being edited.
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp) / "input.fet"
            snapshot.write_bytes(xml)
            parsed = parse_fet_file(snapshot)
        blocked = list(parsed.blocking_issues)
        warnings.extend(parsed.warnings)
        if blocked:
            if not preview:
                raise ValueError(" ".join(blocked[:4]))
            return dict(status="ok", saved=False, preview_token=token, counts={}, can_import=False,
                        blocking_issues=blocked, warnings=warnings, summary="Η εισαγωγή σταμάτησε πριν από την αποθήκευση.")
        data = _new_school(parsed, xml)
        warnings.append("Μόνο .fet. Οι εφημερίες, τα έκτακτα και οι τοπικές ρυθμίσεις του άλλου σχολείου δεν περιλαμβάνονται.")
    # Never trust a foreign executable path or import account credentials.
    data.solver_rules.fet_executable = old.solver_rules.fet_executable
    data.assistant_settings = old.assistant_settings
    data.wordpress_publish = old.wordpress_publish
    _validate(data)
    counts = _counts(data)
    source = data.fet_source or {}
    root = ET.fromstring(xml)
    n_constraints = sum(len(root.findall(group + "/*")) for group in
                        ("Time_Constraints_List", "Space_Constraints_List"))
    counts["fet_constraints"] = n_constraints
    if source.get("native_only_rules"):
        warnings.append("Για νέα επίλυση με όλους τους κανόνες απαιτείται το εξωτερικό FET.")
    if not counts["assignments"]:
        warnings.append("Το αρχείο δεν περιέχει ενεργές αναθέσεις.")
    def quantity(key, singular, plural):
        value = counts[key]
        return f"{value} {singular if value == 1 else plural}"

    entities = [quantity("teachers", "εκπαιδευτικός", "εκπαιδευτικοί"),
                quantity("subjects", "μάθημα", "μαθήματα"), quantity("sections", "τμήμα", "τμήματα"),
                quantity("students", "μαθητής", "μαθητές"), quantity("rooms", "αίθουσα", "αίθουσες")]
    items = [quantity("assignments", "ανάθεση", "αναθέσεις"), quantity("hours", "ώρα", "ώρες"),
             quantity("scheduled", "τοποθέτηση", "τοποθετήσεις")]
    rules = [quantity("fet_constraints", "κανόνας XML", "κανόνες XML"),
             quantity("constraints", "κανόνας εφαρμογής", "κανόνες εφαρμογής")]
    summary = (f"{data.school_name} · " + ", ".join(entities) + ".\n"
               + ", ".join(items) + ". " + ", ".join(rules) + ".\n"
               + ("Με το συνοδευτικό .ssa.json. " if restored else "")
               + "Το σχολείο, το πρόγραμμα, τα έκτακτα και οι εφημερίες αντικαθίστανται. "
                 "Θα αποθηκευτεί και θα ελεγχθεί πρώτα πλήρες αντίγραφο του τρέχοντος σχολείου.")
    result = dict(status="ok", saved=False, preview_token=token, can_import=True, summary=summary,
                  counts=counts, warnings=list(dict.fromkeys(warnings)), blocking_issues=[], errors=[],
                  schedule_entry_count=counts["scheduled"], restored_sidecar=restored)
    if preview:
        return result
    # Keep local extensions that are outside the school model. Never overlay old legacy assignments.
    new = {k: v for k, v in previous.items() if k not in SchoolScheduleInput.model_fields}
    new.update(data.model_dump(mode="json"))
    check = SchoolScheduleInput.model_validate(new)
    if _counts(check) != _counts(data) or _portable(check) != _portable(data):
        raise ValueError("Η επαλήθευση επαναφόρτωσης απέτυχε. Δεν έγινε αποθήκευση.")
    backup = checked_commit(store, previous, expected, new)
    if manager is not None:
        manager.data = data
        manager._data_revision = store.read()[1]
    result.update(saved=True, backup_path=backup,
                  applied=[f"Εισαγωγή FET · {counts['assignments']} αναθέσεις, {counts['hours']} ώρες, "
                           f"{counts['scheduled']} τοποθετήσεις. Αντίγραφο στο {backup}"])
    return result
