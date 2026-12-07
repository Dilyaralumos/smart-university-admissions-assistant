"""Apply additive SQL migrations to DATABASE_URL. --demo seeds LOCAL fake accounts only."""
import argparse
import sys
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import psycopg2
from werkzeug.security import generate_password_hash
from config import Config


def migrate(conn):
    with conn, conn.cursor() as cur:
        for path in sorted((ROOT / 'migrations').glob('*.sql')):
            cur.execute(path.read_text())


def seed_demo(conn):
    # Never create demo staff accounts on a team/hosted database.
    if urlsplit(Config.DATABASE_URL).hostname not in {'localhost', '127.0.0.1', '::1'}:
        raise SystemExit('--demo is allowed only on localhost.')
    with conn, conn.cursor() as cur:
        for username, role, iin in [('demo_applicant', 'applicant', '000000000001'),
                                     ('demo_officer', 'officer', '000000000002')]:
            cur.execute('''INSERT INTO users (username, password, role, iin)
                VALUES (%s, %s, %s, %s) ON CONFLICT (username) DO NOTHING''',
                (username, generate_password_hash('Sprint5-demo!'), role, iin))
        cur.execute('SELECT COUNT(*) FROM programs')
        if cur.fetchone()[0] == 0:
            cur.execute('''INSERT INTO programs (code, name, degree, duration, language, description)
                VALUES ('6B06101', 'Информационные системы — демо', 'Бакалавр', '4 года',
                        'Английский', 'Тестовая запись для демонстрации, не официальный каталог.')''')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true')
    args = parser.parse_args()
    if not Config.DATABASE_URL:
        raise SystemExit('Set DATABASE_URL in .env first.')
    # Validate before any database writes.
    if args.demo and urlsplit(Config.DATABASE_URL).hostname not in {'localhost', '127.0.0.1', '::1'}:
        raise SystemExit('--demo is allowed only on localhost.')
    with closing(psycopg2.connect(Config.DATABASE_URL)) as conn:
        migrate(conn)
        if args.demo:
            seed_demo(conn)
    print('Database migrations applied.' + (' Local demo accounts ready.' if args.demo else ''))
