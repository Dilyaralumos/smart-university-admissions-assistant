"""Selection boundaries, literal search and round-trip queue navigation in PostgreSQL."""
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
import pytest

from services.program_choices import DEFAULT_TERMS, MULTI_FIELDS
from test_applications import db
from test_program_choices_navigation import form


@pytest.mark.parametrize('field', MULTI_FIELDS)
@pytest.mark.parametrize('editing', [False, True])
def test_five_choices_save_but_six_never_change_database(db, field, editing):
    officer = db.client(3, 'officer')
    path = '/officer/programs/1/edit' if editing else '/officer/programs/new'
    before = db.query('SELECT * FROM programs ORDER BY id')
    response = officer.post(path, data=form(**{field: list(DEFAULT_TERMS[field][:6])}))
    assert response.status_code == 400
    assert 'не больше 5 вариантов' in response.text
    assert db.query('SELECT * FROM programs ORDER BY id') == before
    html = BeautifulSoup(response.data, 'html.parser')
    assert len(html.select(f'input[name={field}][checked]')) == 6
    choices = list(DEFAULT_TERMS[field][:5])
    assert officer.post(path, data=form(**{field: choices})).status_code == 302
    row = db.query('SELECT * FROM programs WHERE code = %s', ('7M06199',), one=True)
    assert row[field].split('; ') == choices


def test_selection_limits_are_independent_and_duplicates_do_not_count_twice(db):
    choices = {field: list(DEFAULT_TERMS[field][:5]) for field in MULTI_FIELDS}
    choices['skills'] += [choices['skills'][0]]
    assert db.client(3).post('/officer/programs/new', data=form(**choices)).status_code == 302
    row = db.query("SELECT * FROM programs WHERE code = '7M06199'", one=True)
    for field in MULTI_FIELDS:
        assert len(row[field].split('; ')) == 5


def test_existing_six_choices_are_visible_and_require_explicit_reduction(db):
    choices = list(DEFAULT_TERMS['skills'][:6])
    db.query('UPDATE programs SET skills = %s WHERE id = 1', ('; '.join(choices),))
    officer = db.client(3)
    page = BeautifulSoup(officer.get('/officer/programs/1/edit').data, 'html.parser')
    assert len(page.select('input[name=skills][checked]')) == 6
    assert officer.post('/officer/programs/1/edit', data=form(skills=choices)).status_code == 400
    assert db.query('SELECT skills FROM programs WHERE id = 1', one=True)['skills'] == '; '.join(choices)


@pytest.fixture
def queue(db):
    db.query("UPDATE programs SET name = 'Информационные системы' WHERE id = 1")
    ids = []
    for number in range(9):
        user = db.query('INSERT INTO users (username, password) VALUES (%s, %s) RETURNING id',
                        (f'Абитуриент{number}', 'synthetic-unused'), one=True)['id']
        application = db.make_application(owner=user)
        db.query("UPDATE applications SET status = 'Submitted', submitted_at = CURRENT_TIMESTAMP WHERE id = %s", (application,))
        ids.append(application)
    return ids


def queue_html(client, **params):
    response = client.get('/officer/applications', query_string=params)
    assert response.status_code == 200
    return BeautifulSoup(response.data, 'html.parser')


@pytest.mark.parametrize('query,total', [('информа', 9), ('6b061', 9), ('абитуриент3', 1),
                                      ('нет совпадений', 0), ('%', 0), ('_', 0), ('!', 0),
                                      ('\\', 0), ("' OR 1=1 --", 0)])
def test_partial_search_is_case_insensitive_and_special_characters_are_literal(db, queue, query, total):
    html = queue_html(db.client(3), q=query)
    assert int(html.select_one('[data-live-results]')['data-results-total']) == total


def test_queue_filters_id_search_pagination_and_empty_results(db, queue):
    officer = db.client(3)
    html = queue_html(officer, q=str(queue[0]))
    assert html.select_one('.application-number').text == str(queue[0])
    assert len(html.select('tbody tr')) == 1
    db.query("UPDATE applications SET status = 'Accepted' WHERE id = %s", (queue[0],))
    html = queue_html(officer, q='информа', status='Submitted', page=2)
    assert len(html.select('tbody tr')) == 4
    assert html.select_one('[data-live-results]')['data-results-total'] == '8'
    for link in html.select('.admissions-pagination a'):
        assert parse_qs(urlsplit(link['href']).query)['status'] == ['Submitted']
    assert queue_html(officer, q='информа', status='Rejected').select_one('.officer-queue-empty')
    clamped = queue_html(officer, q='информа', status='Submitted', page=999)
    assert parse_qs(urlsplit(clamped.select_one('[data-live-results]')['data-results-url']).query)['page'] == ['2']


def test_detail_tabs_breadcrumbs_and_decision_keep_queue_context(db, queue):
    officer = db.client(3, 'officer')
    expected = {'q': ['информа'], 'status': ['Submitted'], 'page': ['2']}
    html = queue_html(officer, q='информа', status='Submitted', page=2)
    detail = html.select_one('tbody .text-link')['href']
    for tab in ('overview', 'history', 'documents'):
        response = officer.get(detail + '&tab=' + tab)
        assert response.status_code == 200
        page = BeautifulSoup(response.data, 'html.parser')
        links = [page.select_one('[data-back-to-queue]'), *page.select('.officer-tabs a')]
        links += [link for link in page.select('.site-breadcrumbs a') if '/officer/applications' in link['href']]
        for link in links:
            params = parse_qs(urlsplit(link['href']).query)
            assert {key: params[key] for key in expected} == expected
        back = officer.get(page.select_one('[data-back-to-queue]')['href'])
        assert [x.text for x in BeautifulSoup(back.data, 'html.parser').select('.application-number')] == [x.text for x in html.select('.application-number')]
    page = BeautifulSoup(officer.get(detail).data, 'html.parser')
    form_node = page.select_one('#decision-form')
    data = {node['name']: node['value'] for node in form_node.select('input[type=hidden]')}
    data.update(status='Under Review', note='Проверка')
    response = officer.post(form_node['action'], data=data)
    assert response.status_code == 302
    assert parse_qs(urlsplit(response.location).query) == expected
    assert officer.get(response.location).status_code == 200


def test_direct_link_returns_to_queue_and_never_uses_external_return_url(db, queue):
    html = BeautifulSoup(db.client(3).get(f'/officer/applications/{queue[0]}?next=https://example.com').data, 'html.parser')
    assert html.select_one('[data-back-to-queue]')['href'] == '/officer/applications'


@pytest.mark.parametrize('params', [{'q': 'x' * 101}, {'status': 'Draft'}, {'page': 'no'}, {'page': '0'}, {'page': '-1'}, {'page': '100001'}])
def test_invalid_queue_parameters_fail_cleanly(db, queue, params):
    officer = db.client(3)
    for path in ('/officer/applications', f'/officer/applications/{queue[0]}'):
        assert officer.get(path, query_string=params).status_code == 400


def test_search_requires_current_officer_role_even_for_fetch(db, queue):
    path = '/officer/applications?q=информа'
    assert db.client(None).get(path).status_code == 302
    assert db.client(1, 'officer').get(path).status_code == 403
    officer = db.client(3, 'officer')
    db.query("UPDATE users SET role = 'applicant' WHERE id = 3")
    assert officer.get(path).status_code == 403


@pytest.mark.parametrize('name,query', [('Информатика', 'ИНФОРМ'), ('Құқық', 'құқ'),
                                     ('Русский ЯЗЫК', 'русский язык'), ('100% точность', '%'),
                                     ('Data_science', '_'), ('Важно!', '!')])
def test_program_and_application_search_match_language_case_and_literal_symbols(db, queue, name, query):
    db.query('UPDATE programs SET name = %s WHERE id = 1', (name,))
    officer = db.client(3)
    for path, total in [('/officer/programs', 1), ('/officer/applications', 9)]:
        response = officer.get(path, query_string={'q': query})
        assert response.status_code == 200
        assert BeautifulSoup(response.data, 'html.parser').select_one('[data-live-results]')['data-results-total'] == str(total)
