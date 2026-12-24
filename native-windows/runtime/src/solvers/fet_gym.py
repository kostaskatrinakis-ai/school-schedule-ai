"""FET projection for grouped Gymnasium classes. No regular school data is edited."""
from collections import defaultdict

from src.services.external_school_calendar import external_calendar, external_input_errors
from src.services.pupil_coverage import pupil_partitions, unfilled_complementary_base_ids
from src.services.teaching_rotation import rotation_input_errors


def _coverage_sets(base, families, count, exact):
    if exact:
        return [(row["group_ids"], row["count"]) for row in exact]
    # Complete, synchronized partitions occupy identical slots for every pupil.
    # An intersection with another such partition has no scheduling effect.
    # Use abstract capacity slices, never pupil numbers or an inferred roster.
    edges = {0, count}
    spans = {}
    for _, members in sorted(families.items()):
        cursor = 0
        for sid, size in sorted(members.items()):
            spans[sid] = cursor, cursor + size
            cursor += size
            edges.add(cursor)
        if cursor != count:
            raise ValueError(f"{base} · Η κατανομή μαθητών δεν καλύπτει όλο το τμήμα.")
    boundaries = sorted(edges)
    return [([s for s, (a, b) in spans.items() if a <= lo < hi <= b], hi - lo)
            for lo, hi in zip(boundaries, boundaries[1:])]


class GymGroups:
    """Only paired, fully specified rotations with interchangeable primary hours."""

    def __init__(self, data, plan):
        errors = rotation_input_errors(data) + external_input_errors(data)
        if errors:
            raise ValueError("\n".join(errors))
        self.starts = set()
        self.pairs = []
        self.partial_bases = set()
        self.primary = set()
        self.external = external_calendar(data)
        self.abstract = False
        by_section = defaultdict(set)
        for req in plan.rows.values():
            by_section[req.section_id].add(req.id)
        bands = defaultdict(list)
        for s in data.sections:
            if s.is_teaching_group:
                if not s.parallel_group_id or not s.member_section_ids or not s.member_student_counts:
                    raise ValueError(f"{s.name} · Χρειάζεται συγχρονισμός και κατανομή μαθητών ανά τμήμα.")
                bands[s.parallel_group_id].append(s)
        partitions = pupil_partitions(data)
        incomplete = unfilled_complementary_base_ids(data)
        if incomplete and not data.solver_rules.avoid_student_gaps:
            raise ValueError("Η ελλιπής εναλλαγή στο FET χρειάζεται συνεχές ημερήσιο ωράριο μαθητών.")
        for _, groups in sorted(bands.items()):
            if (len(groups) < 2 or len({frozenset(g.member_section_ids) for g in groups}) != 1
                    or any(not by_section[g.id] for g in groups)):
                raise ValueError("Οι παράλληλες ομάδες χρειάζονται κοινά τμήματα προέλευσης και διδάσκοντες.")
            if groups[0].rotation:
                self._rotation(plan, groups, by_section)
            else:
                hours = {sum(plan.rows[r].hours_per_week for r in by_section[g.id]) for g in groups}
                if len(hours) != 1:
                    raise ValueError("Οι παράλληλες ομάδες χρειάζονται ίσες ώρες ανά ομάδα.")
                plan.select(set().union(*(by_section[g.id] for g in groups)), plan.grid, hours.pop())

        memberships = defaultdict(list)
        routes = []
        for number, (base, families) in enumerate(sorted(partitions.families.items()), 1):
            if not partitions.exact.get(base):
                self.abstract |= len(families) > 1
            count = partitions.sections[base].count
            cohorts = _coverage_sets(base, families, count, partitions.exact.get(base))
            for i, (groups, size) in enumerate(cohorts, 1):
                label = f"SSA.time.{number}.{i}"
                if label in partitions.sections:
                    raise ValueError("Διπλό αναγνωριστικό ομάδας στο αρχείο FET.")
                for sid in (base, *groups):
                    memberships[sid].append((label, size))
                # Unstaffed complements have no hard daily minimum in SSA.
                if base not in incomplete:
                    routes.append(set().union(by_section[base], *(by_section[g] for g in groups)))
        if any(sum(n for _, n in memberships[s.id]) != s.count for s in data.sections):
            raise ValueError("Ασυμφωνία πλήθους μαθητών μεταξύ τμημάτων και ομάδων.")
        plan.student_sets = memberships
        plan.pupil_routes = routes

    def _rotation(self, plan, groups, by_section):
        # Each primary hour must coincide with the other group's complement
        # or be the last actual lesson of the class. No invented supervision.
        left, right = sorted(groups, key=lambda s: s.id)
        config = left.rotation
        if config.subject_hours.get(config.primary_subject_id) == 2:
            # A partially staffed window must exclude all other families for
            # its base, including otherwise disjoint pupil sets.
            if len(left.member_section_ids) != 1 or self.partial_bases.intersection(left.member_section_ids):
                raise ValueError("Το FET υποστηρίζει μία ελλιπή εναλλαγή ανά βασικό τμήμα.")
            self.partial_bases.update(left.member_section_ids)
        for own, other in ((left, right), (right, left)):
            primary = [plan.rows[r] for r in by_section[own.id] if plan.rows[r].subject_id == config.primary_subject_id]
            partners = [plan.rows[r] for r in by_section[other.id] if plan.rows[r].subject_id != config.primary_subject_id]
            if (len(primary) != 1 or len(partners) != 1 or partners[0].hours_per_week != 1
                    or primary[0].hours_per_week not in (1, 2)
                    or primary[0].hours_per_week != config.subject_hours[config.primary_subject_id]
                    or 2 * primary[0].hours_per_week != sum(config.subject_hours.values())):
                raise ValueError("Το FET υποστηρίζει εδώ εναλλαγή δύο ή τεσσάρων ωρών με μία συμπληρωματική ώρα ανά ομάδα.")
            req = primary[0]
            self.primary.add(req.id)
            self.pairs.append((req.id, partners[0].id))
            if req.hours_per_week == 2 and config.separate_primary_hours:
                for d in range(len(plan.days)):
                    for h in range(plan.n - 1):
                        plan.select({req.id}, {(d, h), (d, h + 1)}, 1)
        plan.select({r for r, _ in self.pairs[-2:]}, plan.grid, 1, mode="simultaneous")

    def finish(self, data, plan, constraints):
        if any(r in plan.linked and plan.rows[r].hours_per_week > 1 for r in self.primary):
            raise ValueError("Η εναλλαγή έχει ειδική δέσμευση συγκεκριμένης εμφάνισης του κύριου μαθήματος.")
        if any(f"SSA.start.{i}" in plan.targets["section"] for i in range(1, len(self.starts) + 1)):
            raise ValueError("Διπλό αναγνωριστικό ομάδας έναρξης στο αρχείο FET.")
        for (tid, day), cell in self.external.items():
            if cell["travel"] or (not cell["complete"] and len(cell["blocked"]) != plan.n):
                raise ValueError("Η μετακίνηση ή μερική άγνωστη εξωτερική διδασκαλία απαιτεί OR-Tools.")
            plan.blocked["teacher", tid].update((plan.days.index(day), p - 1) for p in cell["blocked"])
        for tid in sorted({tid for (tid, _), cell in self.external.items() if cell["teaching"]}):
            if (data.solver_rules.enforce_max_continuous and data.solver_rules.max_continuous_hours < plan.n
                    or any(getattr(c, "teacher_id", None) == tid and c.constraint_type.value != "unavailable"
                           for c in constraints)):
                raise ValueError("Συνδυασμένοι περιορισμοί εξωτερικής και τοπικής διδασκαλίας απαιτούν OR-Tools.")
            if plan.limits.pop((tid, "MinDaysPerWeek"), None):
                # Known external lessons already satisfy presence on those days.
                ids = {r.id for r in plan.rows.values() if tid in (r.teacher_id, r.co_teacher_id)}
                for di in sorted(plan.workdays[tid]):
                    if not self.external.get((tid, plan.days[di]), {}).get("teaching"):
                        plan.select(ids, {(di, h) for h in range(plan.n)}, 1, mode="min")

    def write(self, data, root, times, byreq):
        from src.solvers.fet_xml import add, constraint
        # A zero-size time set imposes a first-period start on days worked
        # without adding a teacher, pupil or lesson on a non-working day.
        for index, tid in enumerate(sorted(self.starts), 1):
            name = f"SSA.start.{index}"
            group = add(root.find("Students_List/Year"), "Group")
            add(group, "Name", name)
            add(group, "Number_of_Students", 0)
            for activity in root.findall("./Activities_List/Activity"):
                if any(teacher.text == tid for teacher in activity.findall("Teacher")):
                    add(activity, "Students", name)
            constraint(times, "ConstraintStudentsSetEarlyMaxBeginningsAtSecondHour",
                       [("Students", name), ("Max_Beginnings_At_Second_Hour", 0)])
        saved = data.base_schedule.entries_by_assignment()
        for primary, partner in self.pairs:
            # A manual exchange locks saved times after XML generation. Pick
            # the paired occurrence by slot when one is already present.
            choices = list(byreq[primary])
            index = 0
            if len(choices) == 2 and len(saved.get(primary, [])) == 2 and saved.get(partner):
                index = int(saved[primary][1].slot == saved[partner][0].slot)
            first, second = choices.pop(index), byreq[partner][0]
            constraint(times, "ConstraintActivitiesSameStartingTime",
                       [("Number_of_Activities", 2), ("Activity_Id", first), ("Activity_Id", second)])
            if choices:
                constraint(times, "ConstraintActivityEndsStudentsDay", [("Activity_Id", choices[0])])
