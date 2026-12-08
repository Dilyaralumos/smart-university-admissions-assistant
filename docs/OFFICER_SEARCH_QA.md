# Officer search, navigation and selection limits

## Implemented behaviour

- Additional program details allow **up to five selections per group**: directions, skills, career opportunities and disciplines. Groups remain optional. The counter includes selections hidden by the choice filter. Selecting five disables unchecked options; unchecking one enables them again.
- The server enforces the same limit on both creation and editing. Invalid requests do not change PostgreSQL records. Existing records with more than five selections are displayed without silently deleting information; the officer must reduce the selection before saving.
- Application and program searches update after a 250 ms pause in typing. Changing application status also updates the results. The regular Find button and GET forms remain usable without JavaScript.
- Application search accepts a complete application number or a part of a program name, program code or applicant username. A query consisting only of digits (up to ten digits) searches the exact application number. Russian, Kazakh and Latin case differences are handled. `%`, `_`, `!` and backslashes are treated literally.
- Opening an application preserves the search, status filter and queue page in its URL. The explicit **Back to applications** link, parent breadcrumb, tabs and decision submission preserve that context. A direct application link returns to the unfiltered queue. Home remains a separate breadcrumb.
- Typing replaces the current browser history entry; it does not create an entry for every letter. Pagination creates history entries, so browser Back/Forward returns between queue pages. Returning from a detail page restores the filtered list. The queue clamps a page that no longer exists after a decision.
- Aborted or older search responses cannot overwrite newer results. A network error displays a retry message. Each request still checks the officer role in PostgreSQL.

## Automated tests

Verified on 8 December 2026: **226 tests passed, 0 failures, 0 skips**, including six real-browser scenarios. The six browser scenarios were also rerun successfully after the final mobile layout adjustment. This adds 41 tests to the previous 185-test suite.

`tests/test_officer_search_limits.py` tests selection limits, unchanged data after rejected saves, search matching, filters, pagination, direct links, breadcrumbs, tabs, decision redirects and access control against a real local PostgreSQL database.

`tests/test_officer_browser.py` runs six browser scenarios:

1. Live search, status filtering, pagination, browser Back/Forward, detail tabs, return links, reload and empty results.
2. Rapidly changing queries, an aborted older request, a simulated server error and a successful retry.
3. Five selections, filtering the options, disabling a sixth selection and unchecking to choose another option.
4. The application queue at a 390 px mobile viewport, including page two, and live program search.
5. Search, pagination and return links with JavaScript disabled.
6. Saving an application decision and returning to the same filtered page with an updated total.

Tests use synthetic applicants and temporary database schemas. They never modify the hosted database. Browser sessions use separate temporary profiles. Screenshots demonstrate layout, while database assertions verify persistence and rejection of invalid writes.

## Run the checks

Run from the project directory with a local PostgreSQL database whose name ends in `_test`:

```bash
python -m pip install -r requirements-browser.txt
python -m playwright install chromium
TEST_DATABASE_URL=postgresql://127.0.0.1:55435/sdu_sprint5_test \
RUN_BROWSER_TESTS=1 \
BROWSER_ARTIFACTS_DIR=test-results/officer-ui \
python -m pytest --require-postgres tests -q \
  --junitxml=test-results/officer-search-limits.xml
```

Use the address and port of your own **local test database**. Alternatively, set `BROWSER_EXECUTABLE_PATH` to an installed Chrome executable. Without `RUN_BROWSER_TESTS=1`, the six browser tests are explicitly skipped; this is not a complete UI verification run.

## Demonstration for the teacher

1. Open **Program management → Add program → Additional details**. Select five skills. Show “5 out of 5”, the disabled sixth option and the effect of removing one selection. Screenshot: `program-selection-limit.png`.
2. Open **Applicant applications**. Type a fragment of a program name without pressing Enter. Select a status, then open page two. Show that the table and count update. Screenshot: `applications-desktop.png`.
3. Open a result, switch to **Status history** and **Documents**, then click **Back to applications**. Show the same search, status and page. Home should only open when its own link is clicked. Screenshot: `application-documents.png`.
4. Repeat using the browser Back and Forward buttons. Reload the queue and show that the URL retains its filters. If a decision removes the last result on a page, the queue uses the last available page.
5. Enter a query with no matches. Show the empty state and Reset. Screenshot: `applications-empty.png`.
6. Show the 390 px layout with both pagination buttons visible and no horizontal overflow. Screenshot: `applications-mobile.png`.

## Suggested defence answer

“We tested the changes at two levels. Our PostgreSQL integration tests verify that only valid selections are saved and that searches, filters and navigation parameters behave correctly. Our browser tests exercise typing without Enter, page navigation, Back and Forward, tabs, decision submission, network errors and the mobile layout. We also tested the normal form flow with JavaScript disabled. The tests use synthetic data in isolated local schemas, so the live applicants are not affected. The saved screenshots show how the queue looks with multiple results, no results and on a narrow screen.”

The automated browser run covers Chrome/Chromium at desktop and mobile viewport sizes; it does not claim testing on physical phones or every browser.

## Saved screenshots (synthetic test data)

- [Desktop application queue](screenshots/officer-search/applications-desktop.png)
- [Mobile queue, page two](screenshots/officer-search/applications-mobile.png)
- [Application tabs and return link](screenshots/officer-search/application-documents.png)
- [No matching applications](screenshots/officer-search/applications-empty.png)
- [Five selected skills](screenshots/officer-search/program-selection-limit.png)
