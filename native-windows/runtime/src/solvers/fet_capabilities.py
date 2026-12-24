"""External FET CLI capability gate. Never silently weaken school constraints."""
from pathlib import Path
import os,re,subprocess


class ExportRules:
    """Collect hard, exactly representable rules once for both preflight and XML."""
    def __init__(self, data):
        from collections import defaultdict
        from src.services.editable_schedule_rules import active_constraints
        from src.services.subject_distribution import distribution_plans
        from src.services.teacher_load_balance import available_teacher_days, assigned_teacher_hours
        from src.solvers.common import room_unavailable_slots, assignment_shadow_ids

        self.days = [day.value for day in data.schedule_frame.days]
        self.n = data.schedule_frame.periods_per_day
        self.grid = {(d, h) for d in range(len(self.days)) for h in range(self.n)}
        self.blocked = defaultdict(set)
        self.limits = {}
        self.intervals = {}
        self.selections = []
        self.pairs = set()
        self.linked = set()
        self.workdays = {}
        self.mandatory = set()
        self.spread = set()
        self.student_sets = {}
        self.pupil_routes = None
        self.gym = None
        self.issues = []
        self.available = {}
        self.targets = dict(teacher={t.id for t in data.teachers}, room={x.id for x in data.rooms},
                            subject={x.id for x in data.subjects}, section={x.id for x in data.sections})
        shadow = assignment_shadow_ids(data)
        self.rows = {r.id: r for r in data.teaching_requirements if r.id not in shadow}
        enabled = list(active_constraints(data))
        for room in data.rooms:
            if room.availability_enabled and any(s.day.value not in self.days or s.period > self.n
                                                 for s in room.unavailable_slots):
                self.issues.append(f"{room.id}: η διαθεσιμότητα αίθουσας έχει ώρες εκτός πλέγματος.")
        for rid, slots in room_unavailable_slots(data).items():
            self.blocked["room", rid].update(slots)
        for teacher in data.teachers:
            tid = teacher.id
            days = available_teacher_days(data, tid)
            hours = assigned_teacher_hours(data, tid)
            self.available[tid] = len(days)
            self.workdays[tid] = {self.days.index(d) for d in days}
            if days and any(c.is_hard and c.constraint_type.value == "teacher_max_period" and
                            getattr(c, "teacher_id", None) == tid and c.min_days == len(days) for c in enabled):
                self.mandatory.add(tid)
            if data.solver_rules.enforce_teacher_daily_presence and days and hours >= len(days):
                self.limit(tid, "MinDaysPerWeek", len(days))
                self.mandatory.add(tid)
            if data.solver_rules.enforce_max_continuous:
                self.limit(tid, "MaxHoursContinuously", min(self.n, data.solver_rules.max_continuous_hours))
        try:
            if data.school_type == "gel":
                from src.solvers.fet_gel import compile_gel
                compile_gel(data, self)
            elif data.school_type == "gymnasium" and any(s.is_teaching_group for s in data.sections):
                from src.solvers.fet_gym import GymGroups
                self.gym = GymGroups(data, self)
            daily_spread = set()
            plans = distribution_plans(data)
            for c in enabled:
                if c.is_hard and c.constraint_type.value == "subject_spread" and c.scope.value == "subject":
                    plans.extend(distribution_plans(data, explicit_rule=c))
            for plan in plans:
                if all(cap == 1 for cap in plan["daily_caps"].values()):
                    self.spread.add((tuple(plan["requirement_ids"]), 1))
                elif (data.school_type == "gel"
                      and plan["weekly_hours"] == len(self.days) + 1 and plan["minimum_days"] == len(self.days)
                      and all(cap == 2 for cap in plan["daily_caps"].values()) and not plan["block_rule_ids"]):
                    daily_spread.add(tuple(plan["requirement_ids"]))
                elif not (len(plan["requirement_ids"]) == 1 and plan["weekly_hours"] == 2 and plan["block_rule_ids"]):
                    self.issues.append(f"{plan['label']}: η κατανομή με επαναλήψεις και ελάχιστες ημέρες δεν έχει πιστή μετάφραση FET.")
            if daily_spread:
                from src.solvers.fet_gel import apply_daily_spread
                apply_daily_spread(self, daily_spread)
        except ValueError as exc:
            self.issues.extend(str(exc).splitlines())
        for c in enabled:
            try:
                self.translate(data, c)
            except ValueError as exc:
                self.issues.append(f"{c.id}: {exc}")
        # A teaching group's unavailable time blocks that group's lessons only.
        # Blocking its FET pupils would also prevent their base-class lessons.
        if self.gym:
            try:
                self.gym.finish(data, self, enabled)
            except ValueError as exc:
                self.issues.extend(str(exc).splitlines())
        if self.student_sets:
            for section in data.sections:
                if section.is_teaching_group:
                    cells = self.blocked.pop(("section", section.id), None)
                    if cells:
                        self.select({r.id for r in self.rows.values() if r.section_id == section.id}, cells, 0)
        for (scope, key), blocked in self.blocked.items():
            if scope == "subject" and blocked == self.grid and any(r.subject_id == key for r in self.rows.values()):
                self.issues.append(f"{key}: το μάθημα δεν διαθέτει καμία επιτρεπτή ώρα.")

    def limit(self, tid, kind, value):
        if value is None:
            raise ValueError(f"Λείπει το όριο για {kind}.")
        tighter = max if kind.startswith("Min") else min
        key = tid, kind
        self.limits[key] = tighter(value, self.limits.get(key, value))

    def interval(self, tid, start, end, limit):
        if not limit:
            self.blocked["teacher", tid].update((d, p) for d, p in self.grid if start <= p < end)
        elif start == 0 and end == self.n:
            self.limit(tid, "MaxDaysPerWeek", limit)
        else:
            key = tid, start, end
            self.intervals[key] = min(limit, self.intervals.get(key, limit))
            if sum(k[0] == tid for k in self.intervals) > 3:
                raise ValueError("Πάνω από τρία διαφορετικά χρονικά διαστήματα για τον ίδιο εκπαιδευτικό.")

    def select(self, req_ids, cells, limit, mode="max"):
        if limit < 0:
            raise ValueError("Ανεπαρκείς διδακτικές ώρες για το ζητούμενο όριο.")
        if mode == "min" and limit and (not req_ids or len(cells) < limit):
            raise ValueError("Δεν υπάρχουν δραστηριότητες ή ώρες για το ζητούμενο ελάχιστο.")
        if req_ids and cells and (mode != "max" or limit < len(cells)):
            self.selections.append((sorted(req_ids), sorted(cells), limit, mode))

    def translate(self, data, c):
        from src.services.editable_schedule_rules import leadership_ids
        from src.solvers.common import blocked_slots_for_constraint, is_slot_availability_constraint
        scope, kind = c.scope.value, c.constraint_type.value
        if not c.is_hard:
            raise ValueError(f"προτίμηση {kind} με βάρος. Η πιθανοτική βαρύτητα FET δεν είναι ισοδύναμη.")
        if c.day and c.day.value not in self.days:
            raise ValueError("Η ημέρα είναι εκτός του ενεργού πλέγματος.")
        selected = {(d, p) for d, p in self.grid if not c.day or self.days[d] == c.day.value}
        key = getattr(c, scope + "_id", None)
        if scope in self.targets and key not in self.targets[scope]:
            raise ValueError(f"Άγνωστη αναφορά {scope} για τον περιορισμό {kind}.")
        if is_slot_availability_constraint(c):
            slots = blocked_slots_for_constraint(data, c)
            if not slots or any(h > self.n for h in (c.periods or [])):
                raise ValueError(f"Μη έγκυρες ώρες για {kind}.")
            self.blocked[scope, key].update(slots)
            return
        if scope == "teacher" and kind != "min_days_between_subject":
            self.teacher(data, c, key, kind, selected)
        elif scope == "section" and kind == "section_early_finish" and c.period:
            self.blocked[scope, key].update((d, p) for d, p in selected if p >= c.period)
        elif scope == "subject" and kind == "subject_spread":
            return  # handled by distribution_plans
        elif scope in {"subject", "teacher"} and kind == "min_days_between_subject":
            for row in self.rows.values():
                if row.hours_per_week < 2 or (c.subject_id and row.subject_id != c.subject_id):
                    continue
                if scope == "teacher" and row.teacher_id != key:
                    continue
                # SSA compares distinct days. FET also excludes equal days, so
                # another hard rule must already forbid same-day repetitions.
                if not any(row.id in group and gap == 1 for group, gap in self.spread):
                    raise ValueError("Η απόσταση ημερών απαιτεί ήδη υποχρεωτική κατανομή σε διαφορετικές ημέρες.")
                self.spread.add(((row.id,), c.min_days_apart or 2))
        elif scope == "global" and kind in {"teacher_time_region_days", "subject_set_daily_limit"}:
            from src.services.relation_policies import relation_cells, relation_requirements
            cells = {(self.days.index(d), p - 1) for d, p in relation_cells(data, c)}
            if kind == "subject_set_daily_limit":
                for sid in c.section_ids:
                    reqs = relation_requirements(data, c, sid) & self.rows.keys()
                    for di in range(len(self.days)):
                        self.select(reqs, {(d, p) for d, p in cells if d == di}, c.max_count)
            else:
                periods = {p for _, p in cells}
                start, end = min(periods), max(periods) + 1
                if cells != {(d, p) for d, p in self.grid if start <= p < end}:
                    raise ValueError("Το FET απαιτεί το ίδιο συνεχές διάστημα σε όλες τις ημέρες.")
                for tid in c.teacher_ids:
                    self.interval(tid, start, end, c.max_days)
        elif scope == "global" and kind == "staff_no_overlap":
            staff = set(leadership_ids(data, c))
            if not staff <= self.targets["teacher"]:
                raise ValueError("Άγνωστος εκπαιδευτικός στον περιορισμό ταυτόχρονης απασχόλησης.")
            reqs = []
            for row in self.rows.values():
                members = staff & {row.teacher_id, row.co_teacher_id}
                if len(members) > 1:
                    raise ValueError("Η ίδια συνδιδασκαλία περιλαμβάνει δύο μέλη της ομάδας.")
                if members:
                    reqs.append(row.id)
            self.select(reqs, selected, 1, mode="simultaneous")
        elif scope == "global" and kind == "lesson_adjacency":
            a = c.anchor_requirement_id
            if a not in self.rows or not c.adjacency_links or len(c.adjacency_links) > self.rows[a].hours_per_week:
                raise ValueError("Δεν επαρκούν οι διαφορετικές εβδομαδιαίες εμφανίσεις για τη γειτνίαση.")
            # Weekly occurrences are interchangeable only while no other link
            # has already picked a specific occurrence of the same requirement.
            self.link(a)
            for i, link in enumerate(c.adjacency_links):
                b = link.requirement_id
                if b not in self.rows or a == b:
                    raise ValueError("Η γειτνίαση χρειάζεται δύο διαφορετικές αναθέσεις.")
                self.link(b)
                first, second = (a, i), (b, 0)
                if link.order == "after":
                    first, second = second, first
                self.pairs.add((first, second, link.order == "either", c.day.value if c.day else ""))
        elif scope == "global" and kind == "school_early_finish":
            self.school_finish(data, c, selected)
        else:
            raise ValueError(f"{kind} δεν έχει πιστή μετάφραση FET.")

    def link(self, rid):
        if rid in self.linked and self.rows[rid].hours_per_week > 1:
            raise ValueError("Περισσότερες από μία σχέσεις δεσμεύουν εμφανίσεις της ίδιας πολύωρης ανάθεσης.")
        self.linked.add(rid)

    def school_finish(self, data, c, selected):
        end, required = c.max_period or c.period or 6, c.min_days or 1
        days = {d for d, _ in selected}
        if end > self.n or required > len(days):
            raise ValueError("Το όριο αποχώρησης του σχολείου υπερβαίνει τις διαθέσιμες ώρες ή ημέρες.")
        guaranteed = {d for tid in self.mandatory for d in self.workdays[tid]
                      if not self.gym or not self.gym.external.get((tid, self.days[d]), {}).get("teaching")}
        if c.min_daily_periods:
            if c.day:
                raise ValueError("Το ελάχιστο ωράριο μαθητών δεν μεταφέρεται για μεμονωμένη ημέρα αποχώρησης.")
            routes = self.pupil_routes
            if routes is None:
                routes = [{r.id for r in self.rows.values() if r.section_id == sid}
                          for sid in sorted(self.targets["section"])]
            for ids in routes:
                for di in days:
                    self.select(ids, {(d, p) for d, p in selected if d == di}, c.min_daily_periods, mode="min")
            if routes:
                guaranteed.update(days)
        all_ids = self.rows.keys()
        if required == len(days):
            for di in days - guaranteed:
                self.select(all_ids, {(d, p) for d, p in selected if d == di}, 1, mode="min")
            self.select(all_ids, {(d, p) for d, p in selected if p >= end}, 0)
        elif end == self.n and data.solver_rules.avoid_student_gaps:
            self.select(all_ids, {(d, 0) for d in days}, required, mode="min")
        elif days <= guaranteed and (end >= self.n - 1 or data.solver_rules.avoid_student_gaps):
            # A gap-free school has a lesson in the first late period exactly
            # on those days with at least one late lesson. Count each day once.
            self.select(all_ids, {(d, p) for d, p in selected if p == end}, len(days) - required)
        else:
            raise ValueError("Η πρόωρη αποχώρηση σχολείου απαιτεί βέβαιη παρουσία κάθε ημέρα και μετρήσιμη τελευταία περίοδο.")

    def teacher(self, data, c, tid, kind, selected):
        n = self.n
        blocked = self.blocked["teacher", tid]
        if kind in {"teacher_avoid_first_period", "avoid_first_period", "avoid_last_period"}:
            blocked.update((d, p) for d, p in selected if p == (n - 1 if kind == "avoid_last_period" else 0))
        elif kind == "teacher_day_off":
            if c.day:
                blocked.update(selected)
            else:
                self.interval(tid, 0, n, len(self.days) - 1)
        elif kind == "teacher_max_period":
            end = c.max_period or c.period
            if not end or end > n:
                raise ValueError("Λείπει η ώρα αποχώρησης ή υπερβαίνει το ωράριο.")
            if c.min_days is None:
                blocked.update((d, p) for d, p in selected if p >= end)
            elif c.day and c.min_days == 1:
                ids = {r.id for r in self.rows.values() if tid in (r.teacher_id, r.co_teacher_id)}
                blocked.update((d, p) for d, p in selected if p >= end)
                self.select(ids, selected, 1, mode="min")
            elif c.day or c.min_days > self.available[tid]:
                raise ValueError("Δεν αντιστοιχίζονται ακριβώς οι ελάχιστες ημέρες αποχώρησης.")
            elif end == n or c.min_days == self.available[tid]:
                self.limit(tid, "MinDaysPerWeek", c.min_days)
                blocked.update((d, p) for d, p in selected if p >= end)
            elif tid in self.mandatory:
                self.interval(tid, end, n, self.available[tid] - c.min_days)
            else:
                raise ValueError("Η πρόωρη αποχώρηση για ελάχιστες ημέρες απαιτεί παρουσία σε όλες τις διαθέσιμες ημέρες.")
        elif kind == "teacher_consecutive_subject":
            req = consecutive_requirement(data, c)
            if req is None or req.id not in self.rows:
                raise ValueError("Συνεχόμενες ώρες υποστηρίζονται μόνο για μία συγκεκριμένη δίωρη ανάθεση, min=2, χωρίς ειδική ημέρα.")
            self.link(req.id)
            self.pairs.add(((req.id, 0), (req.id, 1), False, ""))
        elif kind == "teacher_start_period":
            first = c.period or 1
            if self.gym and tid not in self.mandatory and first == 1 and not c.day:
                self.gym.starts.add(tid)
                return
            if first > n or (tid not in self.mandatory and first < n):
                raise ValueError("Ακριβής ώρα έναρξης απαιτεί υποχρεωτική παρουσία στις αντίστοιχες ημέρες.")
            blocked.update((d, p) for d, p in selected if p < first - 1)
            if first < n:
                ids = {r.id for r in self.rows.values() if tid in (r.teacher_id, r.co_teacher_id)}
                cells = {(d, p) for d, p in selected if d in self.workdays[tid] and p == first - 1}
                self.select(ids, cells, len(cells), mode="min")
        elif kind == "teacher_section_day" and c.day and c.section_id in self.targets["section"]:
            ids = {r.id for r in self.rows.values() if tid == r.teacher_id and c.section_id == r.section_id}
            self.select(ids, self.grid - selected, 0)
        elif kind in {"max_continuous_hours", "teacher_break_after_consecutive", "max_daily_hours"}:
            continuous = kind != "max_daily_hours"
            limit = c.min_consecutive_periods if kind == "teacher_break_after_consecutive" else c.max_hours or c.period
            if not limit:
                raise ValueError(f"Λείπει ο αριθμός ωρών για {kind}.")
            if not c.day:
                self.limit(tid, "MaxHoursContinuously" if continuous else "MaxHoursDaily", min(n, limit))
            else:
                ids = {r.id for r in self.rows.values() if tid in (r.teacher_id, r.co_teacher_id)}
                if continuous:
                    for start in range(n - limit):
                        self.select(ids, {(d, p) for d, p in selected if start <= p <= start + limit}, limit)
                else:
                    self.select(ids, selected, limit)
        elif kind == "min_daily_hours" and not c.day:
            if (c.min_hours or c.period or 0) > n:
                raise ValueError("Το ελάχιστο ημερήσιο ωράριο υπερβαίνει τις διαθέσιμες ώρες.")
            self.limit(tid, "MinHoursDaily", c.min_hours or c.period)
        elif kind == "teacher_daily_hours_target" and c.day:
            ids = {r.id for r in self.rows.values() if tid in (r.teacher_id, r.co_teacher_id)}
            self.select(ids, selected, c.target_hours)
            self.select(ids, selected, c.target_hours, mode="min")
        elif kind == "min_daily_hours" and c.day and tid in self.mandatory and self.days.index(c.day.value) in self.workdays[tid]:
            ids = {r.id for r in self.rows.values() if tid in (r.teacher_id, r.co_teacher_id)}
            if not (c.min_hours or c.period):
                raise ValueError("Λείπει ο ελάχιστος αριθμός ωρών.")
            self.select(ids, selected, c.min_hours or c.period, mode="min")
        elif kind == "max_gaps_per_week" and not c.day:
            self.limit(tid, "MaxGapsPerWeek", c.max_weekly_gaps)
        elif kind == "teacher_max_gaps" and not c.day:
            self.limit(tid, "MaxGapsPerDay", c.desired_gaps)
        elif kind == "teacher_desired_gaps" and c.desired_gaps == 0 and not c.day:
            self.limit(tid, "MaxGapsPerDay", 0)
        elif kind == "teacher_no_gaps" and not c.day and n <= 3:
            self.limit(tid, "MaxGapsPerDay", 0)
        elif kind == "teacher_no_gaps":
            raise ValueError("Η απαγόρευση μεμονωμένων κενών δεν ισοδυναμεί με απαγόρευση όλων των κενών στο FET.")
        else:
            raise ValueError(f"{kind} με τις επιλεγμένες παραμέτρους δεν έχει πιστή μετάφραση FET.")


def consecutive_requirement(data, constraint):
    """The current school's exact two-hour block has interchangeable lesson IDs."""
    if constraint.day is not None or constraint.min_consecutive_periods != 2 or not constraint.subject_id or not constraint.section_id:
        return None
    matches=[r for r in data.teaching_requirements if r.teacher_id==constraint.teacher_id and r.subject_id==constraint.subject_id and r.section_id==constraint.section_id]
    return matches[0] if len(matches)==1 and matches[0].hours_per_week==2 else None


def probe_fet(executable):
    path=Path(executable or '').expanduser()
    if not path.is_absolute() or not path.is_file() or not os.access(path,os.X_OK):
        return {'available':False,'executable':str(path),'message':'Απαιτείται πλήρης διαδρομή σε εκτελέσιμο fet-cl.'}
    try:
        result=subprocess.run([str(path),'--version'],capture_output=True,text=True,timeout=6)
        output=result.stdout+'\n'+result.stderr
        match=re.search(r'FET version (7\.\d+\.\d+)',output)
        if result.returncode or not match:raise ValueError('Το εκτελέσιμο δεν αναγνωρίστηκε ως FET CLI 7.x.')
        return {'available':True,'executable':str(path.resolve()),'version':match.group(1),'message':'Εξωτερικό FET CLI διαθέσιμο.'}
    except (OSError,ValueError,subprocess.TimeoutExpired) as error:
        return {'available':False,'executable':str(path),'message':str(error)}


def fet_capabilities(data,executable=None,probe=True,replanning_request=None, *, compiled=None):
    from src.solvers.fet_source import source_available, source_only
    unsupported=[]
    if source_available(data):
        if replanning_request is not None:
            unsupported.append("Το πρωτότυπο FET δεν καλύπτει έκτακτες αναπροσαρμογές.")
        binary = probe_fet(executable if executable is not None else data.solver_rules.fet_executable) if probe else {"available": None}
        return {"engine": "fet", "binary": binary, "supported": not unsupported and (not probe or binary["available"]),
                "unsupported": unsupported, "translated": ["Πρωτότυπο FET μαζί με τους κανόνες χρόνου και χώρου."],
                "quality_note": "Το αρχικό XML διαβιβάζεται αυτούσιο στο τοπικό FET."}
    if source_only(data):
        unsupported.append("Το σχολείο άλλαξε. Για να μη χαθούν οι ειδικοί κανόνες, προσαρμόστε το πρωτότυπο στο FET και εισαγάγετέ το εκ νέου.")
    plan = compiled or ExportRules(data)
    if (data.external_teaching and not plan.gym) or data.teacher_workload_targets or data.teacher_travel:
        unsupported.append("Διδασκαλία σε άλλα σχολεία, μετακίνηση και συνολικό ημερήσιο ωράριο απαιτούν τη μηχανή OR-Tools.")
    if replanning_request is not None:unsupported.append('Έκτακτη αναπροσαρμογή / κλειδωμένες χειροκίνητες κινήσεις δεν υποστηρίζονται ακόμη από FET.')
    if data.school_type != "gel" and not plan.gym and any(s.is_teaching_group or s.member_section_ids or s.rotation for s in data.sections):
        unsupported.append('Υποομάδες, συνθέσεις και rotations: απαιτείται αντιστοίχιση ατομικών συνόλων μαθητών· δεν μεταφράζονται ακόμη.')
    unsupported.extend(plan.issues)
    rules=data.solver_rules
    if rules.optimize_gap_fairness:
        unsupported.append('Η σταθμισμένη ισοκατανομή κενών δεν έχει ισοδύναμη μετάφραση FET. Χρησιμοποίησε OR-Tools.')
    if not all([rules.enforce_teacher_conflicts,rules.enforce_section_conflicts,rules.enforce_room_conflicts]):
        unsupported.append('Το FET επιβάλλει υποχρεωτικά όλες τις συγκρούσεις· οι αντίστοιχοι κανόνες πρέπει να είναι ενεργοί.')
    if not rules.enforce_assignment_coverage:unsupported.append('Μερική κάλυψη αναθέσεων: FET trial απαιτεί πλήρη υπάρχουσα κάλυψη.')
    if any(r.is_co_teaching and not r.co_teacher_id for r in data.teaching_requirements):unsupported.append('Συνδιδασκαλία χωρίς δεύτερο εκπαιδευτικό.')
    binary=probe_fet(executable if executable is not None else getattr(rules,'fet_executable',None)) if probe else {'available':None}
    return {'engine':'fet','binary':binary,'supported':not unsupported and (binary['available'] is True if probe else True),
            'unsupported':list(dict.fromkeys(unsupported)),
            'translated':['Πλήρης κάλυψη υπαρχουσών αναθέσεων','Συγκρούσεις καθηγητή/συνδιδασκαλίας/βασικού τμήματος/αίθουσας','Συμβατές διαθέσιμες αίθουσες','Υποχρεωτικά ρεπό και μη διαθέσιμες ώρες καθηγητή','Μέγιστες συνεχόμενες ώρες','Απαγόρευση πρώτης ή τελευταίας ώρας','Διαθεσιμότητα τμημάτων, αιθουσών και μαθημάτων','Ημερήσια όρια ωρών και όρια κενών','Χρονικά διαστήματα και ελάχιστες ημέρες όπου αντιστοιχούν ακριβώς','Συγκεκριμένη δίωρη συνεχόμενη ανάθεση','Υποχρεωτική παρουσία διαθέσιμων ημερών','Κατανομή όλων των μαθημάτων χωρίς ημερήσιες επαναλήψεις (όπου μεταφράζεται πιστά)','Μηδενικά εσωτερικά ή αρχικά μαθητικά κενά']
                         + (['Ανώνυμες ομάδες μαθητών ΓΕΛ και συγχρονισμός παράλληλων μαθημάτων',
                             'Κατανομή εξάωρων μαθημάτων σε πέντε ημέρες'] if data.school_type == "gel" else [])
                         + (['Συγχρονισμός ομάδων και εναλλαγές Γυμνασίου'] if plan.gym else []),
            'quality_note':'Οι στόχοι ποιότητας και η ισοκατανομή αξιολογούνται ανεξάρτητα μετά τη λύση· δεν μεταφέρονται αυτούσιοι στο FET.'
                           + (' Οι υποομάδες SSA.time αποτυπώνουν κοινά ωράρια και πλήθη μαθητών. '
                              'Δεν προσδιορίζουν ποιοι μαθητές συμμετέχουν σε κάθε συνδυασμό ομάδων.'
                              if plan.gym and plan.gym.abstract else '')}
