"""Real PostgreSQL integration tests, isolated schemas, synthetic users and files."""
import io
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace
from urllib.parse import urlsplit

import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor
import pytest
from werkzeug.security import generate_password_hash

import app as site
from scripts.setup_database import migrate
from services.catalog import normalize_programs


@pytest.fixture
def db(tmp_path, monkeypatch):
    url = os.getenv('TEST_DATABASE_URL')
    if not url:
        pytest.skip('Set TEST_DATABASE_URL to a local PostgreSQL database ending in _test')
    parsed = urlsplit(url)
    if parsed.hostname not in {'127.0.0.1', 'localhost', '::1'} or not parsed.path.endswith('_test'):
        pytest.fail('Tests require a LOCAL database with name ending in _test')
    schema = 'test_' + uuid.uuid4().hex
    with closing(psycopg2.connect(url)) as admin:
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))

    def connect():
        return psycopg2.connect(url, options=f'-c search_path={schema} -c timezone=UTC')

    def query(statement, args=(), one=False):
        with closing(connect()) as conn, conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(statement, args)
            return (cur.fetchone() if one else cur.fetchall()) if cur.description else None

    def make_application(owner=1, program=1, complete=False):
        row = query('''INSERT INTO applications (user_id, program_id, ent_score, profile_subjects, financing_plan)
            VALUES (%s, %s, 110, 'Mathematics|Informatics', 'grant') RETURNING id''', (owner, program), one=True)
        if complete:
            for kind in site.REQUIRED_APPLICATION_DOC_TYPES:
                make_document(row['id'], owner, kind)
        return row['id']

    def make_document(application_id=None, owner=1, kind='identity', legacy=False):
        name = uuid.uuid4().hex + '.pdf'
        content = b'%PDF-1.4\nSynthetic test document\n%%EOF'
        (tmp_path / name).write_bytes(content)
        doc = query('''INSERT INTO documents (user_id, application_id, doc_type, original_filename,
            stored_filename, content_type, file_size)
            VALUES (%s, %s, %s, %s, %s, 'application/pdf', %s) RETURNING *''',
            (owner, application_id if legacy else None, kind, kind + '.pdf', name, len(content)), one=True)
        if application_id is not None and not legacy:
            query('INSERT INTO application_document_links VALUES (%s, %s)', (application_id, doc['id']))
        return doc

    def client(user=1, role='applicant'):
        c = site.app.test_client()
        if user:
            with c.session_transaction() as session:
                session.update(user_id=user, username=f'user{user}', role=role, form_csrf='test-csrf')
        return c

    try:
        with closing(connect()) as conn:
            migrate(conn)
            migrate(conn)  # Repeatability is part of installation support.
        hashed = generate_password_hash('Test-password!')
        for user in range(1, 4):
            query('INSERT INTO users (username, password, role) VALUES (%s, %s, %s)',
                  (f'user{user}', hashed, 'officer' if user == 3 else 'applicant'))
        for code in ['6B06101', '6B06102', '6B06103']:
            query("INSERT INTO programs (code, name, language) VALUES (%s, %s, 'Английский')",
                  (code, 'Программа ' + code))
        monkeypatch.setattr(site, 'get_db_connection', connect)
        monkeypatch.setitem(site.app.config, 'TESTING', True)
        monkeypatch.setitem(site.app.config, 'UPLOAD_FOLDER', tmp_path)
        monkeypatch.setitem(site.app.config, 'CATALOG_LOADER', lambda: normalize_programs(query('SELECT * FROM programs WHERE is_active IS TRUE')))
        monkeypatch.setattr(site.limiter, 'enabled', False)
        yield SimpleNamespace(query=query, make_application=make_application, make_document=make_document,
                              client=client, folder=tmp_path)
    finally:
        with closing(psycopg2.connect(url)) as admin:
            admin.autocommit = True
            with admin.cursor() as cur:
                cur.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def submit(client, application_id, **overrides):
    return client.post(f'/applications/{application_id}/submit',
                       data={'csrf_token': 'test-csrf', 'confirm': 'yes', **overrides})


def upload(client, application_id=None, content=b'%PDF-1.4\nTest\n%%EOF', filename='test.pdf', **overrides):
    data = {'csrf_token': 'test-csrf', 'doc_type': 'identity', 'file': (io.BytesIO(content), filename)}
    if application_id is not None:
        data['application_id'] = str(application_id)
    return client.post('/documents/upload', data={**data, **overrides})


@pytest.mark.parametrize('path', ['/applications', '/documents/upload', '/applications/1/submit',
    '/applications/1/status', '/officer/applications', '/officer/applications/1/documents/1'])
def test_guests_must_sign_in(db, path):
    response = db.client(None).get(path)
    assert response.status_code == 302 and response.location.endswith('/login')


def test_sprint4_start_checklist_upload_and_reuse_work(db):
    client = db.client()
    response = client.post('/programs/6B06101/apply', data=dict(csrf_token='test-csrf',
        ent_score='110', profile_subjects='Mathematics|Informatics', financing_plan='grant'))
    assert response.status_code == 302
    application_id = db.query('SELECT id FROM applications', one=True)['id']
    for url in ['/documents/upload', f'/documents/upload?application_id={application_id}', response.location]:
        assert client.get(url).status_code == 200
    response = upload(client, application_id)
    assert response.status_code == 302 and 'application' in response.location
    assert 'test.pdf' in client.get(response.location).text
    doc = db.query('SELECT * FROM documents', one=True)
    assert (db.folder / doc['stored_filename']).is_file()
    other = db.make_application(program=2)
    assert client.post(f'/applications/{other}/attach-document',
        data={'csrf_token': 'test-csrf', 'document_id': doc['id']}).status_code == 302
    assert db.query('SELECT COUNT(*) AS n FROM application_document_links', one=True)['n'] == 2


@pytest.mark.parametrize('content,filename', [(b'bad', 'bad.pdf'), (b'%PDF-1.4', 'bad.exe'), (b'', 'empty.pdf')])
def test_invalid_upload_keeps_application_context(db, content, filename):
    application_id = db.make_application()
    response = upload(db.client(), application_id, content, filename)
    assert response.status_code == 302 and f'application_id={application_id}' in response.location
    assert db.query('SELECT * FROM documents') == []
    assert list(db.folder.iterdir()) == []


def test_oversized_upload_is_readable_413(db, monkeypatch):
    monkeypatch.setitem(site.app.config, 'MAX_UPLOAD_SIZE', 1024)
    response = upload(db.client(), content=b'%PDF-' + b'x' * 100000)
    assert response.status_code == 413 and 'Файл слишком большой' in response.text
    assert db.query('SELECT * FROM documents') == []


def test_submission_requires_complete_checklist_confirmation_and_csrf(db):
    application_id = db.make_application()
    client = db.client()
    assert client.get(f'/applications/{application_id}/submit').status_code == 200
    response = submit(client, application_id)
    assert response.status_code == 400 and 'Аттестат' in response.text
    for kind in site.REQUIRED_APPLICATION_DOC_TYPES:
        db.make_document(application_id, kind=kind)
    assert submit(client, application_id, confirm='').status_code == 400
    assert submit(client, application_id, csrf_token='wrong').status_code == 400
    assert db.query('SELECT status FROM applications', one=True)['status'] == 'Draft'
    assert db.query('SELECT * FROM application_status_events') == []


@pytest.mark.parametrize('problem', ['missing-file', 'rejected', 'size-mismatch', 'foreign-owner',
    'missing-score', 'missing-financing', 'missing-subjects'])
def test_incomplete_or_invalid_data_cannot_be_submitted(db, problem):
    application_id = db.make_application(complete=True)
    doc = db.query("SELECT * FROM documents WHERE doc_type = 'identity'", one=True)
    if problem == 'missing-file':
        (db.folder / doc['stored_filename']).unlink()
    elif problem == 'size-mismatch':
        (db.folder / doc['stored_filename']).write_bytes(b'%PDF-truncated')
    elif problem == 'rejected':
        db.query("UPDATE documents SET status = 'rejected' WHERE id = %s", (doc['id'],))
    elif problem == 'foreign-owner':
        db.query('UPDATE documents SET user_id = 2 WHERE id = %s', (doc['id'],))
    elif problem == 'missing-score':
        db.query('UPDATE applications SET ent_score = NULL')
    elif problem == 'missing-financing':
        db.query('UPDATE applications SET financing_plan = NULL')
    else:
        db.query('UPDATE applications SET profile_subjects = NULL')
    assert submit(db.client(), application_id).status_code == 400
    assert db.query('SELECT status FROM applications', one=True)['status'] == 'Draft'


def test_submit_status_and_retries_are_persistent_and_idempotent(db):
    application_id = db.make_application(complete=True)
    client = db.client()
    for _ in range(2):
        response = submit(client, application_id)
        assert response.status_code == 302 and response.location.endswith('/status')
    row = db.query('SELECT * FROM applications', one=True)
    assert row['status'] == 'Submitted' and row['submitted_at'] is not None
    assert len(db.query('SELECT * FROM application_status_events')) == 1
    page = db.client().get(response.location)
    assert page.status_code == 200 and 'Отправлена' in page.text and 'Что дальше' in page.text
    assert 'no-store' in page.headers['Cache-Control']
    assert f'/applications/{application_id}/status' in client.get('/applications').text
    assert client.get(f'/applications/{application_id}').location == response.location


def test_simultaneous_submissions_create_one_event(db):
    application_id = db.make_application(complete=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: submit(db.client(), application_id), range(2)))
    assert [r.status_code for r in responses] == [302, 302]
    assert len(db.query('SELECT * FROM application_status_events')) == 1


def test_applicants_cannot_access_other_applications_or_documents(db):
    application_id = db.make_application(complete=True)
    doc = db.query('SELECT id FROM documents LIMIT 1', one=True)
    stranger = db.client(2)
    for path in [f'/applications/{application_id}', f'/applications/{application_id}/status',
                 f'/applications/{application_id}/submit', f'/documents/{doc["id"]}/download']:
        assert stranger.get(path).status_code == 404
    assert submit(stranger, application_id).status_code == 404
    assert stranger.post(f'/documents/{doc["id"]}/delete', data={'csrf_token': 'test-csrf'}).status_code == 404
    assert upload(stranger, application_id).status_code == 404


def test_submission_freezes_documents_including_reuse(db):
    application_id = db.make_application(complete=True)
    other = db.make_application(program=2)
    doc = db.query('SELECT * FROM documents LIMIT 1', one=True)
    db.query('INSERT INTO application_document_links VALUES (%s, %s)', (other, doc['id']))
    client = db.client()
    submit(client, application_id)
    assert client.post(f'/documents/{doc["id"]}/delete', data={'csrf_token': 'test-csrf'}).status_code == 409
    assert client.post(f'/applications/{application_id}/attach-document',
        data={'csrf_token': 'test-csrf', 'document_id': doc['id']}).status_code == 409
    assert upload(client, application_id).status_code == 409
    assert client.get(f'/documents/upload?application_id={application_id}').status_code == 409
    assert (db.folder / doc['stored_filename']).is_file()
    assert 'удаление недоступно' in client.get('/documents').text
    assert client.get(f'/documents/{doc["id"]}/download').status_code == 200


def test_legacy_direct_links_are_valid_and_locked(db):
    application_id = db.make_application()
    for kind in site.REQUIRED_APPLICATION_DOC_TYPES:
        doc = db.make_document(application_id, kind=kind, legacy=True)
    assert submit(db.client(), application_id).status_code == 302
    assert db.client().post(f'/documents/{doc["id"]}/delete', data={'csrf_token': 'test-csrf'}).status_code == 409


def test_draft_file_can_be_deleted_but_requires_csrf(db):
    application_id = db.make_application(complete=True)
    doc = db.query('SELECT * FROM documents LIMIT 1', one=True)
    client = db.client()
    assert client.post(f'/documents/{doc["id"]}/delete').status_code == 400
    assert client.post(f'/documents/{doc["id"]}/delete', data={'csrf_token': 'test-csrf'}).status_code == 302
    assert not (db.folder / doc['stored_filename']).exists()
    assert submit(client, application_id).status_code == 400


def test_concurrent_delete_and_submission_never_break_completed_application(db):
    application_id = db.make_application(complete=True)
    doc = db.query('SELECT * FROM documents LIMIT 1', one=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        sending = pool.submit(submit, db.client(), application_id)
        deleting = pool.submit(lambda: db.client().post(f'/documents/{doc["id"]}/delete', data={'csrf_token': 'test-csrf'}))
        results = (sending.result().status_code, deleting.result().status_code)
    assert results in {(302, 409), (400, 302)}
    row = db.query('SELECT status FROM applications', one=True)
    assert (row['status'] == 'Submitted') == (db.folder / doc['stored_filename']).exists()


def test_officer_reads_only_submitted_applications_and_their_documents(db):
    application_id = db.make_application(complete=True)
    draft = db.make_application(owner=2, program=2, complete=True)
    doc = db.query('SELECT id FROM documents WHERE user_id = 1 LIMIT 1', one=True)
    foreign_doc = db.query('SELECT id FROM documents WHERE user_id = 2 LIMIT 1', one=True)
    submit(db.client(), application_id)
    officer = db.client(3, 'officer')
    page = officer.get('/officer/applications')
    assert page.status_code == 200
    assert f'href="/officer/applications/{application_id}"' in page.text
    assert f'href="/officer/applications/{draft}"' not in page.text
    assert officer.get(f'/officer/applications/{application_id}').status_code == 200
    download = officer.get(f'/officer/applications/{application_id}/documents/{doc["id"]}')
    assert download.status_code == 200 and download.data.startswith(b'%PDF-')
    assert download.headers['Content-Disposition'].startswith('attachment')
    assert 'no-store' in download.headers['Cache-Control']
    assert officer.get(f'/officer/applications/{draft}').status_code == 404
    assert officer.get(f'/officer/applications/{draft}/documents/{foreign_doc["id"]}').status_code == 404
    assert officer.get(f'/officer/applications/{application_id}/documents/{foreign_doc["id"]}').status_code == 404
    assert officer.post(f'/officer/applications/{application_id}', data={'status': 'Accepted'}).status_code == 405
    assert db.query('SELECT status FROM applications WHERE id = %s', (application_id,), one=True)['status'] == 'Submitted'
    empty_page = officer.get('/officer/applications?status=Accepted')
    assert empty_page.status_code == 200 and 'Заявки не найдены' in empty_page.text
    assert f'href="/officer/applications/{application_id}"' not in empty_page.text
    assert officer.get('/officer/applications?status=Draft').status_code == 400
    assert officer.get('/officer/applications?page=-1').status_code == 400


def test_forged_session_role_and_revoked_role_do_not_grant_access(db):
    for client in [db.client(1, 'officer'), db.client(2, 'officer')]:
        for path in ['/officer/applications', '/officer/applications/1', '/officer/applications/1/documents/1']:
            assert client.get(path).status_code == 403
    officer = db.client(3, 'officer')
    assert officer.get('/officer/applications').status_code == 200
    db.query("UPDATE users SET role = 'applicant' WHERE id = 3")
    assert officer.get('/officer/applications').status_code == 403


def test_login_menu_and_signup_cannot_assign_officer(db):
    client = db.client()
    response = client.post('/login', data={'csrf_token': 'test-csrf', 'username': 'user3', 'password': 'Test-password!'})
    assert response.status_code == 302
    assert '/officer/applications' in client.get('/', follow_redirects=True).text
    response = client.post('/signup', data={'csrf_token': 'test-csrf', 'username': 'newstudent',
        'password': 'Test-password!', 'iin': '000000000004', 'role': 'officer'})
    assert response.status_code == 302
    assert db.query("SELECT role FROM users WHERE username = 'newstudent'", one=True)['role'] == 'applicant'
    assert client.get('/officer/applications').status_code == 403


def test_missing_file_is_visible_to_officer_and_cannot_download(db):
    application_id = db.make_application(complete=True)
    submit(db.client(), application_id)
    doc = db.query('SELECT * FROM documents LIMIT 1', one=True)
    (db.folder / doc['stored_filename']).unlink()
    officer = db.client(3)
    assert 'Файл недоступен' in officer.get(f'/officer/applications/{application_id}?tab=documents').text
    assert officer.get(f'/officer/applications/{application_id}/documents/{doc["id"]}').status_code == 404


def test_draft_edit_validates_owner_and_cannot_change_submitted_data(db):
    application_id = db.make_application(complete=True)
    client = db.client()
    path = f'/applications/{application_id}/edit'
    values = dict(csrf_token='test-csrf', ent_score='125', profile_subjects='Mathematics|Informatics', financing_plan='paid')
    assert client.get(path).status_code == 200
    assert db.client(2).get(path).status_code == 404
    assert client.post(path, data={**values, 'csrf_token': ''}).status_code == 400
    assert client.post(path, data={**values, 'ent_score': '141'}).status_code == 400
    assert client.post(path, data=values).status_code == 302
    row = db.query('SELECT * FROM applications', one=True)
    assert row['ent_score'] == 125 and row['financing_plan'] == 'paid'
    submit(client, application_id)
    assert client.get(path).status_code == 409
    assert client.post(path, data={**values, 'ent_score': '140'}).status_code == 409
    assert db.query('SELECT ent_score FROM applications', one=True)['ent_score'] == 125

