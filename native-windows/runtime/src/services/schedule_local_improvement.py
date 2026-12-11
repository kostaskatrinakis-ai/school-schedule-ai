"""Bounded local moves/swaps of real teaching bundles, with hard validation."""
import time
import itertools
from collections import defaultdict
from src.services.schedule_quality import schedule_quality,hard_schedule_errors,improves_incumbent,quality_key
from src.teaching_group_logic import build_sections_by_id,occupied_section_ids_for_requirement


def improve_schedule_locally(data,schedule,deadline,reference_quality=None,locked_entries=()):
    from src.services.solver_continuation import improvement_quality as schedule_quality, improves_quality as improves_incumbent
    current=schedule.model_copy(deep=True);quality=schedule_quality(data,current)
    reference_quality=reference_quality or schedule_quality(data,data.base_schedule)
    if hard_schedule_errors(data,current):return current,{'accepted':0,'tested':0,'reason':'invalid initial schedule'}
    sections=build_sections_by_id(data.sections);req={r.id:r for r in data.teaching_requirements};days=[d.value for d in data.schedule_frame.days];n=data.schedule_frame.periods_per_day
    from src.services.student_load_balance import student_daily_targets
    targets=student_daily_targets(data)
    accepted=tested=0;started=time.monotonic()
    locked_facts={e.model_dump_json() for e in locked_entries}
    while time.monotonic()<deadline:
        bundles=defaultdict(list);entries=current.entries()
        for index,e in enumerate(entries):
            occupied=occupied_section_ids_for_requirement(req[e.assignment_id],sections)
            bases=[sid for sid in occupied if not sections[sid].is_teaching_group]
            if len(bases)==1:bundles[(bases[0],e.slot.day.value,int(e.slot.period))].append(index)
        # Try balancing long/short student days first, then all within-class swaps.
        candidates=[]
        for sid in sorted(s.id for s in data.sections if not s.is_teaching_group):
            loads={d:max([p for s,day,p in bundles if s==sid and day==d] or [0]) for d in days}
            for src in days:
                for dst in days:
                    if loads[src]>loads[dst]+1 and loads[src] and loads[dst]<n:
                        candidates.append(((sid,src,loads[src]),(sid,dst,loads[dst]+1)))
            cells=sorted(k for k in bundles if k[0]==sid)
            for i,a in enumerate(cells):
                for b in cells[i+1:]:candidates.append((a,b))
        improved=False
        for a,b in candidates:
            if time.monotonic()>=deadline:break
            ia=bundles[a];ib=bundles.get(b,[]);moving=set(ia+ib)
            if any(entries[i].model_dump_json() in locked_facts for i in moving):continue
            # Fast teacher/room conflict rejection before copying/validating.
            outside_teacher=set();outside_room=set()
            for i,e in enumerate(entries):
                if i in moving:continue
                if (e.slot.day.value,int(e.slot.period)) not in {(a[1],a[2]),(b[1],b[2])}:continue
                for tid in {e.teacher_id,e.co_teacher_id}-{None}:outside_teacher.add((tid,e.slot.day.value,int(e.slot.period)))
                if e.room_id:outside_room.add((e.room_id,e.slot.day.value,int(e.slot.period)))
            bad=False
            for indices,target in ((ia,b),(ib,a)):
                for i in indices:
                    e=entries[i]
                    if any((tid,target[1],target[2]) in outside_teacher for tid in {e.teacher_id,e.co_teacher_id}-{None}) or (e.room_id and (e.room_id,target[1],target[2]) in outside_room):bad=True;break
                if bad:break
            if bad:continue
            candidate=current.model_copy(deep=True);ce=candidate.entries()
            for indices,target in ((ia,b),(ib,a)):
                for i in indices:
                    ce[i].slot=ce[i].slot.model_copy(update={'day':data.schedule_frame.days[days.index(target[1])],'period':target[2]})
            tested+=1;candidate_quality=schedule_quality(data,candidate)
            if not improves_incumbent(reference_quality,candidate_quality) or not improves_incumbent(quality,candidate_quality):continue
            if hard_schedule_errors(data,candidate):continue
            current=candidate;quality=candidate_quality;accepted+=1;improved=True;break
        if not improved:
            # A short day often cannot be extended because its teacher is busy in
            # another class. Try one explicit freeing swap in that class, then
            # move the real last-period bundle; validate the entire three-cell edit.
            for sid in sorted(s.id for s in data.sections if not s.is_teaching_group):
                loads={d:max([p for b,day,p in bundles if b==sid and day==d] or [0]) for d in days}
                for dst in days:
                    if loads[dst]>=targets[sid]:continue
                    target=(sid,dst,loads[dst]+1)
                    for src in days:
                        if loads[src]<=targets[sid]:continue
                        source=(sid,src,loads[src]);ia=bundles.get(source,[])
                        tids=set().union(*({entries[i].teacher_id,entries[i].co_teacher_id}-{None} for i in ia))
                        conflicts=[key for key,indices in bundles.items() if key[0]!=sid and key[1:]==target[1:] and any(tids & ({entries[i].teacher_id,entries[i].co_teacher_id}-{None}) for i in indices)]
                        if not conflicts:
                            adjacent=[key for key,indices in bundles.items() if key[0]!=sid and key[1]==dst and 0<abs(key[2]-target[2])<=data.solver_rules.max_continuous_hours and any(tids & ({entries[i].teacher_id,entries[i].co_teacher_id}-{None}) for i in indices)]
                            if adjacent:conflicts=[min(adjacent,key=lambda k:(abs(k[2]-target[2]),k))]
                        if not 1<=len(conflicts)<=2:continue
                        alternatives=[sorted(k for k in bundles if k[0]==busy[0] and k!=busy) for busy in conflicts]
                        for choices in itertools.product(*alternatives):
                            if time.monotonic()>=deadline:break
                            transfers=[(ia,target)]
                            for busy,other in zip(conflicts,choices):
                                transfers.extend(((bundles[busy],other),(bundles[other],busy)))
                            if any(entries[i].model_dump_json() in locked_facts for indices,_ in transfers for i in indices):continue
                            candidate=current.model_copy(deep=True);ce=candidate.entries()
                            for indices,to in transfers:
                                for i in indices:ce[i].slot=ce[i].slot.model_copy(update={'day':data.schedule_frame.days[days.index(to[1])],'period':to[2]})
                            tested+=1;cq=schedule_quality(data,candidate)
                            if not improves_incumbent(reference_quality,cq) or not improves_incumbent(quality,cq):continue
                            if hard_schedule_errors(data,candidate):continue
                            current=candidate;quality=cq;accepted+=1;improved=True;break
                        if improved:break
                    if improved:break
                if improved:break
            if not improved:break
    return current,{'accepted':accepted,'tested':tested,'elapsed':round(time.monotonic()-started,3),'quality_key':quality_key(quality)}
