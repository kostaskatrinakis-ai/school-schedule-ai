"""Collect a bounded set of public pages and their timetable documents."""
import time
from pathlib import Path
from urllib.parse import urlsplit

from src.codex_attachments import document_text
from src.services.school_website_fetch import download
from src.services.school_website_html import SchoolHTML

MAX_SOURCES = 12
MAX_CONTEXT = 180000
MAX_PDF_RENDER_BYTES = 10 * 1024 * 1024
IMAGE_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}


def _close_quietly(value):
    close = getattr(value, "close", None)
    if close is not None:
        try:
            close()
        except Exception:
            pass


def _render_pdf_pages(pdf_path, output_prefix, available_slots):
    if available_slots <= 0:
        raise ValueError("Το όριο είναι 8 εικόνες/σελίδες PDF. Δώσε μικρότερο αρχείο ή συγκεκριμένο τμήμα.")
    if pdf_path.stat().st_size > MAX_PDF_RENDER_BYTES:
        raise ValueError("Το PDF υπερβαίνει τα 10 MB για απόδοση σε εικόνες.")
    try:
        import pypdfium2 as pdfium
    except Exception as error:
        raise ValueError("Η απόδοση PDF στα Windows χρειάζεται το πακέτο pypdfium2.") from error
    try:
        from PIL import Image  # noqa: F401
    except Exception as error:
        raise ValueError("Η απόδοση PDF σε PNG χρειάζεται το πακέτο Pillow.") from error
    document = pdfium.PdfDocument(str(pdf_path))
    paths = []
    try:
        page_count = len(document)
        if page_count > available_slots:
            raise ValueError("Το όριο είναι 8 εικόνες/σελίδες PDF. Δώσε μικρότερο αρχείο ή συγκεκριμένο τμήμα.")
        for page_index in range(page_count):
            page = document[page_index]
            bitmap = None
            try:
                bitmap = page.render(scale=2)
                image = bitmap.to_pil()
                target = output_prefix.with_name(f"{output_prefix.name}-{page_index + 1}.png")
                image.save(target, format="PNG", optimize=True)
                paths.append(str(target))
            finally:
                _close_quietly(bitmap)
                _close_quietly(page)
    finally:
        _close_quietly(document)
    return paths


def collect_sources(urls, directory):
    if not isinstance(urls, list) or not 1 <= len(urls) <= 3:
        raise ValueError("Δώσε έναν έως τρεις συνδέσμους σχολείου ανά εισαγωγή.")
    queue = [(str(url), 0, "Σύνδεσμος χρήστη") for url in urls]
    seen, sources, images, notices = set(), [], [], []
    total_bytes, total_chars, start = 0, 0, time.monotonic()
    while queue and len(seen) < MAX_SOURCES and time.monotonic() - start < 150:
        url, depth, label = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            path, final_url, content_type = download(url, directory, len(seen))
            total_bytes += path.stat().st_size
            if total_bytes > 40 * 1024 * 1024:
                raise ValueError("Τα συνδεδεμένα αρχεία υπερβαίνουν συνολικά τα 40 MB.")
            prefix = path.read_bytes()[:32]
            suffix = urlsplit(final_url).path.lower()
            if content_type in IMAGE_TYPES or prefix.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")):
                extension = IMAGE_TYPES.get(content_type, ".png" if prefix.startswith(b"\x89PNG") else ".jpg")
                renamed = path.with_suffix(extension)
                path.rename(renamed)
                if len(images) >= 8:
                    raise ValueError("Το όριο είναι 8 εικόνες/σελίδες PDF. Δώσε τον σύνδεσμο συγκεκριμένου τμήματος.")
                images.append({"path": str(renamed)})
                text = f"Εικόνα {len(images)}: {label}. Διάβασε τον πίνακα στην αντίστοιχη εικόνα."
            elif prefix.startswith(b"%PDF") or content_type == "application/pdf" or suffix.endswith(".pdf"):
                renamed = path.with_suffix(".pdf")
                path.rename(renamed)
                output = directory / f"pdf-{len(seen)}"
                paths = _render_pdf_pages(renamed, output, 8 - len(images))
                first_image = len(images) + 1
                images.extend({"path": item} for item in paths)
                text = f"Σελίδες PDF στις εικόνες {first_image}–{len(images)}.\n" + document_text(str(renamed))
            elif suffix.endswith((".xlsx", ".docx")):
                renamed = path.with_suffix(Path(suffix).suffix)
                path.rename(renamed)
                text = document_text(str(renamed))
                if "[Document truncated" in text:
                    raise ValueError("Το έγγραφο είναι πολύ μεγάλο. Επίλεξε συγκεκριμένο τμήμα.")
            elif content_type in {"text/html", "application/xhtml+xml", "text/plain", ""}:
                raw = path.read_bytes()
                try:
                    html = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    html = raw.decode("windows-1253")
                parser = SchoolHTML(final_url)
                parser.feed(html)
                text, links = parser.result()
                if depth < 3:
                    # Embedded timetable files come before navigation links.
                    children = [(item["url"], depth + 1, item["label"]) for item in
                                sorted(links, key=lambda item: not item["embedded"])
                                if item["url"] not in seen and (depth < 2 or item["embedded"])]
                    queue = children + queue
            else:
                raise ValueError("Ο σύνδεσμος δεν περιέχει υποστηριζόμενη σελίδα, εικόνα, PDF, DOCX ή XLSX.")
            total_chars += len(text)
            if total_chars > MAX_CONTEXT:
                raise ValueError("Το περιεχόμενο είναι πολύ μεγάλο. Δώσε τον άμεσο σύνδεσμο ενός τμήματος.")
            sources.append({"url": final_url, "title": label or "Σχολική πηγή", "text": text})
        except Exception as error:
            if depth == 0:
                raise ValueError(str(error)) from error
            notices.append(f"Δεν αναγνώστηκε {url}: {error}")
    if queue:
        notices.append("Δεν διαβάστηκαν όλοι οι σύνδεσμοι λόγω ορίου. Μπορείς να εισαγάγεις ξεχωριστά συγκεκριμένο τμήμα/σελίδα.")
    if not sources:
        raise ValueError("Δεν βρέθηκε αναγνώσιμο περιεχόμενο στον σύνδεσμο.")
    return sources, images, notices
