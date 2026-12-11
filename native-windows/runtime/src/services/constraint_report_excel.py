"""Readable constraint reports from the native UI's shared display formatter.

This command never opens school data or initializes StateManager. Its input is
an allowlisted display snapshot, not a school JSON document or editable import.
"""
from collections import Counter
from io import BytesIO
import json
import math
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.hyperlink import Hyperlink

FIELDS = ('title', 'target', 'description', 'source', 'status', 'strictness', 'weight')
HEADERS = ('Α/Α', 'Κανόνας', 'Αφορά', 'Περιγραφή όπως στο app', 'Προέλευση', 'Κατάσταση', 'Αυστηρότητα', 'Βάρος')
WIDTHS = (6, 32, 34, 78, 38, 27, 20, 10)
INK, ACCENT, PALE = '243247', '2563EB', 'EFF4FC'


def _text(value):
    if not isinstance(value, str) or len(value) > 32767:
        raise ValueError('Το κείμενο της αναφοράς δεν είναι έγκυρο.')
    return ILLEGAL_CHARACTERS_RE.sub('', value)


def _cell(sheet, row, column, value, *, header=False):
    cell = sheet.cell(row, column)
    cell.value = _text(str(value))
    cell.data_type = 's'  # Leading =,+,-,@ are display text, never Excel formulas.
    cell.font = Font(name='Arial', size=11, bold=header, color='FFFFFF' if header else INK)
    cell.alignment = Alignment(vertical='top', wrap_text=True)
    cell.fill = PatternFill('solid', fgColor=ACCENT if header else ('F6F8FC' if row % 2 else 'FFFFFF'))
    cell.border = Border(bottom=Side(style='hair', color='D8E1EE'))
    return cell


def _link(sheet, row, column, label, target, anchor):
    cell = _cell(sheet, row, column, label)
    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{target}'!{anchor}")
    cell.font = Font(name='Arial', size=11, bold=True, color=ACCENT, underline='single')


def _frame(sheet, columns, title):
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 85
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columns)
    cell = _cell(sheet, 1, 1, title, header=True)
    cell.font = Font(name='Arial', size=16, bold=True, color='FFFFFF')
    sheet.row_dimensions[1].height = 34
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.oddFooter.center.text = 'Σελίδα &P / &N'
    sheet.oddFooter.right.text = 'School Schedule AI'


def export_constraint_report(snapshot):
    if not isinstance(snapshot, dict) or set(snapshot) != {'school_name', 'scope', 'rows'}:
        raise ValueError('Η αναφορά χρειάζεται μόνο σχολείο, επιλογή προβολής και περιγραφές κανόνων.')
    school, scope = _text(snapshot['school_name']), _text(snapshot['scope'])
    rows = snapshot['rows']
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError('Μη έγκυρη λίστα κανόνων.')
    clean = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(FIELDS):
            raise ValueError('Κάθε κανόνας χρειάζεται μόνο τα επτά πεδία εμφάνισης, χωρίς IDs ή σημειώσεις.')
        clean.append({key: _text(row[key]) for key in FIELDS})
    book = Workbook()
    home = book.active
    home.title = 'Σύνοψη'
    report = book.create_sheet('Περιορισμοί')
    _frame(home, 6, f'Περιορισμοί σχολείου · {school}')
    for col in 'ABCDEF':
        home.column_dimensions[col].width = 23
    home.merge_cells('A3:F3')
    _cell(home, 3, 1, scope)
    home.row_dimensions[3].height = max(44, math.ceil(len(scope) / 115) * 17)
    home.merge_cells('A5:F5')
    _cell(home, 5, 1, 'Αποθηκευμένοι λειτουργικοί κανόνες με τις περιγραφές της εφαρμογής.\nΟι μη αποθηκευμένες αλλαγές φόρμας δεν περιλαμβάνονται.')
    home.row_dimensions[5].height = 38
    _cell(home, 7, 1, 'Σύνολο εγγραφών', header=True)
    _cell(home, 7, 2, str(len(clean)))
    _cell(home, 8, 1, 'Ενεργοί')
    _cell(home, 8, 2, str(sum(r['status'] == 'Ενεργός' for r in clean)))
    _cell(home, 9, 1, 'Ανενεργοί')
    _cell(home, 9, 2, str(sum(r['status'].startswith('Ανενεργός') for r in clean)))
    _cell(home, 10, 1, 'Υποχρεωτικοί')
    _cell(home, 10, 2, str(sum(r['strictness'] == 'Υποχρεωτικός' for r in clean)))
    _cell(home, 11, 1, 'Προτιμήσεις')
    _cell(home, 11, 2, str(sum(r['strictness'] == 'Προτίμηση' for r in clean)))
    _cell(home, 12, 1, 'Στοιχεία ρύθμισης')
    _cell(home, 12, 2, str(sum(r['strictness'] == 'Στοιχεία ρύθμισης' for r in clean)))
    _link(home, 13, 1, 'Άνοιγμα λίστας περιορισμών →', report.title, 'A4')
    home.merge_cells('A13:D13')
    _cell(home, 15, 1, 'Προέλευση', header=True)
    home.merge_cells('A15:D15')
    _cell(home, 15, 5, 'Εγγραφές', header=True)
    counts = Counter(r['source'] for r in clean)
    for number, (source, count) in enumerate(counts.items(), 16):
        first = next(i for i, row in enumerate(clean, 5) if row['source'] == source)
        _link(home, number, 1, source, report.title, f'A{first}')
        home.merge_cells(start_row=number, start_column=1, end_row=number, end_column=4)
        _cell(home, number, 5, str(count))
        home.row_dimensions[number].height = 30
    home.freeze_panes = 'A7'
    home.print_area = f'A1:F{max(16, 16+len(counts))}'

    _frame(report, 8, 'Περιορισμοί · ' + school)
    _link(report, 2, 1, '← Σύνοψη', home.title, 'A1')
    report.merge_cells('A2:B2')
    report.merge_cells('C2:H2')
    _cell(report, 2, 3, scope)
    report.row_dimensions[2].height = max(28, math.ceil(len(scope) / 175) * 17)
    for column, (header, width) in enumerate(zip(HEADERS, WIDTHS), 1):
        _cell(report, 4, column, header, header=True)
        report.column_dimensions[report.cell(4, column).column_letter].width = width
    report.row_dimensions[4].height = 30
    for number, row in enumerate(clean, 5):
        for column, value in enumerate([str(number-4)] + [row[key] for key in FIELDS], 1):
            _cell(report, number, column, value)
        lines = max(sum(max(1, math.ceil(len(line) / max(1, width-3))) for line in value.split('\n'))
                    for value, width in zip([str(number-4)] + [row[key] for key in FIELDS], WIDTHS))
        report.row_dimensions[number].height = max(38, 16 * lines + 12)
    if not clean:
        report.merge_cells('A5:H5')
        _cell(report, 5, 1, 'Δεν υπάρχουν κανόνες στην επιλεγμένη προβολή.')
    report.auto_filter.ref = f'A4:H{max(4, 4+len(clean))}'
    report.freeze_panes = 'D5'
    report.print_title_rows = '1:4'
    report.print_area = f'A1:H{max(5, 4+len(clean))}'
    book.active = 0
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def export_constraint_report_payload(payload):
    try:
        raw = json.loads(payload) if isinstance(payload, str) else dict(payload)
        if set(raw) != {'school_name', 'scope', 'rows', 'output_path'}:
            raise ValueError('Μη έγκυρα πεδία εξαγωγής περιγραφών.')
        output = Path(raw.pop('output_path')).expanduser()
        if output.suffix.lower() != '.xlsx':
            raise ValueError('Επίλεξε αρχείο Excel .xlsx.')
        content = export_constraint_report(raw)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(content)
        return {'status': 'ok', 'saved': False, 'output_path': str(output), 'row_count': len(raw['rows']),
                'applied': [f'Εξαγωγή {len(raw["rows"])} κανόνων με περιγραφές: {output.name}'], 'errors': []}
    except (ValueError, TypeError, KeyError, OSError) as exc:
        return {'status': 'error', 'saved': False, 'errors': [f'Αποτυχία εξαγωγής περιορισμών: {exc}']}
