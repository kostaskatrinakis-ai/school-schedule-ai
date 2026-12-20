"""Compare isolated OR-Tools and FET runs, and accept only a validated, current candidate."""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import tempfile
import sys
import time
import uuid

from src.data_models import SchoolScheduleInput, WeeklySchedule
from src.services.fet_exchange import checked_commit
from src.services.preference_scorer import score_schedule_for_preferences
from src.services.schedule_quality import hard_schedule_errors, schedule_quality
from src.services.school_data_store import SchoolDataStore, atomic_bytes
from src.solvers.common import assignment_shadow_ids
from src.solvers.fet_capabilities import fet_capabilities, probe_fet
from src.solvers.fet_source import digest_json, source_only


def _locations():
    # Do not execute a downloaded file just because it has a plausible name in a working directory.
    name = "fet-cl.exe" if os.name == "nt" else "fet-cl"
    roots = []
    if os.name == "nt":
        for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            if os.environ.get(env):
                root = Path(os.environ[env])
                roots.extend([root, root / "Programs"])
    elif sys.platform == "darwin":
        parent = Path.home() / "Library/Application Support"
        for name_of_app in ("School Schedule AI - FET Preview", "School Schedule AI"):
            support = parent / name_of_app / "External Tools/FET"
            yield from sorted(support.glob("*/fet-cl"), reverse=True)
        for path in ("/Applications", Path.home() / "Applications"):
            roots.append(Path(path))
            yield Path(path) / "FET.app/Contents/MacOS/fet-cl"
        yield Path("/opt/homebrew/bin/fet-cl")
    for root in roots:
        if root.is_absolute():
            for pattern in ("FET*/", "fet*/"):
                for folder in sorted(root.glob(pattern), reverse=True):
                    yield folder / name
                    yield folder / "bin" / name
    for folder in ["/usr/local/bin", "/usr/bin", *os.get_exec_path()]:
        base = Path(folder)
        if base.is_absolute() and base.resolve() != Path.cwd():
            yield base / name


def detect(data):
    configured = data.solver_rules.fet_executable
    paths = [Path(configured)] if configured else []
    for path in dict.fromkeys([*paths, *_locations()]):
        if path.name.lower() not in ("fet-cl", "fet-cl.exe") or not path.is_file():
            continue
        binary = probe_fet(str(path))
        if binary["available"]:
            return dict(status="ok", saved=False, **binary)
    return dict(status="ok", saved=False, available=False, executable="", version="",
                message="Δεν βρέθηκε συμβατό FET 7.x. Επιλέξτε το εκτελέσιμο fet-cl του FET.")


def _preferences(data, schedule):
    """Fraction of active explicit soft constraints satisfied in full on the same audit."""
    from src.services.emergency_rule_audit import audit_registered_rules
    from src.services.editable_schedule_rules import active_constraints
    expected = [c.id for c in active_constraints(data) if not c.is_hard]
    if not expected:
        return None, 0, 0
    checked = [item for item in audit_registered_rules(data, schedule) if not item["is_hard"]]
    if sorted(item["rule_id"] for item in checked) != sorted(expected):
        raise ValueError("Δεν αξιολογήθηκαν όλες οι προτιμήσεις.")
    count = sum(item["violation_units"] == 0 for item in checked)
    return round(100 * count / len(checked), 2), count, len(checked)


def _fet_problem(data):
    # FET's probability is not an OR-Tools penalty. Compare hard feasibility and
    # measure preference satisfaction on the original, unchanged school.
    from src.services.editable_schedule_rules import active_constraints
    if not any(not c.is_hard for c in active_constraints(data)):
        return data
    if data.fet_source:
        raise ValueError("Δεν είναι ασφαλής η διάσπαση των προτιμήσεων από το αρχικό αρχείο FET.")
    trial = deepcopy(data)
    trial.constraints = [c for c in trial.constraints if c.is_hard]
    return trial


def explain_candidates(rows, seconds):
    """Explain observed tradeoffs locally, without sending any school data or invoking a provider."""
    a, b = rows
    valid = [r for r in rows if r["feasible"]]
    lines = [f"Ίδιοι υποχρεωτικοί κανόνες και όριο {seconds} δευτ. ανά μηχανή."]
    if len(valid) == 2:
        lines.append("Και οι δύο λύσεις καλύπτουν όλες τις ώρες χωρίς υποχρεωτικές παραβιάσεις.")
        if a["gaps"] == b["gaps"]:
            lines.append("Οι δύο λύσεις έχουν τον ίδιο αριθμό κενών.")
        else:
            best = min(valid, key=lambda r: r["gaps"])
            n = abs(a["gaps"] - b["gaps"])
            lines.append(f"Για λιγότερα κενά προτιμήστε {best['label']} ({n} λιγότερα).")
        if a["preference_total"] and a["preference_met"] != b["preference_met"]:
            best = max(valid, key=lambda r: r["preference_met"])
            lines.append(f"Για περισσότερες πλήρως ικανοποιημένες προτιμήσεις προτιμήστε {best['label']} "
                         f"({best['preference_met']} από {best['preference_total']}).")
        if abs(a["seconds"] - b["seconds"]) >= 0.1:
            fastest = min(valid, key=lambda r: r["seconds"])
            lines.append(f"Η λύση {fastest['label']} ολοκληρώθηκε πιο γρήγορα σε αυτή τη δοκιμή.")
    elif valid:
        lines.append(f"Μόνο η λύση {valid[0]['label']} πέρασε τον έλεγχο και μπορεί να επιλεγεί.")
    else:
        lines.append("Καμία λύση δεν πέρασε τον έλεγχο. Το πρόγραμμα διατηρείται.")
    if any(r["preference_total"] for r in valid):
        lines.append("Το ποσοστό μετρά τις ενεργές προτιμήσεις που τηρήθηκαν πλήρως. "
                     "Το OR-Tools χρησιμοποιεί τα βάρη τους στην αναζήτηση. Στο FET αξιολογούνται μετά τη λύση.")
    elif valid:
        lines.append("Χωρίς ενεργές προτιμήσεις δεν υπολογίζεται ποσοστό.")
    return " ".join(lines)


def _candidate(data, engine, seconds, total):
    from src.solvers.fet_adapter import FETSolverAdapter
    from src.solvers.ortools_adapter import ORToolsSolverAdapter
    trial = deepcopy(_fet_problem(data) if engine == "fet" else data)
    # A saved incumbent can be returned by OR-Tools even when its worker never started.
    # Start both searches with an empty grid to make the comparison a fresh run.
    trial.base_schedule = WeeklySchedule()
    trial.sync_legacy_from_core()
    trial.solver_rules.solver_engine = engine
    adapter = FETSolverAdapter() if engine == "fet" else ORToolsSolverAdapter()
    started = time.monotonic()
    row = dict(engine=engine, label="FET" if engine == "fet" else "OR-Tools",
               feasible=False, covered=0, total=total, gaps=None, hard_errors=None, preference_score=None,
               preference_percent=None, preference_met=0, preference_total=0)
    try:
        with tempfile.TemporaryDirectory(prefix="comparison-") as directory:
            options = {"run_root": directory} if engine == "fet" else {}
            result = adapter.solve(payload=trial, max_time_seconds=seconds, **options)
        row["covered"] = len(result.schedule.entries())
        if not result.feasible and not row["covered"]:
            row["details"] = f"Δεν βρέθηκε λύση ({result.status})."
            return row, None
        errors = hard_schedule_errors(data, result.schedule, require_coverage=True)
        row["hard_errors"] = len(errors)
        if not result.feasible or errors or row["covered"] != total:
            row["details"] = f"Δεν προέκυψε αποδεκτή λύση ({result.status}). " + " ".join(errors[:3])
            return row, None
        quality = schedule_quality(data, result.schedule)
        percent, met, count = _preferences(data, result.schedule)
        row.update(feasible=True, preference_percent=percent, preference_met=met, preference_total=count, gaps=quality["teacher_gap_periods"],
                   preference_score=round(score_schedule_for_preferences(result.metrics, result.score_breakdown, None), 3),
                   details=f"Ημέρες εκπαιδευτικών με κενά: {quality['teacher_days_with_gaps']}.")
        return row, result.schedule.model_dump(mode="json")
    except Exception as exc:
        row["details"] = "Η δοκιμή απέτυχε. " + str(exc)[:350]
        return row, None
    finally:
        row["seconds"] = round(time.monotonic() - started, 3)


def _compare(folder, data, current, params):
    seconds = int(params.get("seconds", 15))
    if not 1 <= seconds <= 60:
        raise ValueError("Επιλέξτε χρόνο από 1 έως 60 δευτερόλεπτα ανά μηχανή.")
    if source_only(data):
        raise ValueError("Το σχολείο περιέχει ειδικούς κανόνες FET χωρίς ισοδύναμο στο OR-Tools. "
                         "Η σύγκριση θα είχε διαφορετικούς κανόνες και ακυρώθηκε.")
    shadow = assignment_shadow_ids(data)
    total = sum(r.hours_per_week for r in data.teaching_requirements if r.id not in shadow)
    if not total:
        raise ValueError("Δεν υπάρχουν ώρες προς σύγκριση.")
    executable = str(params.get("executable") or data.solver_rules.fet_executable or "").strip()
    if not executable:
        executable = detect(data)["executable"]
    data.solver_rules.fet_executable = executable
    cap = fet_capabilities(_fet_problem(data))
    if not cap["supported"]:
        issues = ["Δεν εκτελέστηκε σύγκριση. Οι δύο μηχανές δεν μπορούν να λάβουν τους ίδιους υποχρεωτικούς κανόνες."] if cap["unsupported"] else []
        issues.extend(cap["unsupported"][:8])
        if not cap["binary"]["available"]:
            issues.insert(0, cap["binary"]["message"])
        raise ValueError(" ".join(issues))
    rows = []
    payload = dict(revision=current, schedules={}, nonce=uuid.uuid4().hex)
    for name in ("ortools", "fet"):
        metrics, schedule = _candidate(data, name, seconds, total)
        rows.append(metrics)
        if schedule is not None:
            payload["schedules"][name] = schedule
    payload["seconds"] = seconds
    payload["metrics"] = [{k: v for k, v in row.items() if k != "details"} for row in rows]
    key = digest_json(payload)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_bytes(folder / (key + ".json"), json.dumps(payload, ensure_ascii=False).encode())
    atomic_bytes(folder / "latest", key.encode("ascii"))
    summary = explain_candidates(rows, seconds)
    if data.duty_assignments or data.emergency_plans:
        summary += " Αν αλλάξετε πρόγραμμα, ελέγξτε τις υπάρχουσες εφημερίες και τα έκτακτα."
    return dict(status="ok", saved=False, comparison_id=key, summary=summary, candidates=rows)


def explain_latest(profile):
    """Answer a read-only assistant question from current aggregate metrics only."""
    unavailable = ("Δεν υπάρχει πρόσφατη σύγκριση για αυτά τα δεδομένα. "
                   "Ανοίξτε «Σύγκριση λύσεων OR-Tools και FET» στο Πρόγραμμα.")
    if not profile:
        return unavailable
    store = SchoolDataStore(profile)
    folder = store.path.parent / ".fet-comparisons"
    try:
        key = (folder / "latest").read_text(encoding="ascii")
        if not re.fullmatch("[a-f0-9]{64}", key):
            return unavailable
        path = folder / (key + ".json")
        if path.is_symlink() or not path.is_file():
            return unavailable
        payload = json.loads(path.read_bytes())
        if digest_json(payload) != key or payload["revision"] != store.read()[1]:
            return unavailable
        metrics = payload["metrics"]
        result = [explain_candidates(metrics, payload["seconds"])]
        for row in metrics:
            if not row["feasible"]:
                continue
            line = (f"{row['label']} · {row['covered']}/{row['total']} ώρες, "
                    f"{row['gaps']} κενά και {row['hard_errors']} υποχρεωτικές παραβιάσεις.")
            if row["preference_total"]:
                line += f" Ικανοποιήθηκαν {row['preference_met']} από {row['preference_total']} προτιμήσεις."
            result.append(line)
        return "\n".join(result)
    except (OSError, ValueError, KeyError, TypeError):
        return unavailable


def control_fet(command, params):
    from src.state_manager import DATA_FILE
    store = SchoolDataStore(DATA_FILE)
    previous, current = store.read()
    data = SchoolScheduleInput.model_validate(previous)
    folder = store.path.parent / ".fet-comparisons"
    if command == "detect-fet":
        return detect(data)
    if command == "compare-fet":
        return _compare(folder, data, current, params)
    key, engine = params.get("comparison_id", ""), params.get("engine")
    if command != "accept-fet-comparison" or not re.fullmatch("[a-f0-9]{64}", key) or engine not in ("ortools", "fet"):
        raise ValueError("Μη έγκυρη επιλογή σύγκρισης.")
    path = folder / (key + ".json")
    if path.is_symlink() or not path.is_file():
        raise ValueError("Χρειάζεται νέα σύγκριση.")
    payload = json.loads(path.read_bytes())
    if digest_json(payload) != key or payload["revision"] != current:
        raise ValueError("Τα δεδομένα άλλαξαν μετά τη σύγκριση. Εκτελέστε τη ξανά.")
    if engine not in payload["schedules"]:
        raise ValueError("Η λύση δεν είναι διαθέσιμη.")
    schedule = WeeklySchedule.model_validate(payload["schedules"][engine])
    errors = hard_schedule_errors(data, schedule, require_coverage=True)
    if errors or not schedule.entries():
        raise ValueError("Η λύση απορρίφθηκε. " + " ".join(errors[:4]))
    data.base_schedule = schedule
    data.sync_legacy_from_core()
    backup = checked_commit(store, previous, current, {**previous, **data.model_dump(mode="json")})
    return dict(status="ok", saved=True, backup_path=backup, schedule_entry_count=len(schedule.entries()),
                applied=[f"Αποθηκεύτηκε η λύση {engine}. Αντίγραφο στο {backup}"])
