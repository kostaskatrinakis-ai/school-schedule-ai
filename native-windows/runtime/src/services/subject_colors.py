"""Versioned, local-only subject identities shared with the native UI and PDF.

The mapping is persisted as a checked-in resource and keyed by the subject's
persisted ID. Custom colors are reproducible, so export never changes school
JSON/SQLite or user preferences. Keep the native catalog byte-identical.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import unicodedata

_CATALOG = json.loads(Path(__file__).with_name("subject_colors_v1.json").read_text(encoding="utf-8"))
if (_CATALOG["version"] != 1 or _CATALOG["algorithm"] != "fnv1a64-splitmix-hsl-v1"
        or len(_CATALOG["slots"]) != 64 or len(_CATALOG["symbols"]) != 8):
    raise ValueError("Invalid versioned subject palette")

RGB = tuple[int, int, int]
WHITE: RGB = (255, 255, 255)
BLACK: RGB = (0, 0, 0)


def _rgb(hex_value: str) -> RGB:
    return tuple(int(hex_value[index:index + 2], 16) for index in (0, 2, 4))


def hex_color(rgb: RGB) -> str:
    return "".join(f"{component:02X}" for component in rgb)


def _mix(first: RGB, second: RGB, amount: float) -> RGB:
    return tuple(int(a * (1 - amount) + b * amount + .5) for a, b in zip(first, second))


def luminance(rgb: RGB) -> float:
    def linear(component):
        value = component / 255
        return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
    return sum(weight * linear(component) for weight, component in zip((.2126, .7152, .0722), rgb))


def contrast(first: RGB, second: RGB) -> float:
    a, b = luminance(first), luminance(second)
    return (max(a, b) + .05) / (min(a, b) + .05)


def _adjust(base: RGB, surface: RGB, target: RGB, minimum: float) -> RGB:
    for step in range(101):
        candidate = _mix(base, target, step / 100)
        if contrast(candidate, surface) >= minimum:
            return candidate
    return target


def stable_hash(key: str) -> int:
    value = 14695981039346656037
    for byte in key.encode("utf-8"):
        value = ((value ^ byte) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return value


def _cue(value: int) -> str:
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    chars = []
    for _ in range(5):
        chars.append(alphabet[value % len(alphabet)])
        value //= len(alphabet)
    return "".join(reversed(chars))


def _generated_color(value: int) -> RGB:
    value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    value ^= value >> 31
    hue = ((value >> 24) & 0xFFFFFF) / 16777216
    saturation = .50 + .35 * ((value >> 48) & 255) / 255
    lightness = .35 + .30 * ((value >> 56) & 255) / 255
    chroma = (1 - abs(2 * lightness - 1)) * saturation
    position = hue * 6
    x = chroma * (1 - abs(position % 2 - 1))
    triples = [(chroma, x, 0), (x, chroma, 0), (0, chroma, x),
               (0, x, chroma), (x, 0, chroma), (chroma, 0, x)]
    offset = lightness - chroma / 2
    return tuple(int((component + offset) * 255 + .5) for component in triples[min(int(position), 5)])


@dataclass(frozen=True)
class SubjectAppearance:
    accent: RGB
    surface: RGB
    foreground: RGB


@dataclass(frozen=True)
class SubjectStyle:
    identity: str
    base: RGB
    cue: str
    symbol_name: str
    glyph: str
    symbol_index: int

    def colors(self, *, dark=False, increased_contrast=False) -> SubjectAppearance:
        surface = _mix(self.base, _rgb("131A24"), .64) if dark else _mix(self.base, WHITE, .72)
        foreground = _rgb("F8FAFD" if dark else "182230")
        surface = _adjust(surface, foreground, BLACK if dark else WHITE, 7)
        accent = _adjust(self.base, surface, WHITE if dark else BLACK, 7 if increased_contrast else 4.5)
        return SubjectAppearance(accent, surface, foreground)


def subject_style(subject_id: str, subject_name: str = "") -> SubjectStyle:
    subject_id = unicodedata.normalize("NFC", subject_id.strip())
    key = subject_id or "name:" + unicodedata.normalize("NFC", subject_name.strip()).lower()
    value = stable_hash(key)
    fixed = _CATALOG["subjects"].get(subject_id.upper())
    base = _rgb(_CATALOG["slots"][fixed["slot"]]) if fixed else _generated_color(value)
    symbol_index = fixed["slot"] % 8 if fixed else (value >> 8) % 8
    symbol = _CATALOG["symbols"][symbol_index]
    return SubjectStyle(key, base, fixed["cue"] if fixed else _cue(value),
                        symbol["name"], symbol["glyph"], symbol_index)


def workbook_subject_cell(cell, lessons):
    """Keep accepted lesson text and ordering; add color and a non-color edge.

    Each full label + symbol/code remains in the comment. A visible legend in
    the first sheet makes these identities usable in print and greyscale.
    """
    from openpyxl.styles import Border, PatternFill, Side
    from openpyxl.comments import Comment
    from copy import copy
    subjects = {lesson["subject_id"]: lesson["subject"] for lesson in lessons}
    styles = [(name, subject_style(identifier, name)) for identifier, name in sorted(subjects.items())]
    if not styles:
        return
    primary = styles[0][1]
    colors = primary.colors()
    cell.fill = PatternFill("solid", fgColor=hex_color(colors.surface))
    font = copy(cell.font)
    font.color = hex_color(colors.foreground)
    cell.font = font
    patterns = ("medium", "dashed", "dotted", "double", "dashDot", "dashDotDot", "thick", "mediumDashDot")
    edge = Side(style=patterns[primary.symbol_index], color=hex_color(colors.accent))
    cell.border = Border(left=edge, right=cell.border.right, top=cell.border.top, bottom=cell.border.bottom)
    legend = "\n".join(f"{style.glyph} · {name}" for name, style in styles)
    details = cell.comment.text if cell.comment else ""
    cell.comment = Comment(legend + ("\n\n" + details if details else ""), "School Schedule AI")


def workbook_legend(sheet, subjects):
    from openpyxl.styles import Font, PatternFill
    from src.services.schedule_excel_style import internal_link, text_cell
    row = sheet.max_row + 3
    internal_link(sheet, 11, 1, "Χρώματα μαθημάτων", sheet.title, f"A{row}")
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    text_cell(sheet, row, 1, "Χρώματα μαθημάτων · σύμβολο και όνομα", header=True, left=True)
    for subject in sorted(subjects, key=lambda item: (item.name, item.id)):
        row += 1
        style = subject_style(subject.id, subject.name)
        colors = style.colors()
        text_cell(sheet, row, 1, style.glyph, left=True)
        sheet.merge_cells(start_row=row, start_column=2, end_row=row, end_column=6)
        cell = text_cell(sheet, row, 2, subject.name, left=True)
        cell.fill = PatternFill("solid", fgColor=hex_color(colors.surface))
        cell.font = Font(name="Arial", size=10, bold=True, color=hex_color(colors.foreground))
        sheet.row_dimensions[row].height = 24
    sheet.print_area = f"A1:F{row}"
