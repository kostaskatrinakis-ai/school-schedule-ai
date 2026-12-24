"""Project a GEL group lesson onto its actual base sections and group views."""
from __future__ import annotations

from collections import defaultdict


def _pupils(group):
    """Anonymous numbers repeat between sections. Unknown membership never implies a link."""
    pupils = frozenset((sid, n) for sid in group.member_section_ids
                       for n in group.member_student_numbers.get(sid, ()))
    if len(pupils) != group.count:
        return frozenset()
    return pupils


def gel_group_targets(data) -> dict[str, list[str]]:
    """Group ID -> base and group views where its lessons should appear.

    For a split orientation the main view also needs the common 12-hour block
    and the 2-hour general education choice. Never infer these from names or
    from counts alone, or duplicate a lesson in the teacher's timetable.
    """
    if data.school_type != "gel":
        return {}
    groups = [s for s in data.sections if s.is_teaching_group]
    targets = {}
    bands = defaultdict(list)
    for group in groups:
        targets[group.id] = [group.id] + [
            sid for sid in group.member_section_ids
            if group.member_student_counts.get(sid) != 0 and group.member_student_numbers.get(sid) != []
        ]
        band = group.parallel_group_id or ""
        if band.startswith("GEL_orientation_"):
            bands[band].append((group.id, _pupils(group)))
    for band, mains in bands.items():
        if not band.endswith("_main"):
            continue
        for suffix in ("_core", "_general"):
            shared = bands.get(band.removesuffix("_main") + suffix, ())
            for main_id, pupils in mains:
                if pupils:
                    for group_id, covered in shared:
                        if pupils <= covered:
                            targets[group_id].append(main_id)
    return targets
