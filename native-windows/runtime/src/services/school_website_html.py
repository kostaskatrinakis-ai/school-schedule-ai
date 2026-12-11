"""Readable source text with table cells, spans and source links kept together."""
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from src.services.photo_import_matching import normalized


class SchoolHTML(HTMLParser):
    def __init__(self, url):
        super().__init__(convert_charrefs=True)
        self.url, self.text, self.links = url, [], []
        self.skip = 0
        self.table = None
        self.row, self.cell = [], None
        self.anchor = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag in {"script", "style", "noscript", "svg"}:
            self.skip += 1
        if self.skip:
            return
        if tag == "a":
            self.anchor = [attrs.get("href", ""), [], False]
        if tag in {"iframe", "embed", "object"}:
            self.links.append((attrs.get("src", attrs.get("data", "")), attrs.get("title", "Ενσωματωμένο πρόγραμμα"), True))
        if tag == "img":
            source = attrs.get("data-src") or attrs.get("data-lazy-src") or attrs.get("src", "")
            # WordPress lazy loading often has a data: placeholder in src.
            if source.startswith("data:") and attrs.get("data-srcset"):
                source = attrs["data-srcset"].split(",")[-1].strip().split(" ")[0]
            try:
                large = int(attrs.get("width", 0)) >= 500 or int(attrs.get("height", 0)) >= 400
            except ValueError:
                large = False
            if large or re.search(r"πρόγραμμα|timetable|schedule|progr", attrs.get("alt", ""), re.I):
                if self.anchor and self.anchor[0]:
                    source = self.anchor[0]
                self.links.append((source, attrs.get("alt") or "Εικόνα προγράμματος", True))
        if tag == "table" and self.table is None:
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in {"td", "th"} and self.table is not None:
            self.cell = {"text": [], "rowspan": self._span(attrs.get("rowspan")), "colspan": self._span(attrs.get("colspan"))}
        if tag in {"p", "div", "h1", "h2", "h3", "br", "li"}:
            self.text.append("\n")
            if self.cell is not None:
                self.cell["text"].append(" / ")

    @staticmethod
    def _span(value):
        try:
            return max(1, min(int(value or 1), 40))
        except ValueError:
            return 1

    def handle_data(self, text):
        if self.skip:
            return
        if self.cell is not None:
            self.cell["text"].append(text)
        elif self.table is None:
            self.text.append(text)
        if self.anchor:
            self.anchor[1].append(text)

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"}:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag == "a" and self.anchor:
            self.links.append((self.anchor[0], " ".join(self.anchor[1]).strip(), False))
            self.anchor = None
        if tag in {"td", "th"} and self.cell is not None:
            self.row.append(self.cell)
            self.cell = None
        if tag == "tr" and self.table is not None:
            self.table.append(self.row)
            self.row = []
        if tag == "table" and self.table is not None:
            self.text.append("\n[ΠΙΝΑΚΑΣ]\n" + self._table_text() + "\n[/ΠΙΝΑΚΑΣ]\n")
            self.table, self.cell = None, None

    def _table_text(self):
        grid = {}
        for row_index, row in enumerate(self.table[:1000]):
            column = 0
            for cell in row[:100]:
                while (row_index, column) in grid:
                    column += 1
                value = " ".join("".join(cell["text"]).split())
                for dy in range(cell["rowspan"]):
                    for dx in range(cell["colspan"]):
                        grid[row_index + dy, column + dx] = value
                column += cell["colspan"]
        if not grid:
            return ""
        width = min(100, max(c for _, c in grid) + 1)
        return "\n".join(" | ".join(grid.get((r, c), "") for c in range(width))
                         for r in range(min(1000, max(r for r, _ in grid) + 1)))

    def result(self):
        text = re.sub(r"[ \t]+", " ", "".join(self.text))
        text = re.sub(r"\n\s*\n+", "\n", text).strip()
        links, seen = [], set()
        origin = urlsplit(self.url).netloc
        for target, label, embedded in self.links:
            url = urljoin(self.url, target).split("#")[0]
            if not target or urlsplit(url).scheme not in {"http", "https"} or url in seen or url == self.url:
                continue
            seen.add(url)
            path = urlsplit(url).path.lower()
            hint = normalized(label + " " + path)
            relevant = any(term in hint for term in ("ωρολογ", "orologio", "timetable", "schedule", "καθηγητεσ", "kathigites",
                                                     "προγραμμα μαθητ", "προγραμμα τμημ", "εκπαιδευτικο προσωπικο",
                                                     "διδακτικο προσωπικο", "συλλογοσ διδασκοντων", "εκπαιδευτικοι", "teachers", "faculty"))
            relevant |= bool(re.search(r"/(programma|programma-kathigiton)/?$", path))
            if embedded or (relevant and urlsplit(url).netloc == origin):
                links.append({"url": url, "label": label, "embedded": embedded})
        return text, links
