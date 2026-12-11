"""Shared workbook layout, literal text and internal navigation."""
import re
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.pagebreak import Break
from openpyxl.utils import get_column_letter

BLUE = "3478F6"
INK = "303238"
GREY = "F1F2F4"
LINE = "D5D7DB"


def text_cell(sheet, row, column, value="", *, header=False, left=False):
    cell = sheet.cell(row, column, str(value or ""))
    cell.data_type = "s"  # Names are text, including names starting with '='.
    cell.font = Font(name="Arial", size=10, bold=header, color=INK)
    cell.alignment = Alignment(horizontal="left" if left else "center",
                               vertical="center", wrap_text=True)
    cell.fill = PatternFill("solid", fgColor=GREY if header else "FFFFFF")
    cell.border = Border(*(Side(style="thin", color=LINE) for _ in range(4)))
    return cell


def internal_link(sheet, row, column, label, target, anchor="A1"):
    cell = text_cell(sheet, row, column, label, left=True)
    cell.hyperlink = Hyperlink(ref=cell.coordinate,
                              location=f"'{target.replace(chr(39), chr(39)*2)}'!{anchor}",
                              display=label)
    cell.font = Font(name="Arial", size=11, color=BLUE, underline="single")
    return cell


def unique_sheet(book, label):
    name = re.sub(r"[\\/*?:\[\]\x00-\x1f]", " ", label).strip(" '") or "Προβολή"
    base = name[:31]
    name = base
    count = 2
    used = {s.casefold() for s in book.sheetnames}
    while name.casefold() in used:
        suffix = f" ({count})"
        name = base[:31-len(suffix)] + suffix
        count += 1
    return book.create_sheet(name)


def frame(sheet, title, columns, *, home="Προβολές", freeze="B5", header_rows="4:4"):
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 85
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columns)
    title_cell = text_cell(sheet, 1, 1, title, header=True)
    title_cell.font = Font(name="Arial", size=14, bold=True, color=INK)
    sheet.row_dimensions[1].height = 30
    internal_link(sheet, 2, 1, "← Προβολές", home)
    sheet.row_dimensions[2].height = 24
    sheet.freeze_panes = freeze
    sheet.print_options.horizontalCentered = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.print_title_rows = header_rows
    sheet.oddFooter.center.text = "Σελίδα &P / &N"
    sheet.oddFooter.right.text = "School Schedule AI"
    for col in range(1, columns+1):
        sheet.column_dimensions[get_column_letter(col)].width = 19


def finish(sheet, columns, rows):
    sheet.print_area = f"A1:{get_column_letter(columns)}{max(rows, 4)}"


def day_break(sheet, row):
    if row > 5:
        sheet.row_breaks.append(Break(id=row-1))
