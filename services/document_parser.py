"""Public Drive files, Google Sheets/Docs, PDF and DOCX extraction."""
import csv
import io
import re
from urllib.parse import parse_qs, urlsplit

import pdfplumber
from bs4 import BeautifulSoup
from docx import Document

from services.sdu_parser import clean_text, document, parse_html


def source_kind(url):
    p = urlsplit(url)
    if p.hostname == "docs.google.com":
        if "/forms/" in p.path:
            return "form"
        if "/spreadsheets/d/" in p.path:
            return "sheet"
        if "/document/d/" in p.path:
            return "google_doc"
    if p.hostname == "drive.google.com":
        return "folder" if "/folders/" in p.path else "drive_file"
    return "web"


def download_url(url):
    kind = source_kind(url)
    if kind == "drive_file":
        match = re.search(r"/d/([\w-]+)", url)
        file_id = match[1] if match else parse_qs(urlsplit(url).query).get("id", [""])[0]
        if not file_id:
            raise ValueError("Drive file ID is missing")
        return f"https://drive.usercontent.google.com/download?id={file_id}&export=download"
    if kind in {"sheet", "google_doc"}:
        file_id = re.search(r"/d/([\w-]+)", url)[1]
        if kind == "sheet":
            gid = parse_qs(urlsplit(url).query).get("gid", ["0"])[0]
            if not gid.isdigit():
                raise ValueError("Invalid sheet ID")
            return f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=csv&gid={gid}"
        return f"https://docs.google.com/document/d/{file_id}/export?format=txt"
    return url


def extract_document(data, content_type, url, title):
    issues, docs = [], []
    if data.startswith(b"%PDF"):
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > 150:
                raise ValueError("PDF exceeds 150 pages")
            for number, page in enumerate(pdf.pages, 1):
                text = page.extract_text(layout=False) or ""
                if len(text.strip()) < 40:
                    issues.append({"url": url, "status": "needs_ocr", "detail": f"Page {number}: no reliable text layer"})
                    continue
                tables = page.extract_tables()
                # A text layer can silently drop glyphs (e.g. 120 becomes 12).
                # Admission tables must be read visually, even when text exists.
                if tables:
                    issues.append({"url": url, "status": "needs_ocr", "detail": f"Page {number}: table requires visual extraction"})
                    continue
                docs.append(document(url, f"{title} — страница {number}", text, f"page-{number}"))
    elif source_kind(url) == "sheet" and "html" not in content_type:
        rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
        # Keep all rows, including introductory titles and merged-cell blanks.
        text = "\n".join(" | ".join(row) for row in rows)
        docs.append(document(url, title, text))
    elif source_kind(url) == "google_doc" and "html" not in content_type:
        docs.append(document(url, title, data.decode("utf-8-sig")))
    elif "wordprocessingml" in content_type or urlsplit(url).path.lower().endswith(".docx"):
        doc = Document(io.BytesIO(data))
        text = "\n\n".join(p.text for p in doc.paragraphs)
        for table in doc.tables:
            text += "\n\n" + "\n".join(" | ".join(cell.text for cell in row.cells) for row in table.rows)
        docs.append(document(url, title, text))
    elif "html" in content_type and source_kind(url) == "web":
        docs, _ = parse_html(data, url)
    else:
        # Never index login, permission, or virus-confirmation HTML as a document.
        raise ValueError("Unsupported file or access/download page instead of document")
    return [d for d in docs if len(d["text"].strip()) >= 40], issues


def folder_links(data):
    """Discover public file links; never treat the Drive folder UI as knowledge."""
    soup = BeautifulSoup(data, "html.parser")
    found = {}
    for element in soup.select("[data-id]"):
        file_id = element.get("data-id", "")
        if re.fullmatch(r"[\w-]{20,}", file_id):
            title = element.get("aria-label") or element.get_text(" ", strip=True)
            found[file_id] = title[:180] or "Документ SDU"
    for a in soup.select('a[href*="/file/d/"]'):
        match = re.search(r"/file/d/([\w-]+)", a["href"])
        if match:
            found[match[1]] = a.get_text(" ", strip=True) or "Документ SDU"
    return [{"url": f"https://drive.google.com/file/d/{key}/view", "title": title} for key, title in found.items()]
