"""US-14/15: real PostgreSQL, HTTP handlers, persistence and concurrent writes."""
from concurrent.futures import ThreadPoolExecutor

from bs4 import BeautifulSoup
import pytest

import app as site
from test_applications import db, submit


def decision(client, application_id, status, note='', **extra):
    return client.post(f'/officer/applications/{application_id}/decision', data={
        'csrf_token': 'test-csrf', 'status': status, 'note': note, **extra})


def program_form(**extra):
    return dict(csrf_token='test-csrf', code='6B06199', name='Тестовая программа',
                degree='Бакалавриат', duration='4 года', language='Английский', ects='240',
                grant_score='120', paid_score='50', description='Описание тестовой программы') | extra


def sent_application(db):
    application_id = db.make_application(complete=True)
    assert submit(db.client(), application_id).status_code == 302
    return application_id


@pytest.mark.parametrize('target,note', [('Accepted', 'Документы проверены'), ('Rejected', 'Не хватает сведений')])
def test_decision_persists_actor_note_and_applicant_history(db, target, note):
    application_id = sent_application(db)
    officer = db.client(3, 'officer')
    assert decision(officer, application_id, 'Under Review').status_code == 302
    assert decision(officer, application_id, target, note).status_code == 302
    assert db.query('SELECT status FROM applications', one=True)['status'] == target
    events = db.query('SELECT * FROM application_status_events ORDER BY id')
    assert [event['status'] for event in events] == ['Submitted', 'Under Review', target]
    assert events[-1]['actor_id'] == 3 and events[-1]['note'] == note
    assert events[-1]['occurred_at'] is not None
    page = db.client().get(f'/applications/{application_id}/status')
    assert page.status_code == 200 and note in page.text
    assert db.client(2).get(f'/applications/{application_id}/status').status_code == 404
    decision(officer, application_id, target, note)
    assert len(db.query('SELECT * FROM application_status_events')) == 3


@pytest.mark.parametrize('initial,target', [
    ('Submitted', 'Accepted'), ('Submitted', 'Rejected'), ('Submitted', 'Draft'),
    ('Under Review', 'Submitted'), ('Accepted', 'Rejected'), ('Rejected', 'Under Review'),
    ('Under Review', 'invented'), ('Draft', 'Under Review')])
def test_illegal_transitions_never_change_database(db, initial, target):
    application_id = db.make_application()
    db.query('UPDATE applications SET status = %s', (initial,))
    response = decision(db.client(3), application_id, target, 'Причина')
    assert response.status_code == (404 if initial == 'Draft' else 302)
    assert db.query('SELECT status FROM applications', one=True)['status'] == initial
    assert db.query('SELECT * FROM application_status_events') == []


@pytest.mark.parametrize('note,valid', [('', False), ('   ', False), ('я' * 500, True), ('я' * 501, False)])
def test_rejection_reason_is_required_and_bounded(db, note, valid):
    application_id = db.make_application()
    db.query("UPDATE applications SET status = 'Under Review'")
    response = decision(db.client(3), application_id, 'Rejected', note)
    assert response.status_code == 302
    assert db.query('SELECT status FROM applications', one=True)['status'] == ('Rejected' if valid else 'Under Review')
    assert len(db.query('SELECT * FROM application_status_events')) == int(valid)


def test_acceptance_does_not_present_old_review_note_as_final_comment(db):
    application_id = sent_application(db)
    officer = db.client(3)
    decision(officer, application_id, 'Under Review', 'Сведения ещё проверяются')
    decision(officer, application_id, 'Accepted')
    page = BeautifulSoup(db.client().get(f'/applications/{application_id}/status').data, 'html.parser')
    assert page.select_one('.decision-note') is None
    assert 'Сведения ещё проверяются' in page.select_one('.admissions-timeline').get_text()


def test_failure_writing_history_rolls_back_status(db):
    application_id = sent_application(db)
    officer = db.client(3)
    decision(officer, application_id, 'Under Review')
    db.query("ALTER TABLE application_status_events ADD CONSTRAINT simulate_failure CHECK (status <> 'Accepted')")
    assert decision(officer, application_id, 'Accepted').status_code == 503
    assert db.query('SELECT status FROM applications', one=True)['status'] == 'Under Review'
    assert len(db.query('SELECT * FROM application_status_events')) == 2


def test_concurrent_conflicting_decisions_save_one_final_event(db):
    application_id = sent_application(db)
    decision(db.client(3), application_id, 'Under Review')
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda target: decision(db.client(3), application_id, target, 'Проверено'), ['Accepted', 'Rejected']))
    assert [r.status_code for r in responses] == [302, 302]
    events = db.query('SELECT * FROM application_status_events ORDER BY id')
    assert len(events) == 3
    assert events[-1]['status'] == db.query('SELECT status FROM applications', one=True)['status']


OFFICER_ROUTES = [
    ('get', '/officer'),
    ('get', '/officer/programs'), ('get', '/officer/programs/new'),
    ('get', '/officer/programs/1/edit'), ('post', '/officer/programs/new'),
    ('post', '/officer/programs/1/edit'), ('post', '/officer/programs/1/archive'),
    ('post', '/officer/programs/1/restore'), ('post', '/officer/applications/1/decision')]


@pytest.mark.parametrize('method,path', OFFICER_ROUTES)
def test_new_routes_check_database_role_including_revocation(db, method, path):
    assert getattr(db.client(None), method)(path).status_code == 302
    assert getattr(db.client(1, 'officer'), method)(path, data=program_form()).status_code == 403
    officer = db.client(3, 'officer')
    db.query("UPDATE users SET role = 'applicant' WHERE id = 3")
    assert getattr(officer, method)(path, data=program_form()).status_code == 403


@pytest.mark.parametrize('path', [path for method, path in OFFICER_ROUTES if method == 'post'])
@pytest.mark.parametrize('token', ['', 'неверный-токен'])
def test_mutations_reject_missing_and_non_ascii_csrf(db, path, token):
    data = program_form()
    data['csrf_token'] = token
    assert db.client(3).post(path, data=data).status_code == 400
    assert db.query('SELECT COUNT(*) AS n FROM programs', one=True)['n'] == 3


@pytest.fixture
def real_catalog(db, monkeypatch):
    monkeypatch.delitem(site.app.config, 'CATALOG_LOADER')


def test_program_create_edit_archive_restore_preserves_application_and_files(db, real_catalog):
    officer = db.client(3)
    application_id = sent_application(db)
    doc = db.query('SELECT * FROM documents LIMIT 1', one=True)
    assert officer.post('/officer/programs/new', data=program_form()).status_code == 302
    created = db.query("SELECT * FROM programs WHERE code = '6B06199'", one=True)
    assert created['is_active'] and created['ects'] == 240
    assert 'Тестовая программа' in db.client(None).get('/programs').text
    values = program_form()
    values.update(code='6B06101', name='Обновлённая программа', paid_score='0')
    assert officer.post('/officer/programs/1/edit', data=values).status_code == 302
    assert db.query('SELECT paid_score FROM programs WHERE id = 1', one=True)['paid_score'] == 0
    assert 'Обновлённая программа' in db.client(None).get('/programs/6B06101').text
    assert officer.post('/officer/programs/1/archive', data={'csrf_token': 'test-csrf'}).status_code == 302
    assert db.client(None).get('/programs/6B06101').status_code == 404
    assert db.client(2).get('/programs/6B06101/apply').status_code == 404
    assert db.client(None).get('/search?query=6B06101').json['programs'] == []
    assert db.client().get(f'/applications/{application_id}/status').status_code == 200
    assert db.client().get(f'/documents/{doc["id"]}/download').status_code == 200
    assert (db.folder / doc['stored_filename']).exists()
    assert len(db.query('SELECT * FROM application_status_events')) == 1
    assert officer.post('/officer/programs/1/restore', data={'csrf_token': 'test-csrf'}).status_code == 302
    assert db.client(None).get('/programs/6B06101').status_code == 200


def test_application_cannot_start_from_stale_catalog_after_archive(db):
    # Models another worker or an open form retaining an older catalog snapshot.
    snapshot = site.load_catalog()
    site.app.config['CATALOG_LOADER'] = lambda: snapshot
    assert db.client(3).post('/officer/programs/1/archive', data={'csrf_token': 'test-csrf'}).status_code == 302
    response = db.client().post('/programs/6B06101/apply', data={
        'csrf_token': 'test-csrf', 'ent_score': '110',
        'profile_subjects': 'Mathematics|Informatics', 'financing_plan': 'grant'})
    assert response.status_code == 404
    assert db.query('SELECT * FROM applications') == []


def test_catalog_observes_changes_made_by_another_worker(db, real_catalog):
    assert db.client(None).get('/programs/6B06101').status_code == 200
    db.query('UPDATE programs SET is_active = FALSE WHERE id = 1')
    assert db.client(None).get('/programs/6B06101').status_code == 404


@pytest.mark.parametrize('field,value', [
    ('code', '6b06101'), ('code', 'bad/code'), ('name', ''), ('name', 'a' * 201),
    ('code', '6B061999'), ('code', '6B-6101'), ('code', '6B_6101'), ('code', '6B.6101'),
    ('code', '6Б06101'), ('code', '6B 6101'), ('code', '6B0610!'), ('code', ''),
    ('name', '   '), ('duration', ''), ('language', ''), ('ects', ''),
    ('grant_score', ''), ('paid_score', ''), ('description', ''), ('description', '   '),
    ('grant_score', '141'), ('paid_score', '-1'), ('ects', '0'), ('ects', '501'),
    ('grant_score', '1.5'), ('paid_score', '９９'), ('degree', 'x' * 81),
    ('degree', 'Бакалвр'), ('degree', ''), ('ects', '241'), ('duration', 'много лет'),
    ('skills', 'Несуществующий вариант'), ('disciplines', '<script>alert(1)</script>')])
def test_invalid_program_fields_do_not_insert(db, field, value):
    data = program_form()
    data[field] = value
    assert db.client(3).post('/officer/programs/new', data=data).status_code == 400
    assert db.query('SELECT COUNT(*) AS n FROM programs', one=True)['n'] == 3


@pytest.mark.parametrize('path', ['/officer/programs/new', '/officer/programs/1/edit'])
def test_maximum_legal_cyrillic_descriptions_can_be_saved(db, path):
    data = program_form(description='я' * 8000, directions=['Информационные технологии'],
                        skills=['Программирование'], career=['Аналитик данных'], disciplines=['Математика'])
    assert db.client(3).post(path, data=data).status_code == 302
    row = db.query("SELECT * FROM programs WHERE code = '6B06199'", one=True)
    assert row['description'] == data['description'] and row['disciplines'] == 'Математика'


def test_editing_archived_program_does_not_publish_it(db):
    db.query('UPDATE programs SET is_active = FALSE WHERE id = 1')
    officer = db.client(3)
    assert 'Программа останется в архиве' in officer.get('/officer/programs/1/edit').text
    assert officer.post('/officer/programs/1/edit', data=program_form()).status_code == 302
    assert db.query('SELECT is_active FROM programs WHERE id = 1', one=True)['is_active'] is False


def test_oversized_program_form_reports_form_error(db):
    response = db.client(3).post('/officer/programs/new', data=program_form(description='x' * 400000))
    assert response.status_code == 413 and 'Форма слишком большая' in response.text
    assert 'Файл слишком большой' not in response.text


@pytest.mark.parametrize('action', ['edit', 'archive', 'restore'])
def test_missing_program_cannot_be_mutated(db, action):
    assert db.client(3).post(f'/officer/programs/99999/{action}', data=program_form()).status_code == 404


def test_concurrent_duplicate_codes_create_one_program(db):
    def create(code):
        data = program_form()
        data['code'] = code
        return db.client(3).post('/officer/programs/new', data=data)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(create, ['6B06199', '6b06199']))
    assert sorted(r.status_code for r in responses) == [302, 400]
    assert db.query("SELECT COUNT(*) AS n FROM programs WHERE lower(code) = '6b06199'", one=True)['n'] == 1


def test_queue_search_and_pagination_keep_filters(db):
    for owner, program in [(1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (2, 3)]:
        db.make_application(owner=owner, program=program)
    db.query("UPDATE applications SET status = 'Submitted', submitted_at = CURRENT_TIMESTAMP")
    officer = db.client(3)
    first = BeautifulSoup(officer.get('/officer/applications?q=Программа&status=Submitted').data, 'html.parser')
    assert len(first.select('tbody tr')) == 4
    next_link = first.select_one('.officer-queue-pagination a')['href']
    assert 'q=' in next_link and 'status=Submitted' in next_link and 'page=2' in next_link
    second = BeautifulSoup(officer.get(next_link).data, 'html.parser')
    assert len(second.select('tbody tr')) == 2
    assert len(BeautifulSoup(officer.get('/officer/applications?q=user2').data, 'html.parser').select('tbody tr')) == 3
    assert 'Заявки не найдены' in officer.get('/officer/applications?q=%25').text


@pytest.mark.parametrize('path', ['/programs?score=' + '9' * 5000,
                                   '/preference-quiz/step/4', '/applications/1/edit', '/programs/6B06102/apply'],
                         ids=['catalog', 'quiz', 'draft-edit', 'draft-create'])
def test_oversized_numeric_input_is_validation_error(db, path):
    db.make_application()
    client = db.client()
    with client.session_transaction() as session:
        session['program_selection'] = dict(area='any', combination='any', language='any')
    if path.startswith('/programs?'):
        response = client.get(path)
    else:
        response = client.post(path, data=dict(csrf_token='test-csrf', score='9' * 5000,
            ent_score='9' * 5000, profile_subjects='Mathematics|Informatics', financing_plan='grant'))
    assert response.status_code == 400


def test_officer_note_is_escaped_in_applicant_html(db):
    application_id = sent_application(db)
    decision(db.client(3), application_id, 'Under Review')
    decision(db.client(3), application_id, 'Rejected', '<script>alert(1)</script>')
    page = db.client().get(f'/applications/{application_id}/status')
    assert '<script>alert(1)</script>' not in page.text
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in page.text


def test_officer_home_is_landing_page_with_live_counts(db):
    for owner, program, status in [(1, 1, 'Draft'), (1, 2, 'Submitted'),
                                    (2, 1, 'Under Review'), (2, 2, 'Accepted')]:
        application_id = db.make_application(owner=owner, program=program)
        db.query('UPDATE applications SET status=%s WHERE id=%s', (status, application_id))
    db.query('UPDATE programs SET is_active=FALSE WHERE id=3')
    client = db.client()
    response = client.post('/login', data=dict(csrf_token='test-csrf', username='user3', password='Test-password!'))
    assert response.status_code == 302 and response.location == '/officer'
    assert client.get('/').location == '/officer'
    page = BeautifulSoup(client.get('/officer').data, 'html.parser')
    assert page.h1.get_text(strip=True) == 'Кабинет администратора'
    assert [x.get_text(strip=True) for x in page.select('[aria-labelledby=applications-title] dd')] == ['1', '1', '1']
    assert [x.get_text(strip=True) for x in page.select('[aria-labelledby=programs-title] dd')] == ['2', '1']
    assert [a['href'] for a in page.select('#site-navigation a')] == ['/officer', '/officer/applications', '/officer/programs']
    assert page.select_one('#site-navigation [aria-current=page]')['href'] == '/officer'
    assert db.client(1).get('/').status_code == 200


def test_officer_application_sections_have_separate_urls_and_access_checks(db):
    application_id = sent_application(db)
    officer = db.client(3, 'officer')
    path = f'/officer/applications/{application_id}'
    overview = BeautifulSoup(officer.get(path).data, 'html.parser')
    assert overview.select_one('button[form=decision-form]')
    assert overview.select_one('#decision-form')['action'] == path + '/decision'
    assert overview.select_one('#facts-title')
    assert not overview.select('.admissions-timeline, .admissions-list, #main-content details')
    links = [a['href'] for a in overview.select('.officer-tabs a')]
    assert links == [path, path + '?tab=history', path + '?tab=documents']
    history = BeautifulSoup(officer.get(links[1]).data, 'html.parser')
    assert len(history.select('.admissions-timeline li')) == 2
    assert not history.select('#decision-form, #facts-title, .admissions-list')
    documents = BeautifulSoup(officer.get(links[2]).data, 'html.parser')
    assert len(documents.select('.admissions-list li')) == 3
    assert not documents.select('#decision-form, #facts-title, .admissions-timeline')
    for link in links:
        response = officer.get(link)
        assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
        assert db.client(1).get(link).status_code == 403
    assert officer.get(path + '?tab=unknown').status_code == 404
