"""Fetch only approved public sources and preserve headings/table context."""
import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

ADMISSION_URL = "https://sdu.edu.kz/ru/admission/"
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024


def allowed_url(url):
    try:
        p = urlsplit(url)
        host = (p.hostname or "").lower()
        return (p.scheme == "https" and not p.username and not p.password
                and p.port in (None, 443) and (
                    host == "sdu.edu.kz" or host.endswith(".sdu.edu.kz")
                    or host in {"drive.google.com", "docs.google.com", "drive.usercontent.google.com"}
                    or host.endswith(".googleusercontent.com")))
    except ValueError:
        return False


def canonical_url(url):
    p = urlsplit(url)
    query = parse_qs(p.query)
    # A Drive file shared with different tracking parameters is one source.
    match = re.search(r"/file/d/([\w-]+)", p.path)
    if p.hostname == "drive.google.com" and match:
        return f"https://drive.google.com/file/d/{match[1]}/view"
    keep = {k: query[k][0] for k in ("id", "gid") if k in query}
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(keep), ""))


class Fetcher:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "SDUAdmissionAssistant/1.0 (public admission information)"

    def get(self, url):
        for _ in range(6):
            if not allowed_url(url):
                raise ValueError("Source or redirect is outside approved domains")
            with self.session.get(url, timeout=(10, 35), stream=True, allow_redirects=False) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.headers.get("Location", ""))
                    continue
                response.raise_for_status()
                chunks, size = [], 0
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if size > MAX_DOWNLOAD_BYTES:
                        raise ValueError("Document exceeds 20 MB")
                    chunks.append(chunk)
                return b"".join(chunks), response.headers.get("Content-Type", ""), url
        raise ValueError("Too many redirects")


def clean_text(text):
    return re.sub(r"\s+", " ", text).strip()


def table_text(table):
    """Expand merged HTML cells and repeat column names for every data row."""
    grid, spans = [], {}
    for row in table.find_all("tr"):
        values, column = [], 0
        cells = iter(row.find_all(["td", "th"], recursive=False))
        while True:
            if column in spans:
                value, remaining = spans[column]
                values.append(value)
                if remaining > 1:
                    spans[column] = (value, remaining - 1)
                else:
                    del spans[column]
                column += 1
                continue
            cell = next(cells, None)
            if cell is None:
                break
            value = clean_text(cell.get_text(" ", strip=True))
            width = min(int(cell.get("colspan", 1)), 100)
            height = min(int(cell.get("rowspan", 1)), 100)
            for _ in range(width):
                values.append(value)
                if height > 1:
                    spans[column] = (value, height - 1)
                column += 1
        if any(values):
            grid.append(values)
    if not grid:
        return ""
    headers = [v or f"Колонка {i + 1}" for i, v in enumerate(grid[0])]
    return "\n".join("; ".join(f"{headers[i] if i < len(headers) else 'Значение'}: {value}"
                              for i, value in enumerate(row)) for row in grid[1:]) or " | ".join(headers)


def document(url, title, text, suffix="", fetched_at=None):
    identity = canonical_url(url) + "#" + suffix
    years = sorted(set(re.findall(r"\b(20\d{2})\s*[–—-]\s*(20\d{2})\b", title + " " + text)))
    return {
        "id": hashlib.sha256(identity.encode()).hexdigest()[:24],
        "url": canonical_url(url), "title": title, "text": text,
        "academic_years": [f"{a}-{b}" for a, b in years],
        "fetched_at": fetched_at or datetime.now(timezone.utc).isoformat(),
        "sha256": hashlib.sha256((title + "\n" + text).encode()).hexdigest(),
    }


def parse_html(html, url):
    soup = BeautifulSoup(html, "html.parser")
    title = clean_text(soup.title.get_text()) if soup.title else "SDU University"
    main = soup.select_one("main") or soup.select_one("article") or soup.body or soup
    for unwanted in main.select("script,style,nav,header,footer,form,aside,noscript"):
        unwanted.decompose()
    links, seen = [], set()
    for a in main.select("a[href]"):
        href = urljoin(url, a["href"])
        if not a["href"] or a["href"].startswith("#") or not allowed_url(href):
            continue
        href = canonical_url(href)
        if href not in seen and href != canonical_url(url):
            seen.add(href)
            links.append({"url": href, "title": clean_text(a.get_text(" ", strip=True))})
    sections, lines, headings = [], [], {}

    def flush():
        text = "\n\n".join(lines).strip()
        if len(text) >= 50:
            section_title = " — ".join([title, *headings.values()])
            sections.append(document(url, section_title, text, section_title))
        lines.clear()

    tags = main.select("h1,h2,h3,h4,.elementor-tab-title,p,li,table")
    for tag in tags:
        if tag.find_parent(["table", "li"]) is not None:
            continue
        is_heading = tag.name in {"h1", "h2", "h3", "h4"} or "elementor-tab-title" in tag.get("class", [])
        value = table_text(tag) if tag.name == "table" else clean_text(tag.get_text(" ", strip=True))
        if not value:
            continue
        if is_heading:
            flush()
            level = int(tag.name[1]) if tag.name.startswith("h") else 3
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = value
        elif not lines or lines[-1] != value:
            lines.append(value)
    flush()
    return sections, links
