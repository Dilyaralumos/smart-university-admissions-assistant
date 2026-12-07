"""Show real Flask writes and PostgreSQL reads in an isolated demo schema.

Requires TEST_DATABASE_URL pointing to LOCAL PostgreSQL, database ending _test.
--pause waits before submission; --keep keeps synthetic rows for pgAdmin.
Application creation, upload, login and submission use actual Flask handlers.
"""
import argparse
from contextlib import closing
import io
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor
from bs4 import BeautifulSoup
from werkzeug.security import generate_password_hash


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pause', action='store_true')
    parser.add_argument('--keep', action='store_true')
    args = parser.parse_args()
    url = os.getenv('TEST_DATABASE_URL', '')
    address = urlsplit(url)
    if address.hostname not in {'localhost', '127.0.0.1', '::1'} or not address.path.endswith('_test'):
        raise SystemExit('Set TEST_DATABASE_URL to localhost and a database ending in _test.')

    # Never load real connection settings or call the model from this demo.
    os.environ['SECRET_KEY'] = 'synthetic-persistence-demo-only'
    os.environ['DATABASE_URL'] = ''
    os.environ['OPENAI_API_KEY'] = ''
    import app as site
    from scripts.setup_database import migrate

    schema = 'demo_sprint5_' + uuid.uuid4().hex[:10]
    with closing(psycopg2.connect(url)) as admin:
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))

    def connect():
        return psycopg2.connect(url, options=f'-c search_path={schema} -c timezone=UTC')

    def query(statement, parameters=()):
        with closing(connect()) as conn, conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(statement, parameters)
            return cur.fetchall() if cur.description else []

    def show(title, rows):
        print('\n' + title, flush=True)
        if not rows:
            print('(0 rows)', flush=True)
            return
        columns = list(rows[0])
        values = [[str(row[k]) if row[k] is not None else 'NULL' for k in columns] for row in rows]
        widths = [max(len(k), *(len(row[i]) for row in values)) for i, k in enumerate(columns)]
        print(' | '.join(k.ljust(w) for k, w in zip(columns, widths)))
        print('-+-'.join('-' * w for w in widths))
        for row in values:
            print(' | '.join(value.ljust(w) for value, w in zip(row, widths)))

    def require(condition, message):
        if not condition:
            raise RuntimeError(message)
        print('PASS: ' + message, flush=True)

    def token(client, path):
        response = client.get(path)
        require(response.status_code == 200, 'GET ' + path + ' -> 200')
        return BeautifulSoup(response.data, 'html.parser').select_one('input[name="csrf_token"]')['value']

    def login():
        client = site.app.test_client()
        csrf = token(client, '/login')
        response = client.post('/login', data=dict(csrf_token=csrf,
            username='persistence_demo', password='Demo-only-password!'))
        require(response.status_code == 302, 'Login uses the real Flask handler')
        return client

    def application_rows():
        return query('''SELECT id, user_id, program_id, status, submitted_at
                        FROM applications ORDER BY id''')

    print('REAL PostgreSQL + actual Flask handlers; synthetic data only.')
    print('Database:', address.path.lstrip('/'), '| schema:', schema)
    print('The website database is not modified.')
    try:
        with closing(connect()) as conn:
            migrate(conn)
        query('INSERT INTO users (username, password) VALUES (%s, %s)',
              ('persistence_demo', generate_password_hash('Demo-only-password!')))
        query("INSERT INTO programs (code, name, language) VALUES ('6B06101', 'Persistence demo', 'Английский')")
        site.get_db_connection = connect
        site.app.config['TESTING'] = True
        site.limiter.enabled = False
        with TemporaryDirectory(prefix='sdu-persistence-files-') as folder:
            site.app.config['UPLOAD_FOLDER'] = Path(folder)
            client = login()
            csrf = token(client, '/programs/6B06101/apply')
            response = client.post('/programs/6B06101/apply', data=dict(csrf_token=csrf,
                ent_score='110', profile_subjects='Mathematics|Informatics', financing_plan='grant'))
            require(response.status_code == 302, 'POST /programs/6B06101/apply creates Draft')
            application_id = application_rows()[0]['id']
            for kind in site.REQUIRED_APPLICATION_DOC_TYPES:
                response = client.post('/documents/upload', data={
                    'csrf_token': csrf, 'application_id': str(application_id), 'doc_type': kind,
                    'file': (io.BytesIO(b'%PDF-1.4\nSynthetic automated-test fixture\n%%EOF'), f'DEMO-{kind}.pdf')})
                require(response.status_code == 302, 'Upload test fixture: ' + kind)
            show('BEFORE submission: SELECT from applications', application_rows())
            show('BEFORE submission: SELECT from application_status_events', query('SELECT * FROM application_status_events'))
            if args.pause:
                print(f'pgAdmin: SELECT id, status, submitted_at FROM {schema}.applications;')
                input('Take the BEFORE screenshot. Press Enter to submit through Flask... ')
            response = client.post(f'/applications/{application_id}/submit',
                data={'csrf_token': csrf, 'confirm': 'yes'})
            require(response.status_code == 302, 'POST /applications/<id>/submit -> 302')
            rows = application_rows()
            require(rows[0]['status'] == 'Submitted' and rows[0]['submitted_at'] is not None,
                    'A new connection reads Submitted and a saved timestamp')
            show('AFTER submission: SELECT from applications', rows)
            event_query = 'SELECT application_id, status, actor_id, occurred_at FROM application_status_events ORDER BY id'
            show('AFTER submission: SELECT from application_status_events', query(event_query))
            show('Saved document metadata', query('SELECT id, doc_type, original_filename, file_size FROM documents ORDER BY id'))
            client.post(f'/applications/{application_id}/submit', data={'csrf_token': csrf, 'confirm': 'yes'})
            require(len(query(event_query)) == 1, 'Repeated submission does not duplicate the event')
            fresh_client = login()
            response = fresh_client.get(f'/applications/{application_id}/status')
            require(response.status_code == 200 and 'Отправлена' in response.text,
                    'A fresh browser session reads the saved status')
        if args.keep:
            print('\nThe synthetic DATABASE ROWS remain after this Python process exits.')
            print('Temporary file fixtures have been removed; retained document rows are metadata only.')
            print('In pgAdmin select database:', address.path.lstrip('/'))
            print(f'SELECT id, status, submitted_at FROM {schema}.applications;')
            print(f'SELECT application_id, status, actor_id FROM {schema}.application_status_events;')
    finally:
        if not args.keep:
            with closing(psycopg2.connect(url)) as admin:
                admin.autocommit = True
                with admin.cursor() as cur:
                    cur.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
            print('\nTemporary schema removed. Use --keep to inspect rows afterwards.')


if __name__ == '__main__':
    main()
