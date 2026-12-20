"""Preserve original FET XML and the mapping of its activities. No execution paths are imported."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from xml.etree import ElementTree as ET

from src.services.school_data_store import atomic_bytes


def digest_json(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def problem_fingerprint(data):
    # The chosen engine, its path, its budget and the current solution are not inputs to the XML.
    keys = {"school_name", "schedule_frame", "teachers", "subjects", "sections", "rooms",
            "teaching_requirements", "constraints", "solver_rules", "external_teaching",
            "teacher_travel", "teacher_workload_targets"}
    payload = data.model_dump(mode="json", include=keys)
    for key in ("solver_engine", "fet_executable", "solver_workers", "solver_time_budget_seconds"):
        payload["solver_rules"].pop(key, None)
    for name in ("teachers", "subjects", "sections", "rooms", "teaching_requirements", "constraints"):
        payload[name].sort(key=lambda row: row["id"])
    return digest_json(payload)


def source_available(data):
    source = getattr(data, "fet_source", None)
    return bool(source and source.get("xml") and source.get("fingerprint") == problem_fingerprint(data))


def source_only(data):
    return (getattr(data, "fet_source", None) or {}).get("native_only_rules", [])


def require_native_engine(data):
    if source_only(data) and data.solver_rules.solver_engine != "fet":
        raise ValueError("Το σχολείο έχει περιορισμούς που εφαρμόζει μόνο το FET. "
                         "Επιλέξτε εξωτερικό FET για να μη χαθούν κανόνες.")


def write_source(data, path):
    if not source_available(data):
        raise ValueError("Τα δεδομένα του σχολείου έχουν αλλάξει από την εισαγωγή FET.")
    source = data.fet_source
    xml = source["xml"].encode("utf-8")
    if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
        raise ValueError("Μη έγκυρο αρχείο FET.")
    root = ET.fromstring(xml)
    mapping = source["activity_map"]
    ids = [a.findtext("Id", "").strip() for a in root.findall("Activities_List/Activity")
           if a.findtext("Active", "true").strip().lower() not in {"false", "no", "0"}]
    coverage = Counter()
    for item in mapping.values():
        coverage[item["requirement_id"]] += int(item.get("duration", 1))
    if (len(ids) != len(set(ids)) or set(ids) != set(mapping)
            or dict(coverage) != {r.id: r.hours_per_week for r in data.teaching_requirements}):
        raise ValueError("Οι δραστηριότητες FET δεν αντιστοιχούν ακριβώς στις αναθέσεις.")
    atomic_bytes(path.with_suffix(".mapping.json"), json.dumps(mapping, ensure_ascii=False, indent=2).encode())
    atomic_bytes(path, xml)
    return mapping


def output_labels(data):
    """Map the original FET labels, including non-numeric hours, to timetable positions."""
    if not source_available(data):
        return ({d.value: d for d in data.schedule_frame.days},
                {str(i): i for i in range(1, data.schedule_frame.periods_per_day + 1)},
                {r.id: r.id for r in data.rooms})
    root = ET.fromstring(data.fet_source["xml"])
    def labels(query):
        return [n.findtext("Name", "").strip() for n in root.findall(query)]
    days = labels("Days_List/Day") or [d.value for d in data.schedule_frame.days]
    hours = labels("Hours_List/Hour") or [str(n) for n in range(1, data.schedule_frame.periods_per_day + 1)]
    return (dict(zip(days, data.schedule_frame.days, strict=True)),
            {label: n for n, label in enumerate(hours, 1)},
            data.fet_source["room_ids"])
