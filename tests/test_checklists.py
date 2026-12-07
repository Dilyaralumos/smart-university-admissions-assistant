from types import SimpleNamespace
from unittest.mock import MagicMock

from services.checklists import answer_checklist, build_checklist
from services.document_parser import extract_document


def test_school_paid_checklist_preserves_conditional_and_fee_rows():
    labels = ["Аттестат с приложением", "Сертификат ЕНТ", "Медицинская справка формы №075", "Флюорография",
              "Квитанция об оплате студенческого взноса", "Результат педагогического экзамена (для педагогических программ)",
              "Протокол собеседования (после колледжа на платное)"]
    text = "\n".join(f"Документ: {label}; Зачисление на платное обучение: ✓" for label in labels)
    doc = {"url": "https://sdu.edu.kz/ru/admission/", "title": "SDU — Процесс поступления", "text": text}
    active = {"admission_checklist": build_checklist([doc]), "updated_at": "2026-10-19"}
    result = answer_checklist("Какие документы нужны после школы на платное обучение?", active)
    for label in labels[:-1]:
        assert label in result["answer"]
    assert "Протокол" not in result["answer"]
    assert answer_checklist("Какие документы нужны после колледжа?", active) is None
    assert answer_checklist("Какие документы нужны после школы?", active) is None
    assert answer_checklist("Какие документы нужны после школы на платное в 2035 году?", active) is None


def test_pdf_table_never_publishes_unverified_numeric_text(monkeypatch):
    page = SimpleNamespace(extract_text=lambda **kwargs: "Поврежденная таблица: Программная инженерия EN 12 " * 3,
                           extract_tables=lambda: [[['Программа', 'Балл'], ['CS', '12']]])
    pdf = MagicMock()
    pdf.__enter__.return_value = SimpleNamespace(pages=[page])
    monkeypatch.setattr("services.document_parser.pdfplumber.open", lambda _: pdf)
    docs, issues = extract_document(b"%PDF-test", "application/pdf", "https://drive.google.com/file/d/test/view", "Scores")
    assert docs == []
    assert issues[0]["status"] == "needs_ocr"
