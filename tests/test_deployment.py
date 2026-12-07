"""Deployment checks use only temporary files and isolated local test schemas."""
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import closing

import pytest
import requests
from werkzeug.test import Client
from werkzeug.wrappers import Request, Response

import app as site
from config import BASE_DIR, Config
from scripts.start_production import seed_empty_catalog, validate_settings
from tests.test_applications import db
from werkzeug.middleware.proxy_fix import ProxyFix
from wsgi import RailwayClientAddress


def valid_config(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, 'SECRET_KEY', 'test-production-key-' * 3)
    monkeypatch.setattr(Config, 'DATABASE_URL', 'postgresql://localhost/example_test')
    monkeypatch.setattr(Config, 'SESSION_COOKIE_SECURE', True)
    monkeypatch.setattr(Config, 'DATA_DIR', tmp_path)
    monkeypatch.delenv('RAILWAY_ENVIRONMENT_ID', raising=False)


@pytest.mark.parametrize('secret', ['', 'short', 'replace-with-a-long-random-string'])
def test_startup_rejects_weak_or_placeholder_secret(monkeypatch, tmp_path, secret):
    valid_config(monkeypatch, tmp_path)
    monkeypatch.setattr(Config, 'SECRET_KEY', secret)
    with pytest.raises(RuntimeError, match='SECRET_KEY'):
        validate_settings()


def test_railway_requires_the_actual_persistent_mount(monkeypatch, tmp_path):
    valid_config(monkeypatch, tmp_path)
    monkeypatch.setenv('RAILWAY_ENVIRONMENT_ID', 'test-environment')
    monkeypatch.delenv('RAILWAY_VOLUME_MOUNT_PATH', raising=False)
    with pytest.raises(RuntimeError, match='persistent volume'):
        validate_settings()
    monkeypatch.setenv('RAILWAY_VOLUME_MOUNT_PATH', str(tmp_path))
    validate_settings()


def test_production_requires_secure_cookies(monkeypatch, tmp_path):
    valid_config(monkeypatch, tmp_path)
    monkeypatch.setattr(Config, 'SESSION_COOKIE_SECURE', False)
    with pytest.raises(RuntimeError, match='HTTPS'):
        validate_settings()


def test_proxy_uses_railway_ip_and_ignores_forwarded_host_and_chain():
    @Request.application
    def echo(request):
        return Response(json.dumps([request.remote_addr, request.scheme, request.host]))

    client = Client(RailwayClientAddress(ProxyFix(echo, x_for=0, x_proto=1,
                                                x_host=0, x_port=0, x_prefix=0)))
    response = client.get('/', headers={'Host': 'site.example', 'X-Real-IP': '203.0.113.7',
        'X-Forwarded-For': 'spoofed, 198.51.100.1', 'X-Forwarded-Host': 'attacker.example',
        'X-Forwarded-Proto': 'https'})
    assert json.loads(response.text) == ['203.0.113.7', 'https', 'site.example']
    response = client.get('/', headers={'X-Real-IP': 'invalid, ip'},
                          environ_overrides={'REMOTE_ADDR': '127.0.0.1'})
    assert json.loads(response.text)[0] == '127.0.0.1'


def test_seed_is_repeatable_and_preserves_staff_edits(db):
    # db is an isolated disposable schema containing only synthetic rows.
    db.query('DELETE FROM programs')
    with closing(site.get_db_connection()) as conn:
        assert seed_empty_catalog(conn) == 20
        assert seed_empty_catalog(conn) == 0
    program = db.query('SELECT id FROM programs ORDER BY id LIMIT 1', one=True)
    db.query("UPDATE programs SET name='Staff edit', is_active=FALSE WHERE id=%s", (program['id'],))
    with closing(site.get_db_connection()) as conn:
        assert seed_empty_catalog(conn) == 0
    assert db.query('SELECT name,is_active FROM programs WHERE id=%s', (program['id'],), one=True) == {
        'name': 'Staff edit', 'is_active': False}
    assert db.query('SELECT COUNT(*) AS n FROM users', one=True)['n'] == 3


def test_production_server_restarts_without_losing_records_or_files(db, tmp_path):
    application_id = db.make_application()
    document = db.make_document(application_id)
    persistent = tmp_path / 'persistent'
    uploads = persistent / 'uploads'
    uploads.mkdir(parents=True)
    content = (db.folder / document['stored_filename']).read_bytes()
    (uploads / document['stored_filename']).write_bytes(content)
    with closing(site.get_db_connection()) as conn:
        dsn = conn.dsn
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    env = dict(os.environ, DATABASE_URL=dsn, SECRET_KEY='test-production-key-' * 3,
               SESSION_COOKIE_SECURE='1', DATA_DIR=str(persistent),
               KNOWLEDGE_DIR=str(persistent / 'knowledge'), PORT=str(port),
               RAILWAY_PROXY='1', OPENAI_API_KEY='')
    env.pop('RAILWAY_ENVIRONMENT_ID', None)
    for run in range(2):
        with (tmp_path / f'gunicorn-{run}.log').open('w') as log:
            process = subprocess.Popen([sys.executable, '-m', 'scripts.start_production'],
                                       cwd=BASE_DIR, env=env, stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        pytest.fail('Production process exited; inspect captured local Gunicorn log.')
                    try:
                        response = requests.get(f'http://127.0.0.1:{port}/test-db', timeout=1)
                        if response.status_code == 200:
                            break
                    except requests.ConnectionError:
                        pass
                    time.sleep(0.1)
                else:
                    pytest.fail('Production server did not become healthy within 20 seconds.')
                for path in ['/', '/programs', '/login']:
                    response = requests.get(f'http://127.0.0.1:{port}{path}', timeout=5,
                                            headers={'X-Forwarded-Proto': 'https', 'X-Real-IP': '203.0.113.7'})
                    assert response.status_code == 200
                assert 'Secure' in response.headers.get('Set-Cookie', '')
                assert db.query('SELECT id FROM applications WHERE id=%s', (application_id,), one=True)
                assert (uploads / document['stored_filename']).read_bytes() == content
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
