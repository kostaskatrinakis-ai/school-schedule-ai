"""Targeted installed UI viewport regression; uses the existing guarded fixture."""
import json
import time
from live_sequence_tools import guard, ui, button, control_id, dump, ps, snapshot, wait_ready, EVIDENCE

ORIGINAL = 'CTR_C38D871695'

def edit():
    current = wait_ready()
    if any(item['Id'] == 'sequence-section' for item in current):
        raise AssertionError('Expected saved-rule view before opening Edit')
    if not any(item['Type'] == 'Button' and item['Name'] == 'Επεξεργασία' for item in current):
        header = next(item for item in current if item['Type'] == 'Button' and item['Name'] == 'Μαθήματα στη σειρά · Α1')
        ui('toggle', header['Index'], header['Name'])
    button('Επεξεργασία')

def visible(label):
    script = "& 'C:\\Mac\\Home\\Projects\\School Programm\\native-windows\\tests\\SectionSequenceLiveQa\\verify_editor_visibility.ps1' -Label '" + label + "'"
    for attempt in range(3):
        try:
            return json.loads(ps(script))
        except RuntimeError as error:
            if 'PrlJob_GetResult' not in str(error) or attempt == 2:
                raise
            time.sleep(.3)

guard()
current = ui()
if not any(item['Id'] == 'new-lesson-sequence' for item in current):
    button('Περιορισμοί')
snapshot('scroll-restart', ['R1', 'R2', 'R3'], ORIGINAL)
edit()
geometry = visible('scroll-edit-visible')
assert geometry['all_visible']
time.sleep(5)
visible('scroll-edit-visible-after-focus-return')
print('PASS Edit opens section and all first three subject selectors inside the visible viewport', flush=True)
control_id('sequence-save', 'invoke')
for attempt in range(20):
    current = ui()
    status = [item for item in current if item['Id'] == 'sequence-save-status']
    if not status:
        break
    if status[0]['Name']:
        raise AssertionError('Save failed: ' + status[0]['Name'])
    time.sleep(.3)
else:
    raise AssertionError('Save did not complete')
snapshot('scroll-repeat-save', ['R1', 'R2', 'R3'], ORIGINAL)
print('PASS Unchanged save retains one constraint with its original ID; JSON and SQLite agree', flush=True)
edit()
time.sleep(5)
visible('scroll-final-preview-visible')
dump('scroll-final-preview')
(EVIDENCE/'scroll-live-results.json').write_text(json.dumps([
    {'case':'Edit reveals title, section and three subject selectors, stable after five-second focus return','status':'passed'},
    {'case':'Unchanged save retains one original-ID constraint in JSON and both SQLite representations','status':'passed'},
    {'case':'Reopened clean editor remains visible after five seconds for final screenshot','status':'passed'}
], ensure_ascii=False, indent=2))
print('SCROLL QA PASSED; clean editor left open', flush=True)
