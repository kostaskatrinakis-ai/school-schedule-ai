"""Separate external-school reference sheet for the lossless editable export."""
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill

from src.services.external_schedule_display import external_teacher_slots
from src.services.schedule_excel_style import text_cell


def append_external_reference(content, data, day_labels):
    slots = external_teacher_slots(data)
    if not slots:
        return content
    teachers = {teacher.id: teacher.name for teacher in data.teachers}
    book = load_workbook(BytesIO(content))
    sheet = book.create_sheet("Άλλα σχολεία")
    sheet.merge_cells("A1:G1")
    text_cell(sheet, 1, 1, "Άλλα σχολεία — πληροφοριακή προβολή", header=True, left=True)
    sheet.merge_cells("A2:G2")
    text_cell(sheet, 2, 1, "Οι παρακάτω ώρες δεν αποτελούν τοπικές αναθέσεις και δεν εισάγονται ως μαθήματα του σχολείου μας.", left=True)
    sheet.row_dimensions[2].height = 32
    for column, title in enumerate(["Εκπαιδευτικός", "Ημέρα", "Ώρα", "Σχολείο", "Μάθημα", "Τμήμα / ομάδα", "Είδος"], 1):
        text_cell(sheet, 4, column, title, header=True)
        sheet.column_dimensions[sheet.cell(4, column).column_letter].width = 28 if column != 3 else 9
    row = 5
    for (teacher, day, period), overlays in sorted(slots.items()):
        for overlay in overlays:
            values = [teachers.get(teacher, teacher), day_labels.get(day, day), period,
                      overlay['school'], overlay['subject'], overlay['section'],
                      'Διδασκαλία σε άλλο σχολείο' if overlay['external_kind'] == 'teaching' else 'Δέσμευση ημέρας']
            for column, value in enumerate(values, 1):
                cell = text_cell(sheet, row, column, value, left=True)
                cell.font = Font(name="Arial", size=10, italic=True, color="666666")
                cell.fill = PatternFill("solid", fgColor="EDEEF1")
            sheet.row_dimensions[row].height = 44
            row += 1
    sheet.freeze_panes = "A5"
    sheet.auto_filter.ref = f"A4:G{row-1}"
    sheet.print_title_rows = "1:4"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()
