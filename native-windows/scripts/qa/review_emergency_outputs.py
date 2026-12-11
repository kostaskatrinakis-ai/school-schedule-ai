"""Operational review of every schedule: early moves, cancellations, pupil cover."""
import json,sys,os
from pathlib import Path
from collections import Counter,defaultdict

suffix=os.environ.get('EMERGENCY_REVIEW_SUFFIX','')
root=Path(sys.argv[1]);school=json.loads((root/'macos/school.json').read_text())
names={x['id']:x['name'] for key in ['teachers','sections','rooms','subjects'] for x in school[key]}
section_index={x['id']:x for x in school['sections']}
base_entries=[e for a in school['base_schedule']['scheduled_assignments'] for e in a['entries']]
all_reviews=[]
for batch in (sys.argv[2:] or ['macos','earlier-macos']):
 folder=root/batch
 summary=json.loads((folder/'summary.json').read_text())
 scenarios={x['id']:x for x in json.loads((folder/'scenarios.json').read_text())}
 for result in summary:
  item=dict(id=result['id'],batch=batch,status=result['status'],solver_status=result['solver_status'],request=result['payload'])
  if result['status']!='ok':
   item.update(verdict='Δεν παρήχθη πρόγραμμα',errors=result['errors']);all_reviews.append(item);continue
  raw=json.loads((folder/(item['id']+'.json')).read_text());plan=raw['emergency_plan'];entries=[e for a in plan['repaired_schedule']['scheduled_assignments'] for e in a['entries']]
  actual_by_req=defaultdict(list)
  for e in entries:actual_by_req[e['assignment_id']].append(e)
  focus=scenarios[item['id']].get('focus_teacher_id')
  moves=[];substitutions=[];cancelled=[]
  for change in plan['changes']:
   relevant=not focus or focus in [change.get('teacher_id'),change.get('original_co_teacher_id')]
   if relevant and change['original_period'] in [6,7] and change.get('new_period') in [1,2]:
    moves.append(dict(lesson=change['label'],original=change['original_period'],new=change['new_period']))
   if change['kind']=='primary_replaced':substitutions.append(dict(lesson=change['label'],replacement=names.get(change.get('replacement_teacher_id')),period=change['new_period']))
   if change['kind']=='cancelled':cancelled.append(dict(lesson=change['label'],reason=change['reason']))
  supervision=plan.get('supervision_gaps',[])
  waiting=[g for g in supervision if g['kind']=='gap_before_lesson']
  departure=[g for g in supervision if g['kind']=='early_finish']
  # Cross-check warnings against the reported pupil-gap count, not just a solver status.
  discrepancies=[]
  if plan['validation']['pupil_gap_periods'] and not waiting:discrepancies.append('Pupil gap has no supervision warning')
  teacher_timeline=defaultdict(list)
  for e in entries:
   label=names.get(e['section_id'],e['section_id'])+' · '+names.get(e['subject_id'],e['subject_id'])
   for teacher in [e['teacher_id'],e.get('co_teacher_id')]:
    if teacher:teacher_timeline[names.get(teacher,teacher)].append(dict(period=e['slot']['period'],lesson=label))
  section_timeline=defaultdict(lambda:defaultdict(list))
  covered=Counter(); original_ends=defaultdict(int)
  absent_sections=set(result['payload'].get('absent_section_ids',[]))
  for entry in base_entries:
   if entry['slot']['day']!=result['payload']['day']:continue
   section=section_index[entry['section_id']]
   for sid in (section.get('member_section_ids') or [section['id']]):original_ends[sid]=max(original_ends[sid],entry['slot']['period'])
  for entry in entries:
   section=section_index[entry['section_id']];period=entry['slot']['period']
   for sid in (section.get('member_section_ids') or [section['id']]):
    if sid in absent_sections:continue
    count=section.get('member_student_counts',{}).get(sid,0) if section.get('is_teaching_group') else section['count']
    covered[sid,period]+=count
    section_timeline[sid][period].append(dict(subject=names[entry['subject_id']],teacher=names[entry['teacher_id']],
      support=names.get(entry.get('co_teacher_id')),group=section['name'],students=count,room=names.get(entry.get('room_id'))))
  warning_counts=Counter()
  for gap in supervision:warning_counts[gap['section_id'],gap['period']]+=gap['student_count']
  full_early=[]
  for sid,periods in section_timeline.items():
   end=max(periods)
   for period in range(1,end+1):
    taught=covered[sid,period];total=section_index[sid]['count']
    if taught>total:discrepancies.append(names[sid]+f': too many pupils taught at period {period}')
    if total-taught!=warning_counts[sid,period]:discrepancies.append(names[sid]+f': missing/excess supervision warning at period {period} ({total-taught} pupils vs {warning_counts[sid,period]})')
   if end<original_ends[sid]:full_early.append(dict(section=names[sid],original_end=original_ends[sid],new_end=end))
  for sid in original_ends:
   if sid not in absent_sections and sid not in section_timeline:full_early.append(dict(section=names[sid],original_end=original_ends[sid],new_end=0))
  logical=[]
  if waiting:logical.append('Χρειάζεται ονομαστικός προγραμματισμός επίβλεψης πριν από επόμενο μάθημα· το πρόγραμμα δεν την αναθέτει αυτόματα.')
  if full_early:logical.append('Ολόκληρα τμήματα τελειώνουν νωρίτερα ή δεν έχουν κανένα μάθημα· χρειάζεται απόφαση και ενημέρωση για προσέλευση/αποχώρηση ή επίβλεψη.')
  if departure:logical.append('Χρειάζεται συνεννόηση για νωρίτερη αποχώρηση ή επίβλεψη των συγκεκριμένων μαθητών/υποομάδων.')
  if any('Κλειστή αίθουσα' in c['reason'] for c in cancelled):logical.append('Μαθήματα ακυρώθηκαν λόγω κλειστής αίθουσας. Δεν έγινε αναζήτηση εναλλακτικής αίθουσας.')
  if substitutions:logical.append('Οι αναπληρώσεις έγιναν μόνο από ήδη καταχωρημένους συνδιδάσκοντες.')
  if focus:logical.append('Οι μετακινήσεις νωρίτερα ελέγχθηκαν με τις καταχωρημένες διαθεσιμότητες· μη δηλωμένες δεσμεύσεις εκτός σχολείου δεν είναι γνωστές στο σύστημα.')
  item.update(verdict='Ελεγμένο διδακτικό πρόγραμμα με ανάγκη επίβλεψης' if waiting else 'Ελεγμένο διδακτικό πρόγραμμα',
    audit=result['audit'],logical_notes=logical,logical_discrepancies=discrepancies,
    early_moves=moves,substitutions=substitutions,cancellations=cancelled,
    waiting_pupils=waiting,early_departure=departure,full_section_early_departure=full_early,
    section_timeline={names[sid]:dict(sorted(periods.items())) for sid,periods in section_timeline.items()},
    focus_teacher=names.get(focus),teacher_timeline={k:sorted(v,key=lambda r:r['period']) for k,v in teacher_timeline.items()})
  all_reviews.append(item)
(root/('logical-reviews'+suffix+'.json')).write_text(json.dumps(all_reviews,ensure_ascii=False,indent=2))
lines=['ΕΛΕΓΧΟΣ ΕΚΤΑΚΤΟΥ ΠΡΟΓΡΑΜΜΑΤΟΣ — 13/10/2026','Κάθε περίπτωση βασίζεται στο ίδιο αντίγραφο πραγματικών δεδομένων. Κανένα δοκιμαστικό πρόγραμμα δεν αποθηκεύτηκε στο σχολείο.','']
for r in all_reviews:
 q=r['request'];lines += [r['id']+' — '+r['verdict']+' ('+r['solver_status']+')',
  'Ολοήμερη απουσία: '+', '.join(names[t] for t in q.get('absent_teacher_ids',[])),
  'Ωριαία απουσία: '+', '.join(names[t]+' '+str(v) for t,v in q.get('absent_teacher_periods',{}).items()),
  'Απόντα τμήματα: '+', '.join(names[s] for s in q.get('absent_section_ids',[])),
  'Κλειστές αίθουσες: '+', '.join(names[s] for s in q.get('unavailable_room_ids',[]))]
 if r['status']=='ok':
  a=r['audit'];lines += [f"Μαθήματα: {a['lessons']} · Ακυρώσεις: {a['cancelled']} · Αναπληρώσεις: {a['replacements']} · Κενές περίοδοι ομάδων: {a['pupil_gap_periods']}"]
  lines += ['ΠΑΡΑΤΗΡΗΣΗ: '+v for v in r['logical_notes']]
  lines += ['ΜΕΤΑΚΙΝΗΣΗ ΝΩΡΙΤΕΡΑ: '+m['lesson']+f" · {m['original']}η → {m['new']}η" for m in r['early_moves']]
  lines += ['ΕΠΙΒΛΕΨΗ: '+g['message'] for g in r['waiting_pupils']]
  lines += ['ΑΠΟΧΩΡΗΣΗ: '+g['message'] for g in r['early_departure']]
  for early in r['full_section_early_departure']:lines.append(f"ΛΗΞΗ ΤΜΗΜΑΤΟΣ: {early['section']} · αρχικά {early['original_end']}η → {early['new_end']}η (0 = κανένα μάθημα)")
  for section,periods in r['section_timeline'].items():
   lines.append('ΤΜΗΜΑ '+section+':')
   for period,lessons in periods.items():lines.append(str(period)+'η: '+' | '.join(l['subject']+' · '+l['teacher']+(' + '+l['support'] if l['support'] else '')+' · '+l['group']+' · '+str(l['students'])+' μαθητές · '+str(l['room']) for l in lessons))
  for teacher,timeline in r['teacher_timeline'].items():lines.append(teacher+': '+' | '.join(str(e['period'])+'η '+e['lesson'] for e in timeline))
 else:lines += ['ΑΙΤΙΑ: '+e for e in r['errors']]
 lines += ['','-'*80,'']
(root/('Αναλυτικός έλεγχος όλων των σεναρίων'+suffix+'.txt')).write_text('\n'.join(lines))
print('Reviewed outputs:',len(all_reviews),'logical discrepancies:',[(r['id'],r['logical_discrepancies']) for r in all_reviews if r.get('logical_discrepancies')])
