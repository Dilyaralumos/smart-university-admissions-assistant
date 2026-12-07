"""Preserve every applicable row of SDU's document checklist without summarizing."""
import re


def build_checklist(documents):
    for doc in documents:
        if doc["url"] == "https://sdu.edu.kz/ru/admission/" and doc["title"].endswith("Процесс поступления"):
            rows = []
            for line in doc["text"].splitlines():
                if line.startswith("Документ:"):
                    fields = dict(part.split(":", 1) for part in line.split("; ") if ":" in part)
                    rows.append({key.strip(): value.strip() for key, value in fields.items()})
            notes = [p for p in doc["text"].split("\n\n") if p.startswith(("Требуется документ", "Заявка на платформе", "ВАЖНО:"))]
            return {"rows": rows, "notes": notes, "title": doc["title"], "url": doc["url"]}
    return None


def answer_checklist(message, active):
    q = message.lower()
    checklist = active.get("admission_checklist")
    # Only an unambiguous school-leaver checklist; other intents use retrieval.
    if (not checklist or "документ" not in q or re.search(r"\b20\d{2}\b", q)
            or not re.search(r"после школы|после 11|выпускник.{0,8}школ", q)):
        return None
    if re.search(r"платн", q) and "грант" not in q:
        column = "Зачисление на платное обучение"
        category = "на платное обучение"
    elif "грант" in q and "конкурс" in q:
        column = "Подача документов на конкурс грантов"
        category = "для участия в конкурсе грантов"
    elif "грант" in q and re.search(r"обладател|получил|зачислен", q):
        column = "Зачисление обладателей государственного гранта"
        category = "для зачисления с государственным грантом"
    else:
        return None
    items = [row["Документ"].replace(" . ", ".").replace("**", "").replace("*", "")
             for row in checklist["rows"] if row.get(column) == "✓" and "после колледжа" not in row["Документ"].lower()]
    if not items:
        return None
    answer = f"В официальной таблице SDU для поступающих после школы {category} указаны:\n\n"
    answer += "\n".join(f"{i}. {text}" for i, text in enumerate(items, 1))
    answer += "\n\n" + "\n\n".join(checklist["notes"])
    return {"answer": answer, "sources": [{"title": checklist["title"], "url": checklist["url"], "academic_years": []}],
            "updated_at": active["updated_at"]}
