from io import BytesIO
import json
from unicodedata import normalize

from openpyxl import load_workbook

from src.services.teacher_report_excel import TABLES, export_teacher_report, export_teacher_report_payload
from src.services.timetable_agent_control import run_control_command


def snapshot():
    return dict(school_name='Συνθετικό σχολείο', teacher_name='Ελένη', source='Επιλεγμένο εβδομαδιαίο πρόγραμμα',
                tables=[dict(title=title, headers=[f'Στήλη {i+1}' for i in range(columns)],
                             rows=[[f'Τιμή {i+1}' for i in range(columns)]]) for title, columns in TABLES.items()])


def test_seven_readable_sections_internal_navigation_and_literal_formula_like_text():
    raw = snapshot()
    raw['tables'][1]['rows'][0][4] = '=HYPERLINK("https://example.invalid","x")\n+SUM(1,2)\n@PRIVATE'
    content = export_teacher_report(raw)
    book = load_workbook(BytesIO(content))
    assert book.active.title == 'Σύνοψη' and book.sheetnames == list(TABLES)
    assert book['Ημέρες']['E5'].value == raw['tables'][1]['rows'][0][4]
    assert book['Ημέρες']['E5'].data_type == 's'
    assert book['Ημέρες'].row_dimensions[5].height >= 60
    assert all(sheet.freeze_panes == 'A5' and sheet.print_title_rows == '$1:$4' for sheet in book)
    assert any(cell.hyperlink and cell.hyperlink.location == "'Ημέρες'!A4" for row in book['Σύνοψη'] for cell in row)
    assert all(cell.hyperlink is None or cell.hyperlink.target is None for sheet in book for row in sheet for cell in row)
    assert not any(cell.data_type == 'f' or cell.comment for sheet in book for row in sheet for cell in row)


def test_greek_section_titles_accept_composed_and_decomposed_unicode():
    raw = snapshot()
    for table in raw['tables']:
        table['title'] = normalize('NFD', table['title'])
    assert load_workbook(BytesIO(export_teacher_report(raw))).sheetnames == list(TABLES)


def test_export_command_never_initializes_school_state(monkeypatch, tmp_path):
    import src.services.timetable_agent_control as control
    def forbidden(*args, **kwargs): raise AssertionError('StateManager must not be opened by a display-only export')
    monkeypatch.setattr(control, 'StateManager', forbidden)
    school = tmp_path/'school_data.json'; school.write_text('UNCHANGED_SENTINEL')
    payload = dict(snapshot(), output_path=str(tmp_path/'teacher.xlsx'))
    result = run_control_command('export-teacher-report', json.dumps(payload, ensure_ascii=False))
    assert result['status'] == 'ok' and result['saved'] is False
    assert school.read_text() == 'UNCHANGED_SENTINEL' and not (tmp_path/'app_data.sqlite3').exists()
    assert (tmp_path/'teacher.xlsx').is_file()


def test_private_fields_invalid_shapes_and_wrong_extension_cannot_write(tmp_path):
    bad = dict(snapshot(), output_path=str(tmp_path/'bad.xlsx'), school_json={'secret':'PRIVATE_SETTINGS'})
    result = export_teacher_report_payload(bad)
    assert result['status'] == 'error' and 'PRIVATE_SETTINGS' not in json.dumps(result)
    assert not (tmp_path/'bad.xlsx').exists()
    for raw in [dict(snapshot(), output_path=str(tmp_path/'bad.json')),
                dict(snapshot(), tables=[{'title':'Private notes','headers':['note'],'rows':[['PRIVATE']]}], output_path=str(tmp_path/'bad.xlsx')),
                dict(snapshot(), tables='PRIVATE', output_path=str(tmp_path/'bad.xlsx'))]:
        assert export_teacher_report_payload(raw)['status'] == 'error'
    assert not (tmp_path/'bad.xlsx').exists() and not (tmp_path/'bad.json').exists()
