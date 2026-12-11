"""Independent transport-model review of every possible pupil timetable.

No production partition/cohort helpers. The oracle enumerates group choices,
checks each possible child's retained lessons and departure, and maximizes the
number requiring supervision over all integer intersection tables with the
declared marginal counts. Group synchronization is checked from the baseline.
"""
import json, sys
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
from ortools.sat.python import cp_model


def review(data, request, plan):
    day=request['day']; absent=set(request.get('absent_teacher_ids',[]))
    absent_bases=set(request.get('absent_section_ids',[])); closed=set(request.get('unavailable_room_ids',[]))
    sections={s['id']:s for s in data['sections']}
    original=[e for a in data['base_schedule']['scheduled_assignments'] for e in a['entries'] if e['slot']['day']==day]
    actual=[e for a in plan['repaired_schedule']['scheduled_assignments'] for e in a['entries']]
    survives=lambda e:e.get('room_id') not in closed and (e['teacher_id'] not in absent or (e.get('co_teacher_id') and e['co_teacher_id'] not in absent)) and bool(set(sections[e['section_id']].get('member_section_ids') or [e['section_id']])-absent_bases)
    errors=[]; bases={}; bundle_before=defaultdict(Counter); bundle_after=defaultdict(Counter)
    for e in original:
        family=sections[e['section_id']].get('parallel_group_id')
        if family and survives(e):bundle_before[family,e['slot']['period']][e['assignment_id']]+=1
    for e in actual:
        if not 1<=e['slot']['period']<=min(7,data['schedule_frame']['periods_per_day']):errors.append('Outside seven-period day')
        family=sections[e['section_id']].get('parallel_group_id')
        if family:bundle_after[family,e['slot']['period']][e['assignment_id']]+=1
    for (family,_), members in bundle_before.items():
        if not any(f==family and members<=after for (f,_),after in bundle_after.items()):errors.append('Broken parallel group block: '+family)
    primary_cells=Counter()
    for group in data['sections']:
        rotation=group.get('rotation')
        if not rotation:continue
        primary=[e['slot']['period'] for e in actual if e['section_id']==group['id'] and e['subject_id']==rotation['primary_subject_id']]
        for period in primary:primary_cells[group.get('parallel_group_id') or group['id'],period]+=1
        if rotation.get('separate_primary_hours') and any(p+1 in primary for p in primary):errors.append('Broken separation of primary rotation hours')
    if any(n>1 for n in primary_cells.values()):errors.append('Two primary rotation activities at once')
    for base in data['sections']:
        if base.get('is_teaching_group') or base['id'] in absent_bases:continue
        families=defaultdict(dict); n=base['count']
        for group in data['sections']:
            if group.get('is_teaching_group') and base['id'] in group.get('member_section_ids',[]):
                count=group.get('member_student_counts',{}).get(base['id'],group['count'] if len(group['member_section_ids'])==1 else None)
                if count is None:raise ValueError('Missing base marginal')
                if count:families[group.get('parallel_group_id') or group['id']][group['id']]=count
        options=[]
        for family,counts in sorted(families.items()):
            items=list(sorted(counts.items()));remaining=n-sum(counts.values())
            if remaining:items.append((None,remaining))
            options.append(items)
        paths=[]
        unfilled=any(group.get('rotation') and base['id'] in group.get('member_section_ids',[]) and
            any(subject!=group['rotation']['primary_subject_id'] and
                sum(r['hours_per_week'] for r in data['teaching_requirements'] if r['section_id']==group['id'] and r['subject_id']==subject)<hours
                for subject,hours in group['rotation']['subject_hours'].items()) for group in data['sections'])
        exceptions=set((plan.get('relaxation_approval') or {}).get('selected_ids',[]))
        for choices in product(*options):
            groups={gid for gid,_ in choices if gid}; memberships=groups|{base['id']}
            before=[e for e in original if e['section_id'] in memberships]
            after=[e for e in actual if e['section_id'] in memberships]
            periods=[e['slot']['period'] for e in after]
            if len(periods)!=len(set(periods)):errors.append(base['id']+': possible pupil has simultaneous lessons')
            if Counter(e['assignment_id'] for e in before if survives(e))!=Counter(e['assignment_id'] for e in after):errors.append(base['id']+': retained lessons differ')
            cancelled=any(not survives(e) for e in before)
            for rule in data.get('constraints',[]):
                if rule.get('constraint_type')!='school_early_finish' or not rule.get('is_hard',True) or not rule.get('is_enabled',True) or not rule.get('min_daily_periods') or 'rule:'+rule['id'] in exceptions:continue
                minimum=rule['min_daily_periods']
                if cancelled or unfilled:minimum=min(minimum,sum(bool(survives(e)) for e in before))
                if len(set(periods))<minimum:errors.append(base['id']+': possible pupil below applicable daily minimum')
            old_end=max((e['slot']['period'] for e in before),default=0)
            if not request.get('allow_day_extension') and max(periods,default=0)>old_end:errors.append(base['id']+': possible pupil leaves after original end')
            paths.append(dict(groups=sorted(groups),choices=choices,periods=sorted(periods),original_end=old_end))
        model=cp_model.CpModel(); variables=[model.NewIntVar(0,min((c for _,c in p['choices']),default=n),f'n{i}') for i,p in enumerate(paths)]
        model.Add(sum(variables)==n)
        for i,opts in enumerate(options):
            for gid,count in opts:model.Add(sum(v for v,p in zip(variables,paths) if p['choices'][i][0]==gid)==count)
        end=max((max(p['periods'],default=0) for p in paths),default=0); supervision=[]
        for hour in range(1,end+1):
            for kind in ['gap_before_lesson','early_finish']:
                affected=[v for v,p in zip(variables,paths) if hour not in p['periods'] and ((hour>max(p['periods'],default=0))==(kind=='early_finish'))]
                model.Maximize(sum(affected));solver=cp_model.CpSolver();solver.parameters.num_search_workers=1
                assert solver.Solve(model)==cp_model.OPTIMAL
                maximum=round(solver.ObjectiveValue())
                reports=[g for g in plan.get('supervision_gaps',[]) if g['section_id']==base['id'] and g['period']==hour and g['kind']==kind]
                reported=sum(g['student_count'] for g in reports)
                if reported<maximum or reported>n:errors.append(f'{base["id"]}: unsafe supervision bound {hour}/{kind}: {reported} vs {maximum}')
                if maximum or reported:supervision.append(dict(period=hour,kind=kind,maximum_possible=maximum,reported_upper=reported))
        bases[base['id']]=dict(name=base['name'],paths=[{k:v for k,v in p.items() if k!='choices'} for p in paths],supervision=supervision)
    return dict(errors=sorted(set(errors)),bases=bases,possible_paths=sum(len(b['paths']) for b in bases.values()))


def main():
    totals=[]
    for folder in map(Path,sys.argv[1:]):
        data=json.loads((folder/'school.json').read_text());summary=json.loads((folder/'summary.json').read_text())
        for item in summary:
            if item['status']!='ok':continue
            response=json.loads((folder/(item['id']+'.json')).read_text())
            report=review(data,item['payload'],response['emergency_plan'])
            (folder/(item['id']+'-practical.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2))
            totals.append(dict(folder=str(folder),id=item['id'],errors=report['errors'],possible_paths=report['possible_paths']))
        (folder/'practical-summary.json').write_text(json.dumps([r for r in totals if r['folder']==str(folder)],ensure_ascii=False,indent=2))
    print(json.dumps(dict(programs=len(totals),possible_paths=sum(r['possible_paths'] for r in totals),errors=[r for r in totals if r['errors']]),ensure_ascii=False))
    assert not any(r['errors'] for r in totals)

if __name__=='__main__':main()
