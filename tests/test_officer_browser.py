"""Real browser checks, opt in with RUN_BROWSER_TESTS=1 (see docs/OFFICER_SEARCH_QA.md)."""
import os
import re
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest
from werkzeug.serving import make_server

import app as site
from test_applications import db
from test_officer_search_limits import queue

pytestmark = pytest.mark.skipif(os.getenv('RUN_BROWSER_TESTS') != '1', reason='Set RUN_BROWSER_TESTS=1 for real browser checks')


@pytest.fixture(scope='module')
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        executable = os.getenv('BROWSER_EXECUTABLE_PATH')
        browser = playwright.chromium.launch(headless=True, **({'executable_path': executable} if executable else {}))
        yield browser
        browser.close()


@pytest.fixture
def web(db, browser):
    server = make_server('127.0.0.1', 0, site.app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f'http://127.0.0.1:{server.server_port}'
    context = browser.new_context(viewport={'width': 1440, 'height': 1000})
    cookie = site.app.session_interface.get_signing_serializer(site.app).dumps(
        {'user_id': 3, 'username': 'user3', 'role': 'officer', 'form_csrf': 'test-csrf'})
    context.add_cookies([{'name': site.app.config['SESSION_COOKIE_NAME'], 'value': cookie, 'url': origin}])
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        yield page, origin, context
        assert errors == []
    finally:
        context.close()
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def wait_results(page, total):
    from playwright.sync_api import expect
    expect(page.locator('[data-live-results]')).to_have_attribute('aria-busy', 'false')
    expect(page.locator('[data-live-results]')).to_have_attribute('data-results-total', str(total))
    expect(page.locator('[data-search-message]')).to_contain_text(f'Найдено: {total}.')


def screenshot(page, name, full_page=True):
    directory = os.getenv('BROWSER_ARTIFACTS_DIR')
    if directory:
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(path / name), full_page=full_page)


def test_live_search_status_pagination_browser_back_and_detail_return(web, queue):
    from playwright.sync_api import expect
    page, origin, _ = web
    page.goto(origin + '/officer')
    page.locator('a[href="/officer/applications"]').first.click()
    page.locator('#application-search').fill('Информа')
    wait_results(page, 9)
    page.locator('#status-filter').select_option('Submitted')
    expect(page).to_have_url(re.compile('status=Submitted'))
    page.get_by_role('link', name='Далее →').click()
    expect(page).to_have_url(re.compile('page=2'))
    page.go_back()
    expect(page).not_to_have_url(re.compile('page=2'))
    wait_results(page, 9)
    page.go_forward()
    expect(page).to_have_url(re.compile('page=2'))
    wait_results(page, 9)
    queue_url = page.url
    screenshot(page, 'applications-desktop.png')
    page.locator('tbody .text-link').first.click()
    detail_url = page.url
    page.go_back()
    expect(page).to_have_url(queue_url)
    expect(page.locator('#application-search')).to_have_value('Информа')
    expect(page.locator('#status-filter')).to_have_value('Submitted')
    page.locator('tbody .text-link').first.click()
    expect(page).to_have_url(detail_url)
    page.get_by_role('link', name='История статусов', exact=False).last.click()
    page.get_by_role('link', name='Документы', exact=False).last.click()
    screenshot(page, 'application-documents.png')
    page.locator('[data-back-to-queue]').click()
    expect(page).to_have_url(queue_url)
    page.reload()
    expect(page.locator('#status-filter')).to_have_value('Submitted')
    page.locator('#application-search').fill('не существует')
    wait_results(page, 0)
    expect(page.get_by_role('heading', name='Заявки не найдены')).to_be_visible()
    screenshot(page, 'applications-empty.png')
    page.locator('[data-search-reset]').click()
    wait_results(page, 9)
    expect(page.locator('#status-filter')).to_have_value('')
    page.locator('#application-search').fill('Абитуриент3')
    wait_results(page, 1)


def test_live_search_races_errors_and_retry(web, queue):
    from playwright.sync_api import expect
    page, origin, _ = web
    page.goto(origin + '/officer/applications')
    pending = []
    def intercept(route):
        query = parse_qs(urlsplit(route.request.url).query).get('q', [''])[0]
        if query == 'Абитуриент0':
            pending.append(route)
        elif query == 'ошибка':
            route.fulfill(status=503, body='Temporary test failure')
        else:
            route.continue_()
    page.route('**/officer/applications?*', intercept)
    page.locator('#application-search').fill('Абитуриент0')
    with page.expect_request(lambda req: 'q=' in req.url):
        page.get_by_role('button', name='Найти', exact=True).click()
    page.locator('#application-search').fill('Абитуриент1')
    wait_results(page, 1)
    expect(page.locator('tbody')).to_contain_text('Абитуриент1')
    for route in pending:
        route.abort()
    expect(page.locator('tbody')).to_contain_text('Абитуриент1')
    page.locator('#application-search').fill('ошибка')
    expect(page.locator('[data-search-message]')).to_contain_text('Не удалось')
    expect(page.locator('[data-live-results]')).to_have_attribute('aria-busy', 'false')
    page.unroute('**/officer/applications?*', intercept)
    page.get_by_role('button', name='Найти', exact=True).click()
    wait_results(page, 0)


def test_choice_limit_cannot_be_bypassed_by_filtering_and_recovers_on_uncheck(web):
    from playwright.sync_api import expect
    page, origin, _ = web
    page.goto(origin + '/officer/programs/new')
    skills = page.locator('input[name=skills]')
    for index in range(5):
        skills.nth(index).check()
    group = page.locator('[data-choice-group]').filter(has=page.locator('input[name=skills]'))
    expect(group.locator('[data-selection-count]')).to_have_text('5')
    expect(skills.nth(5)).to_be_disabled()
    last_label = skills.nth(5).get_attribute('value')
    group.locator('[data-choice-filter]').fill(last_label)
    expect(skills.nth(5)).to_be_disabled()
    group.locator('[data-choice-filter]').fill('')
    skills.nth(0).uncheck()
    expect(skills.nth(5)).to_be_enabled()
    skills.nth(5).check()
    expect(group.locator('[data-selection-count]')).to_have_text('5')
    expect(page.locator('input[name=career]').first).to_be_enabled()
    page.locator('.program-choice-section').scroll_into_view_if_needed()
    page.locator('.program-choice-section').evaluate('''section => {
        const offset = document.querySelector('.officer-page-bar').getBoundingClientRect().bottom;
        window.scrollBy({top: section.getBoundingClientRect().top - offset - 16, behavior: 'instant'});
    }''')
    page.locator('input:focus').evaluate_all('(inputs) => inputs.forEach(input => input.blur())')
    screenshot(page, 'program-selection-limit.png', full_page=False)


def test_mobile_queue_and_program_live_search(web, queue):
    from playwright.sync_api import expect
    page, origin, _ = web
    page.set_viewport_size({'width': 390, 'height': 844})
    page.goto(origin + '/officer/applications')
    page.locator('#application-search').fill('Информа')
    wait_results(page, 9)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    expect(page.locator('tbody .text-link').first).to_be_visible()
    page.get_by_role('link', name='Далее →').click()
    expect(page).to_have_url(re.compile('page=2'))
    wait_results(page, 9)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    screenshot(page, 'applications-mobile.png')
    page.locator('tbody .text-link').first.click()
    expect(page.locator('[data-back-to-queue]')).to_be_visible()
    page.locator('[data-back-to-queue]').click()
    expect(page).to_have_url(re.compile('page=2'))
    page.goto(origin + '/officer/programs')
    page.locator('#program-search').fill('6b06102')
    wait_results(page, 1)
    expect(page.locator('.program-admin-card')).to_have_count(1)
    page.locator('#program-search').fill('ничего')
    wait_results(page, 0)
    expect(page.get_by_role('heading', name='Программы не найдены')).to_be_visible()


def test_search_and_return_work_without_javascript(web, queue):
    from playwright.sync_api import expect
    _, origin, context = web
    fallback = context.browser.new_context(java_script_enabled=False)
    fallback.add_cookies(context.cookies())
    try:
        page = fallback.new_page()
        page.goto(origin + '/officer/applications')
        page.locator('#application-search').fill('Информа')
        page.get_by_role('button', name='Найти', exact=True).click()
        expect(page.locator('[data-live-results]')).to_have_attribute('data-results-total', '9')
        page.get_by_role('link', name='Далее →').click()
        queue_url = page.url
        page.locator('tbody .text-link').first.click()
        page.locator('[data-back-to-queue]').click()
        assert parse_qs(urlsplit(page.url).query) == {key: value for key, value in parse_qs(urlsplit(queue_url).query).items() if value != ['']}
    finally:
        fallback.close()


def test_saving_decision_then_returning_keeps_filters_and_updates_queue(web, queue):
    from playwright.sync_api import expect
    page, origin, _ = web
    page.goto(origin + '/officer/applications?q=Информа&status=Submitted&page=2')
    page.locator('tbody .text-link').first.click()
    page.get_by_role('button', name='Сохранить решение →').click()
    expect(page.locator('.officer-breadcrumb .admissions-status')).to_have_text('На рассмотрении')
    page.locator('[data-back-to-queue]').click()
    expect(page.locator('#status-filter')).to_have_value('Submitted')
    expect(page.locator('#application-search')).to_have_value('Информа')
    expect(page.locator('[data-live-results]')).to_have_attribute('data-results-total', '8')
    assert parse_qs(urlsplit(page.url).query)['page'] == ['2']
