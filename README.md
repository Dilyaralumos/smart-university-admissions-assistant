# Smart University Admissions Assistant

**Live website:** https://web-production-03f245ca.up.railway.app

A student project for SDU University admissions, built with Flask and PostgreSQL.
This repository contains the Sprint 6 application and Railway deployment setup.
It is an educational project, not an official university admissions service.

## Features

- Browse, filter and compare degree programs; find programs using admission preferences.
- Applicant accounts, document uploads, application submission and status history.
- A separate admissions officer dashboard with an application queue and decision notes.
- Program creation, editing, archiving and restoration.
- Form validation, CSRF protection and role-based access control.
- An optional AI assistant grounded in indexed SDU materials. It requires a separately configured OpenAI API key and knowledge index.

## Project structure

| Path | Purpose |
| --- | --- |
| `app.py`, `application_routes.py` | Flask routes, accounts, catalog and applications |
| `chat_routes.py`, `services/` | Chat, admissions logic and supporting services |
| `templates/`, `static/` | Server-rendered pages, CSS and JavaScript |
| `migrations/` | Repeatable PostgreSQL schema migrations |
| `data/programs.seed.json` | Initial public program catalog |
| `tests/` | Unit, PostgreSQL integration and deployment checks |
| `Dockerfile`, `wsgi.py`, `gunicorn.conf.py` | Production server configuration |
| `scripts/start_production.py` | Startup validation, migrations and initial catalog import |

## Local setup

Use Python 3.11 or newer and a running PostgreSQL database. The deployment image uses Python 3.14.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-production.txt -r requirements-dev.txt
cp .env.example .env
```

Set `SECRET_KEY` to a long random value and `DATABASE_URL` to your own PostgreSQL connection string in `.env`.
Keep `SESSION_COOKIE_SECURE=0` and `RAILWAY_PROXY=0` when using plain HTTP locally.

```bash
python scripts/setup_database.py
python app.py
```

Open http://127.0.0.1:5001. To prepare synthetic local demonstration accounts, use
`python scripts/setup_database.py --demo`; this option is restricted to localhost.
To grant officer access to your own registered account:

```bash
python scripts/set_officer.py YOUR_REGISTERED_USERNAME
```

Sign out and sign in again after changing the role.

## Tests

PostgreSQL tests require a separate local database with a name ending in `_test`.
They create temporary schemas and synthetic records, then remove those schemas.

```bash
export TEST_DATABASE_URL=postgresql://localhost/sdu_admissions_test
python -m pytest --require-postgres tests -q
```

Before the initial deployment, **157 tests passed**, including two real Gunicorn
starts checking that application records and uploaded files survive a restart.
The AI integration tests use mocks and do not make billable API calls.

## Deployment

The website runs on Railway with PostgreSQL on Neon. Configure secrets through the
hosting dashboard, attach a persistent volume at `/data`, and deploy the Dockerfile.
Set `DATABASE_URL`, a random `SECRET_KEY` (at least 32 characters),
`SESSION_COOKIE_SECURE=1`, `RAILWAY_PROXY=1`, `DATA_DIR=/data` and
`KNOWLEDGE_DIR=/data/knowledge`. Health check: `/test-db`.

The Docker entry point applies migrations and imports the initial catalog only
when the programs table is empty. Existing staff edits, archives and applicant
records are preserved. Gunicorn runs one process with four threads; uploaded
files and chat state use the persistent volume. Scaling to multiple processes
requires shared rate-limit storage and a review of file/state storage.

`.env`, API keys, database dumps, user documents, chat databases and virtual
environments are excluded from version control. Only the public catalog seed is included.
