from bs4 import BeautifulSoup
import pytest

from services.document_parser import download_url, extract_document, source_kind
from services.sdu_parser import allowed_url, canonical_url, parse_html, table_text


def test_html_preserves_table_context_and_hidden_admission_sections():
    html = '''<html><title>SDU</title><body><nav>Ignore me</nav><main>
    <h2>Поступление 2026–2027</h2><div class="elementor-tab-title">Документы</div>
    <div style="display:none"><table><tr><td>Документ</td><td>Грант</td><td>Платное</td></tr>
    <tr><td>Аттестат</td><td>Да</td><td>Да</td></tr></table>
    <p>Заявление необходимо подготовить до посещения приёмной комиссии.</p>
    <a href="https://drive.google.com/file/d/abc/view?usp=sharing">Баллы</a></div>
    <footer>Ignore footer</footer></main></body></html>'''
    docs, links = parse_html(html, "https://sdu.edu.kz/ru/admission/")
    assert len(docs) == 1
    assert "Документ: Аттестат; Грант: Да; Платное: Да" in docs[0]["text"]
    assert docs[0]["academic_years"] == ["2026-2027"]
    assert "Ignore" not in docs[0]["text"]
    assert links[0]["url"] == "https://drive.google.com/file/d/abc/view"


def test_merged_table_cells_keep_program_association():
    table = BeautifulSoup('<table><tr><th>Программа</th><th>Балл</th></tr><tr><td rowspan="2">CS</td><td>100</td></tr><tr><td>120</td></tr></table>', 'html.parser').table
    assert table_text(table).splitlines() == ["Программа: CS; Балл: 100", "Программа: CS; Балл: 120"]


@pytest.mark.parametrize("url", ["http://sdu.edu.kz/a", "https://sdu.edu.kz.evil.test/a", "https://localhost/a", "https://sdu.edu.kz@evil.test", "https://sdu.edu.kz:8000/a"])
def test_unapproved_fetch_urls_are_rejected(url):
    assert not allowed_url(url)


def test_drive_deduplicates_and_sheets_keep_gid():
    assert canonical_url("https://drive.google.com/file/d/test/view?usp=sharing") == canonical_url("https://drive.google.com/file/d/test/view")
    assert download_url("https://docs.google.com/spreadsheets/d/abc/edit?gid=123").endswith("format=csv&gid=123")
    assert source_kind("https://docs.google.com/forms/d/a/viewform") == "form"


def test_drive_login_page_never_becomes_knowledge():
    with pytest.raises(ValueError):
        extract_document(b"<html>Please sign in to Google</html>", "text/html", "https://drive.google.com/file/d/a/view", "Grant scores")
