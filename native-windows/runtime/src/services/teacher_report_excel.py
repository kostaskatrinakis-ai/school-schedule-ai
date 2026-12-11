"""Local, display-only teacher evidence export. No school data/state access."""
from io import BytesIO
import json
import math
from pathlib import Path
from unicodedata import normalize

from openpyxl import Workbook

from src.services.constraint_report_excel import _cell, _frame, _link, _text


TABLES = {'Σύνοψη': 2, 'Ημέρες': 6, 'Κανόνες': 8, 'Αναθέσεις': 7, 'Στελέχωση': 4, 'Στόχοι': 3, 'Τεκμηρίωση': 1}


def export_teacher_report(snapshot):
    if not isinstance(snapshot, dict) or set(snapshot) != {'school_name', 'teacher_name', 'source', 'tables'}:
        raise ValueError('Απαιτείται μόνο στιγμιότυπο εμφάνισης της αναφοράς εκπαιδευτικού.')
    school, teacher, source = (_text(snapshot[k]) for k in ['school_name', 'teacher_name', 'source'])
    tables = snapshot['tables']
    if not isinstance(tables, list) or len(tables) != len(TABLES):
        raise ValueError('Η αναφορά χρειάζεται τις επτά ενότητες εμφάνισης.')
    clean = []
    seen = set()
    total_rows = 0
    for table in tables:
        if not isinstance(table, dict) or set(table) != {'title', 'headers', 'rows'}:
            raise ValueError('Μη έγκυρη ενότητα αναφοράς.')
        title = normalize('NFC', _text(table['title']))
        if title not in TABLES or title in seen:
            raise ValueError('Μη έγκυρος τίτλος ενότητας.')
        seen.add(title)
        width = TABLES[title]
        headers, rows = table['headers'], table['rows']
        if not isinstance(headers, list) or len(headers) != width or not isinstance(rows, list):
            raise ValueError('Μη έγκυρες στήλες αναφοράς.')
        total_rows += len(rows)
        if total_rows > 20000:
            raise ValueError('Υπερβολικά μεγάλη αναφορά.')
        cleaned_rows = []
        for row in rows:
            if not isinstance(row, list) or len(row) != width:
                raise ValueError('Μη έγκυρη γραμμή αναφοράς.')
            cleaned_rows.append([_text(cell) for cell in row])
        clean.append(dict(title=title, headers=[_text(h) for h in headers], rows=cleaned_rows))
    book = Workbook()
    book.remove(book.active)
    for table in clean:
        sheet = book.create_sheet(table['title'])
        columns = len(table['headers'])
        _frame(sheet, max(columns, 2), f'{teacher} · {school} · {table["title"]}')
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(columns, 2))
        _cell(sheet, 2, 1, source)
        sheet.row_dimensions[2].height = 40
        for column, header in enumerate(table['headers'], 1):
            _cell(sheet, 4, column, header, header=True)
            widths = {'Ημέρες': [20, 24, 24, 24, 80, 22], 'Κανόνες': [34, 26, 54, 20, 10, 24, 68, 42]}.get(table['title'])
            sheet.column_dimensions[sheet.cell(4, column).column_letter].width = widths[column-1] if widths else (110 if columns == 1 else 42)
        for number, row in enumerate(table['rows'], 5):
            lines = 1
            for column, cell in enumerate(row, 1):
                _cell(sheet, number, column, cell)
                width = sheet.column_dimensions[sheet.cell(number, column).column_letter].width
                lines = max(lines, sum(max(1, math.ceil(len(part) / max(1, width-4))) for part in cell.split('\n')))
            sheet.row_dimensions[number].height = max(32, 16*lines+12)
        if not table['rows']:
            _cell(sheet, 5, 1, 'Δεν υπάρχουν εγγραφές σε αυτή την ενότητα.')
        sheet.freeze_panes = 'A5'
        sheet.auto_filter.ref = f'A4:{sheet.cell(4, columns).column_letter}{max(4, 4+len(table["rows"]))}'
        sheet.print_title_rows = '1:4'
        sheet.print_area = f'A1:{sheet.cell(4, max(columns, 2)).column_letter}{max(5, 4+len(table["rows"]))}'
    book.active = book.sheetnames.index('Σύνοψη')
    home = book['Σύνοψη']
    row = 6 + len(next(table['rows'] for table in clean if table['title'] == 'Σύνοψη'))
    for title in TABLES:
        if title == 'Σύνοψη':
            continue
        _link(home, row, 1, title + ' →', title, 'A4')
        home.row_dimensions[row].height = 30
        _link(book[title], 3, 1, '← Σύνοψη', 'Σύνοψη', 'A1')
        row += 1
    home.print_area = f'A1:B{row}'
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def export_teacher_report_payload(payload):
    try:
        raw = json.loads(payload) if isinstance(payload, str) else dict(payload)
        if set(raw) != {'school_name', 'teacher_name', 'source', 'tables', 'output_path'}:
            raise ValueError('Μη έγκυρα πεδία εξαγωγής αναφοράς εκπαιδευτικού.')
        output = Path(raw.pop('output_path')).expanduser()
        if output.suffix.lower() != '.xlsx':
            raise ValueError('Επίλεξε αρχείο Excel .xlsx.')
        content = export_teacher_report(raw)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(content)
        return dict(status='ok', saved=False, output_path=str(output),
                    applied=[f'Εξαγωγή αναλυτικής αναφοράς εκπαιδευτικού: {output.name}'], errors=[])
    except (ValueError, TypeError, KeyError, OSError):
        # Do not echo malformed snapshot content, paths or private payload fields.
        return dict(status='error', saved=False, errors=['Δεν ήταν δυνατή η εξαγωγή της αναφοράς εκπαιδευτικού.'])
