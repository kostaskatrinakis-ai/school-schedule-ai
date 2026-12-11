"""First-sheet view selectors; every target is an internal, macro-free link."""
from src.services.schedule_excel_style import finish, frame, internal_link, text_cell


def _choice(sheet, row, column, label, detailed, compact):
    internal_link(sheet, row, column, label, detailed.title)
    internal_link(sheet, row, column+1, "Αναλυτική", detailed.title)
    internal_link(sheet, row, column+2, "Συνοπτική", compact.title)
    sheet.row_dimensions[row].height = 28


def build_home(book, data, report, week, sections, teachers, days, notes):
    sheet = book.worksheets[0]
    frame(sheet, data.school_name or "School Schedule AI", 6, freeze="A4")
    sheet.merge_cells("A2:F2")
    text_cell(sheet, 2, 1, "Επιλέξτε προβολή και τύπο προβολής όπως στο app.", left=True)
    sheet["A2"].hyperlink = None
    for column, width in [("A", 40), ("B", 17), ("C", 17),
                          ("D", 40), ("E", 17), ("F", 17)]:
        sheet.column_dimensions[column].width = width
    sheet.merge_cells("A4:F4")
    text_cell(sheet, 4, 1, "Προβολές Προγράμματος", header=True, left=True)
    sheet.merge_cells("A5:C5")
    internal_link(sheet, 5, 1, "Συνολικό Πρόγραμμα Εκπαιδευτικών", report.title)
    _choice(sheet, 6, 1, "Συνολικό Εβδομάδας", *week)
    internal_link(sheet, 7, 1, "Ανά Τμήμα", sheet.title, "A12")
    internal_link(sheet, 8, 1, "Ανά Καθηγητή", sheet.title, "D12")
    day_header = 16 + max(len(sections), len(teachers))
    internal_link(sheet, 9, 1, "Ανά Ημέρα", sheet.title, f"A{day_header}")
    if notes:
        internal_link(sheet, 10, 1, "Ελλείψεις στελέχωσης", notes.title)
    for column, label in [(1, "Ανά Τμήμα"), (4, "Ανά Καθηγητή")]:
        text_cell(sheet, 12, column, label, header=True, left=True)
        for offset, heading in enumerate(["Επιλογή", "Αναλυτική", "Συνοπτική"]):
            text_cell(sheet, 13, column+offset, heading, header=True, left=offset == 0)
    for column, targets in [(1, sections), (4, teachers)]:
        for row, (label, detailed, compact) in enumerate(targets, 14):
            _choice(sheet, row, column, label, detailed, compact)
    text_cell(sheet, day_header, 1, "Ανά Ημέρα", header=True, left=True)
    for offset, heading in enumerate(["Επιλογή Ημέρας", "Αναλυτική", "Συνοπτική"]):
        text_cell(sheet, day_header+1, 1+offset, heading, header=True)
    for row, (label, detailed, compact) in enumerate(days, day_header+2):
        _choice(sheet, row, 1, label, detailed, compact)
    finish(sheet, 6, day_header+len(days)+1)
    sheet.sheet_view.zoomScale = 85
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
