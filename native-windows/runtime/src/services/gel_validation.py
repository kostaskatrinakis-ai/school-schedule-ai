"""Day GEL validation. Count pupil routes, never add parallel lessons together."""
from collections import Counter, defaultdict

from src.gel_curriculum import (
    GEL_HOURS, GEL_SUBJECT_NAMES, GEL_TRACKS, gel_eligible,
    gel_grade_key, gel_subject_hours,
)
from src.services.pupil_membership import number_label

RELIGION = ("REL_GEL", "ETH_GEL")
LANGUAGE = ("FR_GEL", "DE_GEL")
CHOICE = ("HIST_GEL", "MATH_GEL")
ALTERNATIVES = {"2LANG_GEL": LANGUAGE, "REL_GEL": RELIGION, "CHOICE_GEL": CHOICE}


def section_targets(data, section):
    """Actual assignable subjects. Virtual slots never reach the teacher picker."""
    grade = gel_grade_key(section.grade)
    subjects = gel_subject_hours(grade)
    if section.is_teaching_group:
        return {s: subjects[s] for s in section.group_subject_ids if s in subjects}
    delegated = {s for group in data.sections if group.is_teaching_group
                 and section.id in group.member_section_ids for s in group.group_subject_ids}
    for family in (RELIGION, LANGUAGE):
        if delegated.intersection(family):
            delegated.update(family)
    return {s:h for s,h in subjects.items() if s not in delegated and not s.startswith("OP_")
            and not (grade == "C" and s in CHOICE)}


def target_total(data, section):
    if section.is_teaching_group:
        return sum(section_targets(data, section).values())
    return sum(GEL_HOURS.get(gel_grade_key(section.grade), {}).values())


def assignment_errors(data, *, requirement_id=None, teacher_id=None):
    sections = {s.id:s for s in data.sections}
    teachers = {t.id:t for t in data.teachers}
    targets = {s.id:section_targets(data, s) for s in data.sections}
    errors = []
    for r in data.teaching_requirements:
        if requirement_id is not None and r.id != requirement_id:
            continue
        if teacher_id is not None and teacher_id not in (r.teacher_id, r.co_teacher_id):
            continue
        section = sections.get(r.section_id)
        if section is None:
            continue  # Dangling references are diagnosed by the general validator.
        sid = r.subject_id
        label = GEL_SUBJECT_NAMES.get(sid, sid)
        if sid not in targets[section.id]:
            errors.append(f"{section.name} · Το μάθημα «{label}» δεν ανήκει σε αυτό το τμήμα ή ομάδα ΓΕΛ. Έλεγξε την τάξη, την ομάδα και τον κωδικό του μαθήματος.")
            continue
        for tid in (r.teacher_id, r.co_teacher_id):
            teacher = teachers.get(tid)
            if not teacher or (tid == r.co_teacher_id and teacher.is_special_education):
                continue
            if not gel_eligible(sid, teacher.specialty, r.assignment_type, section.grade):
                rank = getattr(r.assignment_type, "value", r.assignment_type)
                spec = teacher.specialty or "λείπει η ειδικότητα"
                errors.append(f"{section.name} · {label} · Δεν επιβεβαιώνεται η ανάθεση {rank} για {teacher.name} ({spec}). Έλεγξε την ειδικότητα και τον τύπο ανάθεσης.")
    return list(dict.fromkeys(errors))


def _routes(data, base, errors):
    by_pupil = [[] for _ in range(base.count)]
    for group in data.sections:
        if not group.is_teaching_group or base.id not in group.member_section_ids:
            continue
        count = group.member_student_counts.get(base.id, group.count if len(group.member_section_ids)==1 else None)
        numbers = group.member_student_numbers.get(base.id)
        if numbers is None and count == base.count:
            numbers = range(1, base.count + 1)
        if numbers is None and count == 0:
            continue
        if numbers is None or len(numbers) != count or len(set(numbers)) != count:
            errors.append(f"{base.name} · {group.name} · Χρειάζονται οι ακριβείς ανώνυμοι αριθμοί μαθητών.")
            continue
        for n in numbers:
            if not 1 <= n <= base.count:
                errors.append(f"{base.name} · {group.name} · Άγνωστος αριθμός μαθητή {n}.")
            else:
                by_pupil[n-1].append(group.id)
    signatures = defaultdict(list)
    for n, pupil in enumerate(by_pupil, 1):
        signatures[tuple(pupil)].append(n)
    return signatures


def pupil_hour_range(data, section):
    """Minimum and maximum weekly load on the actual routes of this class."""
    hours = Counter()
    for requirement in data.teaching_requirements:
        hours[requirement.section_id] += int(requirement.hours_per_week)
    direct = hours[section.id]
    if section.is_teaching_group:
        return direct, direct
    loads = [direct + sum(hours[gid] for gid in groups) for groups in _routes(data, section, [])]
    return min(loads, default=direct), max(loads, default=direct)


def coverage_issues(data):
    """Return distinct unmet teaching needs plus errors in the declared paths.

    A missing lesson on a group is counted once for that group, even when
    pupils come from several classes. A missing path belongs to the base.
    """
    needs, errors = {}, []
    hours = defaultdict(Counter)
    sections = {s.id:s for s in data.sections}
    for r in data.teaching_requirements:
        hours[r.section_id][r.subject_id] += int(r.hours_per_week)

    def check(section, sid, actual, expected, detail=None):
        label = GEL_SUBJECT_NAMES.get(sid, sid)
        if sid == "REL_GEL" and not section.is_teaching_group:
            label = "Θρησκευτικά ή Ηθική"
        if actual < expected:
            missing = expected - actual
            needs[section.id, sid] = dict(section_id=section.id, section_name=section.name,
                subject_id=sid, subject_name=label, missing_hours=missing,
                message=detail or f"{section.name} · {label} · Λείπουν {missing} από τις {expected} ώρες.")
        if actual > expected:
            errors.append(f"{section.name} · {label} · Ανατέθηκαν {actual} ώρες αντί για {expected}.")

    for s in data.sections:
        grade = gel_grade_key(s.grade)
        if not grade or s.count < 1:
            errors.append(f"{s.name} · Χρειάζονται τάξη Α΄, Β΄ ή Γ΄ και θετικό πλήθος μαθητών.")
            continue
        if s.is_teaching_group:
            targets = section_targets(data, s)
            if not targets or set(targets) != set(s.group_subject_ids) or not s.member_section_ids:
                errors.append(f"{s.name} · Έλεγξε τα μαθήματα και τα τμήματα της ομάδας ΓΕΛ.")
            for sid, target in targets.items():
                check(s, sid, hours[s.id][sid], target)
            continue
        routes = _routes(data, s, errors)
        for gids, pupils in routes.items():
            context = s.name if len(routes)==1 else f"{s.name} · μαθητές {number_label(pupils)}"
            declared = Counter(sid for gid in gids for sid in sections[gid].group_subject_ids)
            overall = sum(hours[s.id].values()) + sum(sum(hours[gid].values()) for gid in gids)
            target = sum(GEL_HOURS[grade].values())
            track = None
            if grade in GEL_TRACKS:
                selected = {sid for sid in declared if sid.startswith("OP_")}
                track = next((key for key, subjects in GEL_TRACKS[grade].items() if set(subjects) == selected), None)
                if not selected:
                    check(s, "OP_GEL", 0, GEL_HOURS[grade]["OP_GEL"],
                          f"{context} · Δήλωσε ομάδα προσανατολισμού για {GEL_HOURS[grade]['OP_GEL']} ώρες.")
                elif not track or any(declared[k] != 1 for k in selected):
                    errors.append(f"{context} · Ο συνδυασμός μαθημάτων προσανατολισμού είναι ελλιπής ή ασύμβατος.")
                if grade == "C" and track:
                    expected = "MATH_GEL" if track == "humanities" else "HIST_GEL"
                    if declared[expected] != 1 or sum(declared[k] for k in CHOICE) != 1:
                        errors.append(f"{context} · Χρειάζεται {GEL_SUBJECT_NAMES[expected]} Γενικής Παιδείας για 2 ώρες.")
                    # Validate path labels when the set alone is ambiguous (e.g. changed memberships).
                    for gid in gids:
                        row = sections[gid]
                        if (gid.startswith("GEL_orientation_") and (row.parallel_group_id or "").endswith("_main")
                                and gid.rsplit("_",1)[-1] != track):
                            errors.append(f"{context} · Η σύνθεση δεν συμφωνεί με την ομάδα {row.name}.")
            for sid, required in GEL_HOURS[grade].items():
                if sid == "OP_GEL":
                    continue
                family = ALTERNATIVES.get(sid, (sid,))
                grouped = sum(declared[k] for k in family)
                if grouped > 1 or (grouped and any(hours[s.id][k] for k in family)):
                    errors.append(f"{context} · Διπλή κάλυψη για {GEL_SUBJECT_NAMES[sid]}.")
                elif not grouped:
                    selected = [k for k in family if hours[s.id][k]]
                    if len(selected)>1:
                        errors.append(f"{context} · Για εναλλακτικά μαθήματα χρειάζονται χωριστές ομάδες.")
                    check(s, sid, sum(hours[s.id][k] for k in family), required)
            if overall != target:
                errors.append(f"{context} · {overall}/{target} ώρες ανά μαθητή. Έλεγξε τις αναθέσεις και τις ομάδες.")
    return list(needs.values()), list(dict.fromkeys(errors))


def checks(data):
    needs, errors = coverage_issues(data)
    return ([("gel_assignment", msg) for msg in assignment_errors(data)] +
            [("gel_incomplete", row["message"]) for row in needs] +
            [("gel_incomplete", msg) for msg in errors])


def orientation_paths(data):
    """For each split orientation, link each 6-hour group to its actual 12-hour group.

    Synchronize the combined 18-hour window. Unrelated pupils may study a
    core course while another group takes its sixth-hour subject.
    """
    by_band = defaultdict(list)
    for section in data.sections:
        band = section.parallel_group_id or ""
        if section.is_teaching_group and band.startswith("GEL_orientation_"):
            by_band[band].append(section)
    result = {}
    for main, groups in by_band.items():
        if not main.endswith("_main"):
            continue
        cores = by_band.get(main.removesuffix("_main") + "_core")
        if not cores:
            continue
        paths = set()
        for group in groups:
            for core in cores:
                if any(set(nums).intersection(core.member_student_numbers.get(base, ()))
                       for base, nums in group.member_student_numbers.items()):
                    paths.add((group.id, core.id))
        if paths:
            result[main] = sorted(paths)
    return result


def schedule_errors(data, schedule):
    """Also guard manual moves and imported candidates against broken synchronization."""
    errors = [msg for _,msg in checks(data)]
    slots, bands = defaultdict(set), defaultdict(list)
    counts = Counter()
    for entry in schedule.entries():
        counts[entry.assignment_id] += 1
        slots[entry.section_id].add((entry.slot.day,entry.slot.period))
    if counts != Counter({r.id:r.hours_per_week for r in data.teaching_requirements}):
        errors.append("Το πρόγραμμα ΓΕΛ δεν καλύπτει όλες τις ανατεθειμένες ώρες.")
    for s in data.sections:
        if s.is_teaching_group and s.parallel_group_id:
            bands[s.parallel_group_id].append(s)
    for main, paths in orientation_paths(data).items():
        bands.pop(main, None)
        bands.pop(main.removesuffix("_main") + "_core", None)
        windows = [slots[own] | slots[core] for own, core in paths]
        if any(len(window) != 18 or window != windows[0] for window in windows):
            errors.append("Τα μαθήματα προσανατολισμού της Γ΄ χρειάζονται 18 κοινές ώρες χωρίς επικαλύψεις ανά μαθητή.")
    for group in bands.values():
        if any(slots[s.id] != slots[group[0].id] for s in group[1:]):
            errors.append("Δεν συγχρονίστηκαν οι ομάδες " + ", ".join(s.name for s in group) + ".")
    return errors
