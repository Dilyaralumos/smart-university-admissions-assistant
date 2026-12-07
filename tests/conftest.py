"""Use synthetic configuration; PostgreSQL tests opt in via TEST_DATABASE_URL."""
import os

import pytest

os.environ['SECRET_KEY'] = 'pytest-only-not-for-deployment'
os.environ['DATABASE_URL'] = ''
os.environ['OPENAI_API_KEY'] = ''


def pytest_addoption(parser):
    parser.addoption('--require-postgres', action='store_true',
                     help='Fail rather than silently skip backend tests when TEST_DATABASE_URL is missing.')


def pytest_configure(config):
    if config.getoption('--require-postgres') and not os.getenv('TEST_DATABASE_URL'):
        raise pytest.UsageError('Set TEST_DATABASE_URL to a local PostgreSQL database ending in _test')
