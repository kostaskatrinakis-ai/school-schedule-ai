"""Atomic cell edits for the teacher grid; no implicit school-name prompt."""
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, StrictInt
from typing import Literal
from src.domain.enums import Day
from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherTravel
from src.services.external_school_calendar import (
    commitment_blocked_periods, commitment_periods, external_calendar, external_input_errors,
)


class GridCellEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: Day
    period: StrictInt
    status: Literal["allowed", "blocked", "conditional", "external", "travel"]


def _generic_school(data):
    prefix = "EXT_SCHOOL_UNSPECIFIED"
    current = next((s for s in data.external_schools if not s.details_known and s.id.startswith(prefix)), None)
    if current is not None:
        return current.id
    school_id = prefix if not any(s.id == prefix for s in data.external_schools) else prefix+"_"+uuid4().hex[:8]
    data.external_schools.append(ExternalSchool(id=school_id,name="Άλλο σχολείο",details_known=False,
                                               co_located=False,travel_periods=0))
    return school_id


def _release_cell(data, teacher_id, day, period):
    kept=[]
    for original in data.external_teaching:
        if original.teacher_id != teacher_id or original.day != day or period not in commitment_blocked_periods(original,data.schedule_frame.periods_per_day):
            kept.append(original)
            continue
        row=original.model_copy(deep=True)
        if row.all_day:
            row.excluded_periods=sorted(set(row.excluded_periods)|{period})
        else:
            row.periods=sorted(commitment_periods(row)-{period})
            row.excluded_periods=[]
        if commitment_blocked_periods(row,data.schedule_frame.periods_per_day):
            kept.append(ExternalTeaching.model_validate(row.model_dump()))
    data.external_teaching=kept
    kept=[]
    for original in data.teacher_travel:
        if original.teacher_id != teacher_id or original.day != day or period not in original.periods:
            kept.append(original)
            continue
        remaining=sorted(set(original.periods)-{period})
        if remaining:
            kept.append(original.model_copy(update={"periods":remaining},deep=True))
    data.teacher_travel=kept


def apply_external_grid_edits(data,teacher_id,changes,grid):
    """Mutate only the caller's copy. The grid service performs one final save."""
    if teacher_id not in {t.id for t in data.teachers}:
        raise ValueError("Επίλεξε υπαρκτό εκπαιδευτικό.")
    if not isinstance(changes,list) or len(changes)>len(data.schedule_frame.days)*data.schedule_frame.periods_per_day:
        raise ValueError("Οι αλλαγές του πλέγματος πρέπει να περιέχουν μία δήλωση ανά κελί.")
    edits=[GridCellEdit.model_validate(item) for item in changes]
    keys=[(edit.day,edit.period) for edit in edits]
    if len(keys)!=len(set(keys)):
        raise ValueError("Το ίδιο κελί έχει περισσότερες από μία αλλαγές.")
    for edit in edits:
        if edit.day not in data.schedule_frame.days or not 1<=edit.period<=data.schedule_frame.periods_per_day:
            raise ValueError("Η αλλαγή βρίσκεται εκτός του σχολικού ωραρίου.")
        raw_day=grid.get(edit.day.value) or {}
        shown=str(raw_day.get(str(edit.period),raw_day.get(edit.period,"allowed")) or "allowed").strip().lower()
        if shown!=edit.status:
            raise ValueError("Η κατάσταση του κελιού δεν συμφωνεί με την αλλαγή. Άνοιξε ξανά το πλέγμα.")
    unchanged={(day,str(period)) for day,row in grid.items() for period in row
               if (day,int(period)) not in {(edit.day.value,edit.period) for edit in edits}}
    validate_projected_grid(data,teacher_id,grid,cell_keys=unchanged)
    for edit in edits:
        existing=next((r for r in data.external_teaching if r.teacher_id==teacher_id and r.day==edit.day
                       and edit.period in commitment_blocked_periods(r,data.schedule_frame.periods_per_day)),None)
        if edit.status=="external" and existing and existing.teaching_hours_known and edit.period in commitment_periods(existing):
            continue  # Returning to the original teaching state preserves its school metadata.
        school_id=existing.school_id if existing is not None else None
        _release_cell(data,teacher_id,edit.day,edit.period)
        if edit.status=="external":
            data.external_teaching.append(ExternalTeaching(id="EXT_TEACH_"+uuid4().hex[:12],teacher_id=teacher_id,
                school_id=school_id or _generic_school(data),day=edit.day,periods=[edit.period]))
        elif edit.status=="travel":
            data.teacher_travel.append(TeacherTravel(id="TRAVEL_"+uuid4().hex[:12],teacher_id=teacher_id,
                                                    day=edit.day,periods=[edit.period]))
    errors=external_input_errors(data)
    if errors:
        raise ValueError("\n".join(errors))
    calendar=external_calendar(data)
    for edit in edits:
        cell=calendar.get((teacher_id,edit.day.value),{})
        automatic=cell.get("travel",set())-cell.get("manual_travel",set())
        if edit.status!="travel" and edit.period in automatic:
            raise ValueError("Η ώρα παραμένει απαραίτητη για αυτόματη μετακίνηση σε άλλο σχολείο. Άλλαξε πρώτα τη σχετική διδασκαλία ή τον δηλωμένο χρόνο μετακίνησης· δεν αποθηκεύτηκαν οι αλλαγές του πλέγματος.")
    validate_projected_grid(data,teacher_id,grid,cell_keys={(edit.day.value,str(edit.period)) for edit in edits})


def validate_projected_grid(data,teacher_id,grid,*,cell_keys=None):
    calendar=external_calendar(data)
    for day,row in grid.items():
        cell=calendar.get((teacher_id,day),{})
        for period,value in row.items():
            if cell_keys is not None and (day,str(period)) not in cell_keys:
                continue
            status=str(value or "allowed").strip().lower()
            if status not in {"external","travel"}:
                continue
            try: p=int(period)
            except (ValueError,TypeError): raise ValueError("Μη έγκυρη ώρα στο πλέγμα.")
            present=cell.get("blocked",set()) if status=="external" else cell.get("travel",set())
            if p not in present:
                raise ValueError("Η νέα δήλωση άλλου σχολείου ή μετακίνησης χρειάζεται την αντίστοιχη αλλαγή κελιού πριν την αποθήκευση.")
