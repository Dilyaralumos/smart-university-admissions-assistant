"""Explicit administrator CLI: grant/revoke officer access; never exposed by signup."""
import argparse
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psycopg2
from config import Config


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('username')
    parser.add_argument('--revoke', action='store_true')
    args = parser.parse_args()
    role = 'applicant' if args.revoke else 'officer'
    with closing(psycopg2.connect(Config.DATABASE_URL)) as conn, conn, conn.cursor() as cur:
        cur.execute('UPDATE users SET role = %s WHERE username = %s RETURNING id', (role, args.username))
        if cur.fetchone() is None:
            raise SystemExit('Account not found. Register the account first.')
    print('Role updated. Sign in again to refresh the navigation menu.')
