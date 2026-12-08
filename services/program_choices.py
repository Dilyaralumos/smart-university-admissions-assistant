"""Controlled choices for program forms; existing catalog terms remain selectable."""
import re

MULTI_FIELDS = ('directions', 'skills', 'career', 'disciplines')
MAX_SELECTIONS = 5
SINGLE_CHOICES = {
    'degree': ('Бакалавриат', 'Магистратура', 'Докторантура'),
    'duration': ('1 год', '1,5 года', '2 года', '3 года', '4 года', '5 лет', '6 лет'),
    'language': ('Английский', 'Казахский', 'Русский', 'Корейский', 'Казахский, русский, английский'),
    'ects': ('60', '90', '120', '180', '240', '300', '360'),
}
DEFAULT_TERMS = {
    'directions': ('Информационные технологии', 'Бизнес и экономика', 'Образование', 'Право',
                   'Языки и коммуникации', 'Медиа', 'Математика', 'Социальные науки'),
    'skills': ('Программирование', 'Анализ данных', 'Критическое мышление', 'Командная работа',
               'Коммуникация', 'Управление проектами', 'Исследовательские навыки', 'Преподавание'),
    'career': ('Разработчик программного обеспечения', 'Аналитик данных', 'Преподаватель',
               'Юрист', 'Экономист', 'Менеджер проектов', 'Переводчик', 'Журналист'),
    'disciplines': ('Программирование', 'Базы данных', 'Математика', 'Статистика', 'Экономика',
                    'Менеджмент', 'Педагогика', 'Психология', 'Право', 'Иностранный язык'),
}


def split_terms(value):
    # Do not split commas: a single established term may contain them.
    return [part.strip() for part in re.split(r'[;\n]+', value or '') if part.strip()]


def term_key(value):
    return value.strip().rstrip('.').casefold()


def program_choices(cur, current=None):
    current = current or {}
    choices = {key: list(values) for key, values in SINGLE_CHOICES.items()}
    cur.execute('SELECT language, ects, directions, skills, career, disciplines FROM programs ORDER BY id')
    rows = cur.fetchall()
    for key in SINGLE_CHOICES:
        old = current.get(key)
        if old is not None and str(old) and str(old) not in choices[key]:
            choices[key].append(str(old))
    terms = {key: {term_key(v): v for v in DEFAULT_TERMS[key]} for key in MULTI_FIELDS}
    for row in rows:
        language = row.get('language')
        if language and language not in choices['language']:
            choices['language'].append(language)
        ects = row.get('ects')
        if ects and 1 <= ects <= 500 and str(ects) not in choices['ects']:
            choices['ects'].append(str(ects))
        for key in MULTI_FIELDS:
            for value in split_terms(row.get(key)):
                terms[key].setdefault(term_key(value), value.rstrip('.'))
    for key in MULTI_FIELDS:
        choices[key] = sorted(terms[key].values(), key=str.casefold)
    choices['ects'].sort(key=int)
    return choices


def selected_terms(value, choices):
    lookup = {term_key(option): option for option in choices}
    return list(dict.fromkeys(lookup.get(term_key(item), item) for item in split_terms(value)))


def encode_terms(values):
    return '; '.join(dict.fromkeys(values))
