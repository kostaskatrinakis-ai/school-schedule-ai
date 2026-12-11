from copy import deepcopy
from io import BytesIO
from pathlib import Path
import json

import pytest
from openpyxl import load_workbook
from src.services.constraint_report_excel import export_constraint_report, export_constraint_report_payload
from src.services.timetable_agent_control import run_control_command


def snapshot(rows=1):
    row = dict(title='Μη διαθέσιμες ώρες', target='Ελένη · Α2', description='Παρασκευή · 7η. Αποφυγή διδασκαλίας.', source='Καταχωρισμένοι περιορισμοί', status='Ενεργός', strictness='Προτίμηση', weight='37%')
    return dict(school_name='Συνθετικό σχολείο', scope='Όλοι οι αποθηκευμένοι κανόνες', rows=[deepcopy(row) for _ in range(rows)])


def book(data):
    return load_workbook(BytesIO(export_constraint_report(data)))


def test_full_text_status_weight_and_internal_navigation_roundtrip():
    data=snapshot();data['rows'][0]['description']='Αρχή\n'+'Πλήρης περιγραφή με ελληνικά και ώρες. '*30
    before=deepcopy(data);w=book(data)
    assert w.sheetnames==['Σύνοψη','Περιορισμοί'] and w.active.title=='Σύνοψη'
    sheet=w['Περιορισμοί'];assert [sheet.cell(5,col).value for col in range(2,9)]==list(data['rows'][0].values())
    assert sheet.freeze_panes=='D5' and sheet.auto_filter.ref=='A4:H5'
    assert sheet.row_dimensions[5].height>100 and sheet['D5'].alignment.wrap_text
    links=0
    for sheet in w:
        for row in sheet:
            for c in row:
                assert c.data_type!='f'
                if c.hyperlink:
                    assert c.hyperlink.target is None
                    title,anchor=c.hyperlink.location.rsplit('!',1);target=w[title.strip("'")][anchor]
                    assert target.row<=w[title.strip("'")].max_row
                    links+=1
    assert links>=3 and data==before


@pytest.mark.parametrize('prefix',['=HYPERLINK("bad")','+1+2','-123','@SUM(A1:A2)'])
def test_untrusted_display_text_never_becomes_formula(prefix):
    data=snapshot();data['rows'][0]['target']=prefix
    w=book(data);assert w['Περιορισμοί']['C5'].value==prefix and w['Περιορισμοί']['C5'].data_type=='s'


def test_empty_and_filtered_scope_are_explicit():
    data=snapshot(0);data['scope']='Φιλτραρισμένοι καταχωρισμένοι κανόνες και όλοι οι κανόνες πηγών'
    w=book(data);assert w['Σύνοψη']['A3'].value==data['scope']
    assert 'Δεν υπάρχουν' in w['Περιορισμοί']['A5'].value


@pytest.mark.parametrize('field',['id','teacher_id','reason','application_password'])
def test_raw_identifiers_notes_and_credentials_are_rejected(field):
    data=snapshot();data['rows'][0][field]='PRIVATE_DATA'
    with pytest.raises(ValueError):export_constraint_report(data)


def test_control_export_never_loads_or_rewrites_school_data(tmp_path,monkeypatch):
    import src.services.timetable_agent_control as controller
    monkeypatch.setattr(controller,'StateManager',lambda *a,**k:pytest.fail('Report export must not initialize school storage'))
    output=tmp_path/'readable.xlsx';school=tmp_path/'school_data.json';school.write_bytes(b'INVALID_JSON_UNCHANGED')
    result=run_control_command('export-constraints-report',dict(snapshot(),output_path=str(output)))
    assert result['status']=='ok' and result['saved'] is False
    assert school.read_bytes()==b'INVALID_JSON_UNCHANGED' and not (tmp_path/'app_data.sqlite3').exists()
    assert load_workbook(output)['Περιορισμοί']['D5'].value==snapshot()['rows'][0]['description']


def test_invalid_payload_cannot_create_output(tmp_path):
    output=tmp_path/'invalid.xlsx';data=dict(snapshot(),output_path=str(output),school_json=dict(secret='PRIVATE'))
    result=export_constraint_report_payload(data);assert result['status']=='error' and not output.exists()
    assert 'PRIVATE' not in json.dumps(result)
