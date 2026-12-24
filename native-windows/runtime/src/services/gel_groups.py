"""Day GEL setup. Persist ordinary Section records, compatible with archives and the solver."""
from collections import defaultdict
from hashlib import sha256
import json

from src.data_models import Section, SchoolType
from src.greek_curriculum import get_default_subjects
from src.gel_curriculum import GEL_HOURS, GEL_TRACKS, gel_grade_key
from src.services.pupil_membership import parse_numbers, number_label

LABELS = dict(humanities="Ανθρωπιστικών Σπουδών", science="Θετικών Σπουδών",
              health="Σπουδών Υγείας", economics="Οικονομίας και Πληροφορικής",
              french="Γαλλικά", german="Γερμανικά", religion="Θρησκευτικά", ethics="Ηθική")
OPTIONS = {"language": {"french": "FR_GEL", "german": "DE_GEL"},
           "religion": {"religion": "REL_GEL", "ethics": "ETH_GEL"}}
PREFIXES = {k: f"GEL_{k}_" for k in ("orientation", "language", "religion")}


def set_school_type(data, target):
    """Change a blank profile only. Never remap an active school's assignments."""
    if target not in (SchoolType.GEL, SchoolType.GYMNASIUM):
        raise ValueError("Επίλεξε Γυμνάσιο ή ΓΕΛ.")
    target = SchoolType(target)
    if data.school_type != target:
        if (data.teaching_requirements or data.assignments or data.base_schedule.entries()
                or data.emergency_plans or data.constraints or data.duty_assignments
                or data.teachers or data.sections or data.rooms or data.external_teaching
                or any(s.required_room_id for s in data.subjects)
                or getattr(data, 'fet_source', None)):
            raise ValueError("Υπάρχουν στοιχεία συνδεδεμένα με τον τύπο σχολείου. Άνοιξε ξεχωριστό προφίλ για το άλλο σχολείο. Τα δεδομένα διατηρήθηκαν.")
        old = {s.id: s for s in get_default_subjects(data.school_type.value)}
        # Only stock, unused records can be replaced. Preserve custom subjects.
        data.subjects = [s for s in data.subjects if s != old.get(s.id)]
        data.school_type = target
    present = {s.id for s in data.subjects}
    data.subjects.extend(s for s in get_default_subjects(target.value) if s.id not in present)


def _prefix(kind, grade, ids):
    key = json.dumps([grade, sorted(ids)], ensure_ascii=False)
    return PREFIXES[kind] + sha256(key.encode()).hexdigest()[:16] + "_"


def _read_groups(rows, bases, choices, grade):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Πρόσθεσε τουλάχιστον μία ομάδα.")
    seen = {sid: set() for sid in bases}
    groups, names = [], set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.get("track") not in choices:
            raise ValueError(f"Η επιλογή της ομάδας {i} δεν προσφέρεται σε αυτή την τάξη.")
        track = row["track"]
        name = str(row.get("name") or "").strip() or f"{'ΑΒΓ'['ABC'.index(grade)]} {LABELS[track]} {i}"
        if name.casefold() in names:
            raise ValueError(f"Χρησιμοποίησε διαφορετικά ονόματα ομάδων. Επαναλαμβάνεται το «{name}».")
        names.add(name.casefold())
        shared = str(row.get("shared") or "").strip()
        if shared and not (grade == "C" and track in ("science", "health")):
            raise ValueError("Κοινή Φυσική και Χημεία υπάρχει μόνο στη Γ΄ Θετικών και Υγείας.")
        members = row.get("members")
        if not isinstance(members, dict) or set(members) - set(bases):
            raise ValueError(f"{name} · Έλεγξε τα τμήματα προέλευσης.")
        numbers = {}
        for sid, base in bases.items():
            value = members.get(sid, "")
            if isinstance(value, list):
                value = ",".join(map(str, value))
            try:
                numbers[sid] = parse_numbers(str(value), base.count) if str(value).strip() else []
            except ValueError as error:
                raise ValueError(f"{name} · {base.name} · {error}") from error
            overlap = seen[sid].intersection(numbers[sid])
            if overlap:
                raise ValueError(f"{base.name} · Οι μαθητές {number_label(overlap)} επιλέχθηκαν δύο φορές.")
            seen[sid].update(numbers[sid])
        if not any(numbers.values()):
            raise ValueError(f"{name} · Η ομάδα δεν έχει μαθητές.")
        groups.append(dict(name=name, track=track, shared=shared, numbers=numbers))
    for sid, base in bases.items():
        missing = set(range(1, base.count+1)) - seen[sid]
        if missing:
            raise ValueError(f"{base.name} · Δεν κατανεμήθηκαν οι μαθητές {number_label(missing)}.")
    return groups


def _build(data, kind, grade, bases, rows):
    choices = GEL_TRACKS.get(grade, {}) if kind == "orientation" else OPTIONS[kind]
    if not choices or (grade == "C" and kind == "language"):
        raise ValueError("Η συγκεκριμένη ζώνη δεν προβλέπεται σε αυτή την τάξη ΓΕΛ.")
    groups = _read_groups(rows, bases, choices, grade)
    prefix = _prefix(kind, grade, bases)
    result = []
    shared = defaultdict(list)

    def add(band, key, title, numbers, subjects):
        counts = {sid: len(values) for sid, values in numbers.items()}
        result.append(Section(id=prefix + key, grade=next(iter(bases.values())).grade,
                              name=title, count=sum(counts.values()), is_teaching_group=True,
                              parallel_group_id=prefix + band, group_subject_ids=list(subjects),
                              member_section_ids=list(bases), member_student_counts=counts,
                              member_student_numbers=numbers))

    split = any(row["shared"] for row in groups)
    # Only a combined physics/chemistry class needs two synchronized blocks (12 + 6).
    for i, group in enumerate(groups):
        track, name, nums = group["track"], group["name"], group["numbers"]
        key = f"{i}_{track}"
        if kind != "orientation":
            add("main", key, name, nums, [choices[track]])
            continue
        subjects = list(choices[track])
        if not split:
            add("main", key, name, nums, subjects)
        else:
            separate = dict(humanities="OP_HIST_GEL", science="OP_MATH_GEL",
                            health="OP_BIO_GEL", economics="OP_MATH_GEL")[track]
            add("main", key, name, nums, [separate])
            if group["shared"]:
                shared[group["shared"]].append((i, group))
                continue
            add("core", key + "_core", name + " · 12ωρο", nums, [s for s in subjects if s != separate])
        if grade == "C":
            add("general", key + "_gp", name + " · ΓΠ", nums,
                ["MATH_GEL" if track == "humanities" else "HIST_GEL"])
    for code, parts in shared.items():
        if {g['track'] for _, g in parts} != {'science', 'health'}:
            raise ValueError(f"Για την κοινή διδασκαλία «{code}» χρειάζονται Θετικές Σπουδές και Υγεία με τον ίδιο κωδικό.")
        combined = {sid: sorted(n for _, g in parts for n in g["numbers"][sid]) for sid in bases}
        key = "joint_" + "_".join(str(i) for i, _ in parts)
        add("core", key, "Κοινή Φυσική και Χημεία · " + code, combined, ["OP_PHYS_GEL", "OP_CHEM_GEL"])
        add("general", key + "_gp", "Κοινή Ιστορία ΓΠ · " + code, combined, ["HIST_GEL"])
    return result


def gel_plans(data):
    """Read from the active groups, including edits to the actual pupil lists."""
    plans = {}
    for s in data.sections:
        if not s.is_teaching_group or not gel_grade_key(s.grade):
            continue
        for kind, marker in PREFIXES.items():
            if not s.id.startswith(marker):
                continue
            prefix = _prefix(kind, gel_grade_key(s.grade), s.member_section_ids)
            if s.parallel_group_id != prefix + "main" or not s.id.startswith(prefix):
                continue
            key = s.id[len(prefix):].split("_")
            if len(key) != 2 or key[1] not in LABELS:
                continue
            plans.setdefault(prefix, dict(grade=str("ABC".index(gel_grade_key(s.grade))+1),
                                          kind=kind, section_ids=s.member_section_ids, groups=[]))
            joint = next((g for g in data.sections if g.parallel_group_id == prefix+"core"
                          and g.id.startswith(prefix+"joint_") and key[0] in g.id[len(prefix+"joint_"):].split("_")), None)
            plans[prefix]["groups"].append(dict(name=s.name, track=key[1],
                members={sid: number_label(s.member_student_numbers.get(sid, [])) for sid in s.member_section_ids},
                shared=joint.name.partition(" · ")[2] if joint else ""))
    return list(plans.values())


def update_groups(data, payload):
    if data.school_type != SchoolType.GEL:
        raise ValueError("Επίλεξε πρώτα τύπο σχολείου ΓΕΛ.")
    grade = gel_grade_key(payload.get("grade"))
    kind = payload.get("kind", "orientation")
    if not grade or kind not in PREFIXES:
        raise ValueError("Έλεγξε την τάξη και τον τύπο ομάδων ΓΕΛ.")
    ids = payload.get("section_ids")
    if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
        raise ValueError("Επίλεξε τα βασικά τμήματα μία φορά το καθένα.")
    bases = {s.id: s for s in data.sections if not s.is_teaching_group and s.id in ids}
    if set(bases) != set(ids) or any(gel_grade_key(s.grade) != grade or s.count <= 0 for s in bases.values()):
        raise ValueError("Χρειάζονται υπαρκτά βασικά τμήματα της ίδιας τάξης με πλήθος μαθητών.")
    prefix = _prefix(kind, grade, ids)
    old = {s.id: s for s in data.sections if s.is_teaching_group and s.id.startswith(prefix)}
    keep = [s for s in data.sections if s.id not in old]
    remove = payload.get("remove", False)
    if type(remove) is not bool:
        raise ValueError("Μη έγκυρη ενέργεια διαγραφής.")
    if remove and not old:
        raise ValueError("Δεν υπάρχει τέτοια κατανομή για τα επιλεγμένα τμήματα.")
    new = [] if remove else _build(data, kind, grade, bases, payload.get("groups"))
    for section in new:
        previous = old.get(section.id)
        if previous:
            section.responsible_teacher_id = previous.responsible_teacher_id
    new_by_id = {s.id:s for s in new}
    if new:
        names = [s.name.strip().casefold() for s in new]
        if set(names).intersection(s.name.strip().casefold() for s in keep) or len(set(names)) != len(names):
            raise ValueError("Το όνομα μιας ομάδας χρησιμοποιείται ήδη. Επίλεξε διαφορετικό όνομα.")
        family = (set().union(*(set(x) for x in GEL_TRACKS[grade].values())) |
                  ({"MATH_GEL", "HIST_GEL"} if grade == "C" else set())
                  if kind == "orientation" else set(OPTIONS[kind].values()))
        if kind == "language":
            family.add("2LANG_GEL")
        if any(set(ids).intersection(s.member_section_ids) and family.intersection(s.group_subject_ids) for s in keep):
            raise ValueError("Υπάρχει ήδη κατανομή για ένα από αυτά τα τμήματα. Επεξεργάσου την υπάρχουσα κατανομή.")
        if any(r.section_id in bases and r.subject_id in family for r in data.teaching_requirements):
            raise ValueError("Υπάρχει ήδη ανάθεση στο βασικό τμήμα για αυτά τα μαθήματα. Διόρθωσέ την πριν τον διαχωρισμό.")
    changed = {sid for sid in old if sid not in new_by_id or new_by_id[sid] != old[sid]}
    if changed:
        if any(r.section_id in changed for r in data.teaching_requirements) or any(
                getattr(c, 'section_id', None) in changed for c in data.constraints) or any(
                r.assigned_section_id in changed for r in data.rooms):
            raise ValueError("Η αλλαγή επηρεάζει ομάδες με αναθέσεις, αίθουσες ή περιορισμούς. Διατήρησε ή αποδέσμευσε πρώτα τις συνδέσεις τους.")
    if old != new_by_id:
        data.sections = keep + new
    return [s.name for s in (old.values() if remove else new)]


def control(command, payload, manager):
    from src.services.school_data_store import SchoolDataError
    try:
        if isinstance(payload, str):
            payload = json.loads(payload or "{}")
        if not isinstance(payload, dict):
            raise ValueError("Μη έγκυρες επιλογές σχολείου.")
        data = manager.data.model_copy(deep=True)
        revision = getattr(manager, "_data_revision", None)
        if command == "gel-plans":
            return dict(status="ok", saved=False, plans=gel_plans(data), expected_revision=revision)
        if payload.get("expected_revision", revision) != revision:
            raise ValueError("Τα δεδομένα άλλαξαν. Ανανέωσε το σχολείο και δοκίμασε ξανά.")
        if command == "school-type":
            set_school_type(data, payload.get("school_type"))
            message = "Φορτώθηκαν τα μαθήματα και οι ώρες για " + ("ΓΕΛ." if data.school_type == SchoolType.GEL else "Γυμνάσιο.")
            names = []
        else:
            names = update_groups(data, payload)
            message = ("Αφαιρέθηκαν οι ομάδες " if payload.get("remove") else "Ομάδες ΓΕΛ · ") + ", ".join(names)
        preview = payload.get("preview", payload.get("preview_only", False))
        if type(preview) is not bool:
            raise ValueError("Μη έγκυρη επιλογή προεπισκόπησης.")
        if not preview and (data != manager.data or revision == "missing"):
            manager.save_data(data)
        return dict(status="ok", saved=not preview, applied=[] if preview else [message], message=message,
                    school_type=data.school_type.value, group_names=names, plans=gel_plans(data),
                    expected_revision=getattr(manager, "_data_revision", None),
                    hours={k:sum(v.values()) for k,v in GEL_HOURS.items()} if data.school_type == SchoolType.GEL else {})
    except (ValueError, KeyError, TypeError, SchoolDataError, OSError) as exc:
        return dict(status="error", saved=False, errors=str(exc).splitlines())
