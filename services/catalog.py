"""Catalog filtering by explicit choices, without psychological scores."""
from collections import OrderedDict
import re

AREAS = OrderedDict([
    ("it", ("IT и аналитика", "Код, данные и цифровые продукты", "⌘")),
    ("business", ("Бизнес и экономика", "Компании, финансы и рынки", "↗")),
    ("education", ("Образование", "Преподавание и обучение", "✳")),
    ("law", ("Право", "Правовые системы и общество", "§")),
    ("humanities", ("Языки, медиа и общество", "Коммуникации и международные отношения", "◎")),
])
SUBJECTS = {"Mathematics": "Математика", "Informatics": "Информатика", "Physics": "Физика",
            "Chemistry": "Химия", "Biology": "Биология", "Geography": "География",
            "Fundamentals of Law": "Основы права", "World History": "Всемирная история",
            "English": "Английский язык", "Creative Exam": "Творческий экзамен"}
LANGUAGES = {"en": "Английский", "kk": "Казахский", "ru": "Русский", "ko": "Корейский"}
# Preserve the existing catalog's explicit code-based grouping. The legacy
# program_requirements.program_id links do not align with current program IDs.
# Unknown codes stay unclassified until their requirements are verified.
SUBJECT_GROUPS = {
    "Mathematics|Informatics": ["6B06101", "6B06102", "6B06103", "6B06104", "6B01504", "6B06105"],
    "Mathematics|Physics": ["6B05401", "6B01503", "6B01501", "6B05402"],
    "Chemistry|Biology": ["6B01506", "6B01505"],
    "Biology|Geography": ["6B01101", "6B01301"],
    "Fundamentals of Law|World History": ["6B04201", "6B04202", "6B04203"],
    "Mathematics|Geography": ["6B04104", "6B04103", "6B04101", "6B04105", "6B04102"],
    "English|World History": ["6B01702", "6B01703", "6B02302", "6B03101"],
    "World History|Geography": ["6B01601"],
    "Creative Exam": ["6B03205"],
}
SUBJECTS_BY_CODE = {code: combination for combination, codes in SUBJECT_GROUPS.items() for code in codes}


def subject_label(value):
    return " + ".join(SUBJECTS.get(s, s) for s in value.split("|") if s and s != "None")


def area_for(code):
    if code.startswith(("6B061", "6B054")):
        return "it"
    if code.startswith("6B041"):
        return "business"
    if code.startswith("6B01"):
        return "education"
    if code.startswith("6B042"):
        return "law"
    return "humanities"


def normalize_programs(rows):
    programs = OrderedDict()
    for row in rows:
        code = row["code"]
        if code not in programs:
            p = dict(row)
            p["area"] = area_for(code)
            p["area_label"], _, p["symbol"] = AREAS[p["area"]]
            language = (p.get("language") or "").lower()
            p["language_codes"] = [key for key, label in LANGUAGES.items()
                                   if label.lower() in language and not (key == "en" and "не требуется" in language)]
            p["language_label"] = ", ".join(LANGUAGES[k] for k in p["language_codes"]) or "Уточняется"
            p["combinations"] = []
            p["description_short"] = re.sub(r"\s+", " ", p.get("description") or "Изучите содержание программы, предметы и возможности обучения.").strip()
            if len(p["description_short"]) > 155:
                p["description_short"] = p["description_short"][:152].rsplit(" ", 1)[0] + "…"
            programs[code] = p
        if code in SUBJECTS_BY_CODE:
            value = SUBJECTS_BY_CODE[code]
            if value not in programs[code]["combinations"]:
                programs[code]["combinations"].append(value)
    for p in programs.values():
        p["subject_label"] = " / ".join(subject_label(c) for c in p["combinations"]) or "Уточните в приёмной комиссии"
    return list(programs.values())


def combinations_for(programs):
    return [{"value": value, "label": subject_label(value)}
            for value in sorted({c for p in programs for c in p["combinations"]}, key=subject_label)]


def filter_programs(programs, choices):
    q = choices.get("q", "").strip().casefold()
    found = []
    for program in programs:
        if q and q not in (program["code"] + " " + program["name"]).casefold():
            continue
        if choices.get("area") not in (None, "", "any", program["area"]):
            continue
        if choices.get("combination") not in (None, "", "any") and choices["combination"] not in program["combinations"]:
            continue
        if choices.get("language") not in (None, "", "any") and choices["language"] not in program["language_codes"]:
            continue
        found.append(program)
    return sorted(found, key=lambda p: p["name"].casefold())


def score_note(program, score):
    if score is None:
        return None
    paid, grant = program.get("paid_score"), program.get("grant_score")
    if paid is None and grant is None:
        return {"tone": "neutral", "text": "В каталоге нет баллов для сравнения."}
    if grant is not None and score >= grant:
        return {"tone": "positive", "text": "Балл не ниже ориентира для гранта в каталоге. Это не гарантия гранта."}
    if paid is not None and score >= paid:
        return {"tone": "neutral", "text": "Балл не ниже ориентира для платного обучения в каталоге."}
    if paid is not None:
        return {"tone": "caution", "text": "Балл ниже ориентира для платного обучения в каталоге."}
    return {"tone": "neutral", "text": "Балл ниже ориентира для гранта; данных для платного обучения нет."}
