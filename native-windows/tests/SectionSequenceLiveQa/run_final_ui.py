"""Real installed Windows editor regression. Run only after isolated QA launch."""
import json
import sys
import time
from live_sequence_tools import EVIDENCE, EXTERNAL, guard, ui, dump, button, control_id, snapshot, wait_ready

sys.path.insert(0, str(EXTERNAL))
from live_utils import ui as modal_ui

ORIGINAL = 'CTR_C38D871695'
results = []


def record(case, state=None):
    results.append(dict(case=case, status='passed'))
    (EVIDENCE / 'final-live-results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print('PASS ' + case, flush=True)
    if state is not None:
        (EVIDENCE / ('final-' + str(len(results)).zfill(2) + '-uia.json')).write_text(json.dumps(state, ensure_ascii=False, indent=2))


def storage(label, ids):
    # Retrying read-only validation is safe after a Parallels transport failure.
    for attempt in range(3):
        try:
            return snapshot(label, ids, ORIGINAL)
        except RuntimeError as error:
            if 'PrlJob_GetResult' not in str(error) or attempt == 2:
                raise
            time.sleep(.3)


def edit():
    current = wait_ready()
    if any(item['Id'] == 'sequence-section' for item in current):
        return
    if not any(item['Type'] == 'Button' and item['Name'] == 'Επεξεργασία' for item in current):
        header = next(item for item in current if item['Type'] == 'Button' and item['Name'] == 'Μαθήματα στη σειρά · Α1')
        ui('toggle', header['Index'], header['Name'])
    button('Επεξεργασία')


def save():
    control_id('sequence-save', 'invoke')
    observed = wait_ready()
    status = [item['Name'] for item in observed if item['Id'] == 'sequence-save-status']
    if status:
        raise AssertionError('Save did not complete: ' + ' '.join(status))
    return observed


def discard():
    control_id('sequence-cancel', 'invoke')
    current = modal_ui(window='Μη αποθηκευμένες αλλαγές')
    proceed = next(item for item in current if item['Type'] == 'Button' and item['Name'] == 'Συνέχεια')
    modal_ui('invoke', proceed['Index'], proceed['Name'], window='Μη αποθηκευμένες αλλαγές')


guard()
current = ui()
if not any(item['Id'] == 'new-lesson-sequence' for item in current):
    button('Περιορισμοί')
record('Visible sequence card after final installed app restart', dump('final-constraints'))
storage('final-restart', ['R1', 'R2', 'R3'])
record('Previously created three-subject rule retained after update with matching JSON and SQLite')
edit()
control_id('sequence-remove-2', 'invoke')
control_id('sequence-up-2', 'invoke')
preview = dump('final-two-preview')
assert any(item['Id'] == 'sequence-preview' and '1η ώρα: Οικιακή Οικονομία → 2η ώρα: Γαλλικά' in item['Name'] for item in preview)
record('Remove middle subject and move last subject first updates actual preview', preview)
observed = save()
storage('final-two-edited', ['R3', 'R1'])
record('Edit persists two ordered subjects while retaining the original ID; JSON and SQLite agree', observed)
edit()
observed = save()
storage('final-repeat-edit', ['R3', 'R1'])
record('Unchanged repeated save retains one rule and its ID', observed)
control_id('new-lesson-sequence', 'invoke')
for identifier, value in [('sequence-section', 'Α1'), ('sequence-subject-1', 'Οικιακή Οικονομία'),
                          ('sequence-subject-2', 'Γαλλικά'), ('sequence-day', 'Τρίτη'), ('sequence-start', '1η ώρα')]:
    control_id(identifier, 'choose', value)
control_id('sequence-save', 'invoke')
observed = wait_ready()
assert any(item['Id'] == 'sequence-save-status' and 'έχει ήδη αποθηκευτεί' in item['Name'] for item in observed)
storage('final-duplicate-rejected', ['R3', 'R1'])
record('Duplicate creation rejected with readable inline explanation and no second JSON or SQLite record', observed)
discard()
edit()
control_id('sequence-subject-1', 'choose', 'Γαλλικά')
control_id('sequence-subject-2', 'choose', 'Τεχνολογία')
control_id('sequence-add', 'invoke')
control_id('sequence-subject-3', 'choose', 'Οικιακή Οικονομία')
observed = save()
storage('final-three-restored', ['R1', 'R2', 'R3'])
record('Add a third subject back, save with same identity and retain Tuesday first period', observed)
edit()
dump('final-three-preview')
print('FINAL WINDOWS SEQUENCE LIVE QA COMPLETE; clean three-subject editor left open.', flush=True)
