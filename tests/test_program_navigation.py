"""Critical applicant journeys, using a local fixture instead of production data."""
import pytest
from bs4 import BeautifulSoup

import app as site
from services.catalog import filter_programs, normalize_programs, score_note


@pytest.fixture
def catalog():
    rows = []
    for code, name, language, s1, s2 in [
        ('6B06101', 'Информационные системы', 'Английский B1', 'Mathematics', 'Informatics'),
        ('6B06102', 'Компьютерные науки', 'Английский B1', 'Mathematics', 'Informatics'),
        ('6B04101', 'Экономика', 'Английский', 'Mathematics', 'Geography'),
        ('6B04201', 'Прикладное право', 'Английский не требуется', 'Fundamentals of Law', 'World History'),
    ]:
        rows.append(dict(code=code, name=name, language=language, subject_1=s1, subject_2=s2,
                         description='Содержание программы', duration='4 года', grant_score=120,
                         paid_score=50, degree='Бакалавр', ects=240, directions=None, skills=None,
                         career=None, disciplines=None))
    return normalize_programs(rows)


@pytest.fixture
def client(monkeypatch, catalog):
    monkeypatch.setitem(site.app.config, 'TESTING', True)
    monkeypatch.setitem(site.app.config, 'CATALOG_LOADER', lambda: catalog)
    monkeypatch.setattr(site, 'get_db_connection', lambda: pytest.fail('No production database in UX tests'))
    with site.app.test_client() as client:
        yield client


def csrf(client, path='/preference-quiz/step/1'):
    page = BeautifulSoup(client.get(path).data, 'html.parser')
    return page.select_one('input[name="csrf_token"]')['value']


def test_four_separate_steps_preserve_answers_back_reload_and_skip(client):
    token = csrf(client)
    first = BeautifulSoup(client.get('/preference-quiz/step/1').data, 'html.parser')
    assert len(first.select('h1')) == 1
    assert {n['name'] for n in first.select('input[type=radio]')} == {'area'}
    assert client.get('/preference-quiz/step/4').location.endswith('/step/1')
    assert client.post('/preference-quiz/step/1', data={'csrf_token': token}).status_code == 400
    r = client.post('/preference-quiz/step/1', data={'csrf_token': token, 'area': 'it'})
    assert r.location.endswith('/step/2')
    r = client.post('/preference-quiz/step/2', data={'csrf_token': token, 'combination': 'Mathematics|Informatics', 'action': 'back'})
    assert r.location.endswith('/step/1')
    page = BeautifulSoup(client.get('/preference-quiz/step/2').data, 'html.parser')
    assert page.select_one('input[checked]')['value'] == 'Mathematics|Informatics'
    client.post('/preference-quiz/step/2', data={'csrf_token': token, 'combination': 'Mathematics|Informatics'})
    client.post('/preference-quiz/step/3', data={'csrf_token': token, 'language': 'en'})
    bad = client.post('/preference-quiz/step/4', data={'csrf_token': token, 'score': '-1'})
    assert bad.status_code == 400 and 'от 0 до 140' in bad.text
    r = client.post('/preference-quiz/step/4', data={'csrf_token': token, 'score': '', 'action': 'skip'}, follow_redirects=True)
    assert r.status_code == 200
    cards = BeautifulSoup(r.data, 'html.parser').select('.program-card h3')
    assert {card.get_text(strip=True) for card in cards} == {'Компьютерные науки', 'Информационные системы'}
    assert 'Экономика' not in r.text
    assert 'Балл пока не указан' in r.text
    with client.session_transaction() as s:
        assert s['program_selection']['score'] == ''


def test_selection_validates_choices_and_protects_post(client):
    token = csrf(client)
    assert client.post('/preference-quiz/step/1', data={'area': 'it'}).status_code == 400
    assert client.post('/preference-quiz/step/1', data={'csrf_token': token, 'area': '<script>'}).status_code == 400
    client.post('/preference-quiz/step/1', data={'csrf_token': token, 'area': 'it'})
    client.post('/preference-quiz', data={'csrf_token': token, 'restart': '1'})
    with client.session_transaction() as s:
        assert 'program_selection' not in s


def test_empty_results_do_not_silently_change_user_filters(client):
    with client.session_transaction() as s:
        s['program_selection'] = dict(area='law', combination='Mathematics|Informatics', language='en', score='140')
    r = client.get('/preference-quiz/result')
    assert r.status_code == 200
    page = BeautifulSoup(r.data, 'html.parser')
    assert not page.select('.program-card')
    assert 'Попробуем чуть шире?' in r.text
    assert 'Математика + Информатика' in r.text


def test_catalog_search_links_filter_values_and_optional_score(client):
    r = client.get('/programs?q=Компьютерные&area=it&score=1')
    page = BeautifulSoup(r.data, 'html.parser')
    assert page.select_one('#catalogSearch')['value'] == 'Компьютерные'
    assert len(page.select('.program-card')) == 1  # Low score never hides a program.
    assert page.select_one('.program-card h3 a')['href'] == '/programs/6B06102'
    assert client.get('/programs/6B06102').status_code == 200
    assert client.get('/programs/missing').status_code == 404
    assert client.get('/programs?score=999').status_code == 400
    result = client.get('/search?query=Компьютерные').json['programs'][0]
    assert result['url'] == '/programs/6B06102'


def test_compare_limit_remove_and_session_isolation(client):
    token = csrf(client, '/programs')
    for code in ['6B06101', '6B06102', '6B04101']:
        client.post('/compare/' + code, data={'csrf_token': token})
    limited = client.post('/compare/6B04201', data={'csrf_token': token}, follow_redirects=True)
    assert 'до трёх программ' in limited.text
    with client.session_transaction() as s:
        assert len(s['compare_codes']) == 3
    r = client.post('/compare/6B06101', data={'csrf_token': token, 'next': '//evil.example'})
    assert r.location == '/compare'
    with client.session_transaction() as s:
        assert s['compare_codes'] == ['6B06102', '6B04101']
    with site.app.test_client() as other:
        assert 'Выберите, что сравнить' in other.get('/compare').text


def test_unknown_language_is_not_misrepresented_as_english(catalog):
    matches = filter_programs(catalog, {'language': 'en'})
    assert not any(p['code'] == '6B04201' for p in matches)
    assert catalog[-1]['language_label'] == 'Уточняется'
    assert score_note({'paid_score': None, 'grant_score': None}, 130)['tone'] == 'neutral'
    assert 'не гарантия' in score_note(catalog[0], 130)['text']


def test_subjects_follow_program_code_not_misaligned_legacy_ids():
    rows = [dict(code='6B04101', name='Экономика', language='Английский', subject_1='Chemistry', subject_2='Biology'),
            dict(code='6B04201', name='Прикладное право', language='', subject_1='Mathematics', subject_2='Physics'),
            dict(code='unknown', name='Новая программа', language='', subject_1='Mathematics', subject_2='Physics')]
    result = normalize_programs(rows)
    assert result[0]['combinations'] == ['Mathematics|Geography']
    assert result[1]['combinations'] == ['Fundamentals of Law|World History']
    assert result[2]['combinations'] == []


def test_auth_validation_keeps_username_but_never_password(client):
    token = csrf(client, '/signup')
    r = client.post('/signup', data={'csrf_token': token, 'iin': 'bad', 'username': 'test-user', 'password': 'x'})
    assert r.status_code == 400
    page = BeautifulSoup(r.data, 'html.parser')
    assert page.select_one('#username')['value'] == 'test-user'
    assert not page.select_one('#password').get('value')
    assert page.select_one('#iin')['aria-invalid'] == 'true'


def test_login_uses_username_and_password_without_iin(client, monkeypatch):
    from unittest.mock import MagicMock
    from werkzeug.security import generate_password_hash
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = (42, generate_password_hash('test-password'), 'applicant')
    monkeypatch.setattr(site, 'get_db_connection', lambda: conn)
    page = BeautifulSoup(client.get('/login').data, 'html.parser')
    assert page.select_one('#iin') is None
    token = page.select_one('input[name="csrf_token"]')['value']
    r = client.post('/login', data={'csrf_token': token, 'username': 'аяжан', 'password': 'test-password'})
    assert r.status_code == 302 and r.location == '/'
    with client.session_transaction() as s:
        assert s['user_id'] == 42
    assert cur.execute.call_args.args[1] == ('аяжан',)
    # Login feedback survives navigation and disappears after logout.
    for path in ('/', '/programs'):
        page = BeautifulSoup(client.get(path).data, 'html.parser')
        assert page.select_one('.account-name').get_text(strip=True) == 'аяжан'
        assert page.select_one('.account-avatar').get_text(strip=True) == 'А'
        assert page.select_one('.account-logout')['href'] == '/logout'
    page = BeautifulSoup(client.get('/logout', follow_redirects=True).data, 'html.parser')
    assert page.select_one('.account-identity') is None
    assert page.select_one('.account-login-button')['href'] == '/login'
