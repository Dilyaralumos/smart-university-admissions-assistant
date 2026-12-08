"""Program choices round-trip through PostgreSQL; breadcrumbs keep role-specific parents."""
from bs4 import BeautifulSoup
import pytest

from test_applications import db, submit


def form(**changes):
    values = dict(csrf_token='test-csrf', code='7M06199', name='Тест выбора',
                  degree='Магистратура', duration='2 года', ects='120', language='Английский',
                  grant_score='140', paid_score='0', skills=['Программирование', 'Анализ данных'],
                  description='Описание тестовой программы',
                  disciplines=['Математика', 'Базы данных'], directions=['Информационные технологии'],
                  career=['Аналитик данных'])
    values.update(changes)
    return values


def test_program_choices_round_trip_and_can_be_cleared(db):
    officer = db.client(3, 'officer')
    assert officer.post('/officer/programs/new', data=form()).status_code == 302
    row = db.query("SELECT * FROM programs WHERE code = '7M06199'", one=True)
    assert row['degree'] == 'Магистратура' and row['ects'] == 120
    assert row['grant_score'] == 140 and row['paid_score'] == 0
    assert row['skills'] == 'Программирование; Анализ данных'
    page = BeautifulSoup(officer.get(f'/officer/programs/{row["id"]}/edit').data, 'html.parser')
    assert page.select_one('select[name=degree] option[selected]')['value'] == 'Магистратура'
    assert {x['value'] for x in page.select('input[name=skills][checked]')} == {'Программирование', 'Анализ данных'}
    assert officer.post(f'/officer/programs/{row["id"]}/edit', data=form(skills=[], disciplines=[])).status_code == 302
    saved = db.query('SELECT skills, disciplines FROM programs WHERE id = %s', (row['id'],), one=True)
    assert saved['skills'] is None and saved['disciplines'] is None


def test_legacy_choices_are_preserved_when_editing(db):
    db.query("UPDATE programs SET degree = 'Бакалавр права', duration = '4 года', ects = 255, skills = 'Правовой анализ; Судебная практика.' WHERE id = 1")
    officer = db.client(3, 'officer')
    page = BeautifulSoup(officer.get('/officer/programs/1/edit').data, 'html.parser')
    assert page.select_one('select[name=degree] option[selected]')['value'] == 'Бакалавр права'
    assert page.select_one('select[name=ects] option[selected]')['value'] == '255'
    old_terms = [x['value'] for x in page.select('input[name=skills][checked]')]
    assert set(old_terms) == {'Правовой анализ', 'Судебная практика'}
    assert officer.post('/officer/programs/1/edit', data=form(code='6B06101', degree='Бакалавр права',
        ects='255', skills=old_terms)).status_code == 302
    saved = db.query('SELECT degree, ects, skills FROM programs WHERE id = 1', one=True)
    assert saved['degree'] == 'Бакалавр права' and saved['ects'] == 255
    assert saved['skills'] == 'Правовой анализ; Судебная практика'


@pytest.mark.parametrize('field,value', [('grant_score', '141'), ('paid_score', '999'),
    ('degree', 'ошибка'), ('ects', '241'), ('skills', ['Программирование', 'неизвестный навык']),
    ('code', '7M-6199'), ('code', '7M061999'), ('code', '7М06199'),
    ('code', ''), ('name', ''), ('degree', ''), ('duration', ''), ('language', ''),
    ('ects', ''), ('grant_score', ''), ('paid_score', ''), ('description', '   ')])
def test_invalid_edit_does_not_change_existing_program(db, field, value):
    original = db.query('SELECT * FROM programs WHERE id = 1', one=True)
    response = db.client(3, 'officer').post('/officer/programs/1/edit', data=form(**{field: value}))
    assert response.status_code == 400
    assert db.query('SELECT * FROM programs WHERE id = 1', one=True) == original


def test_invalid_form_keeps_valid_selections(db):
    page = BeautifulSoup(db.client(3, 'officer').post('/officer/programs/new', data=form(name='')).data, 'html.parser')
    assert page.select_one('select[name=degree] option[selected]')['value'] == 'Магистратура'
    assert len(page.select('input[name=skills][checked]')) == 2
    assert page.select_one('.admissions-errors')


def test_program_controls_are_choices_with_score_bounds(db):
    page = BeautifulSoup(db.client(3, 'officer').get('/officer/programs/new').data, 'html.parser')
    for field in ('degree', 'duration', 'language', 'ects'):
        assert page.select_one(f'select[name={field}]')
    for field in ('grant_score', 'paid_score'):
        control = page.select_one(f'input[type=number][name={field}]')
        assert control and control['min'] == '0' and control['max'] == '140' and control['step'] == '1'
        assert not page.select_one(f'select[name={field}]')
    for field in ('directions', 'skills', 'career', 'disciplines'):
        assert page.select(f'input[type=checkbox][name={field}]')
        assert not page.select(f'textarea[name={field}]')


def crumbs(response):
    assert response.status_code == 200
    page = BeautifulSoup(response.data, 'html.parser')
    nav = page.select_one('nav.site-breadcrumbs')
    assert nav and len(nav.select('[aria-current=page]')) == 1
    return nav


def test_officer_breadcrumbs_link_to_parents_and_tabs(db):
    application_id = db.make_application(complete=True)
    assert submit(db.client(), application_id).status_code == 302
    officer = db.client(3, 'officer')
    for suffix in ('', '?tab=history', '?tab=documents'):
        nav = crumbs(officer.get(f'/officer/applications/{application_id}{suffix}'))
        assert nav.select_one('a[href="/officer"]')
        assert nav.select_one('a[href="/officer/applications"]')
        assert f'Заявка №{application_id}' in nav.text
        if suffix:
            assert nav.select_one(f'a[href="/officer/applications/{application_id}"]')
    for path in ('/officer/programs/new', '/officer/programs/1/edit'):
        nav = crumbs(officer.get(path))
        assert nav.select_one('a[href="/officer/programs"]')


def test_applicant_breadcrumbs_cover_application_documents_and_catalog(db):
    application_id = db.make_application(complete=True)
    client = db.client()
    paths = [f'/applications/{application_id}', f'/applications/{application_id}?tab=checklist',
             f'/applications/{application_id}/submit', f'/applications/{application_id}/edit',
             f'/applications/{application_id}/status', f'/documents/upload?application_id={application_id}']
    for path in paths:
        nav = crumbs(client.get(path))
        assert nav.select_one('a[href="/"]')
        assert nav.select_one('a[href="/applications"]')
        assert f'Заявка №{application_id}' in nav.text
        assert not nav.select('a[href^="/officer"]')
    for path in ('/programs', '/programs/6B06101', '/programs/6B06102/apply', '/documents',
                 '/documents/upload', '/applications', '/admission', '/compare', '/preference-quiz', '/preference-quiz/step/1'):
        nav = crumbs(client.get(path))
        assert nav.select_one('a[href="/"]')


def test_maximum_existing_multiselect_text_can_be_preserved(db):
    term = 'я' * 4000
    db.query('UPDATE programs SET skills = %s WHERE id = 1', (term,))
    assert db.client(3, 'officer').post('/officer/programs/1/edit', data=form(skills=[term])).status_code == 302
    assert db.query('SELECT skills FROM programs WHERE id = 1', one=True)['skills'] == term
