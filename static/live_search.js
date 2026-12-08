(() => {
    'use strict';
    const form = document.querySelector('[data-live-search]');
    const results = document.querySelector('[data-live-results]');
    if (!form || !results) return;
    const search = form.querySelector('[name="q"]');
    const status = form.querySelector('[name="status"]');
    const reset = form.querySelector('[data-search-reset]');
    const message = document.querySelector('[data-search-message]');
    let timer;
    let controller;
    let version = 0;

    const formURL = () => {
        const url = new URL(form.action);
        if (search.value.trim()) url.searchParams.set('q', search.value.trim());
        if (status?.value) url.searchParams.set('status', status.value);
        return url;
    };
    const syncForm = url => {
        search.value = url.searchParams.get('q') || '';
        if (status) status.value = url.searchParams.get('status') || '';
    };
    const invalidate = () => {
        clearTimeout(timer);
        controller?.abort();
        version += 1;
        return version;
    };
    async function load(url, historyMode = 'replace') {
        const current = invalidate();
        controller = new AbortController();
        const requestController = controller;
        const timeout = setTimeout(() => requestController.abort(), 12000);
        results.setAttribute('aria-busy', 'true');
        message.removeAttribute('data-error');
        message.textContent = 'Ищем…';
        try {
            const response = await fetch(url, {signal: requestController.signal, cache: 'no-store'});
            if (current !== version) return;
            if (response.redirected) {
                window.location.assign(response.url);
                return;
            }
            if (!response.ok) throw new Error('Search failed');
            const document = new DOMParser().parseFromString(await response.text(), 'text/html');
            const next = document.querySelector('[data-live-results]');
            if (current !== version) return;
            if (!next) throw new Error('Missing search results');
            results.replaceChildren(...next.childNodes);
            const canonical = new URL(next.dataset.resultsUrl, window.location.origin);
            results.dataset.resultsUrl = canonical.pathname + canonical.search;
            results.dataset.resultsTotal = next.dataset.resultsTotal;
            if (historyMode === 'push' && canonical.href !== window.location.href) {
                history.pushState(null, '', canonical);
            } else {
                // Typing never creates a separate Back entry for every letter.
                history.replaceState(null, '', canonical);
            }
            reset.hidden = !canonical.searchParams.get('q') && !canonical.searchParams.get('status');
            message.textContent = 'Результаты обновляются при вводе. ';
            const announcement = window.document.createElement('span');
            announcement.className = 'sr-only';
            announcement.textContent = `Найдено: ${next.dataset.resultsTotal}.`;
            message.append(announcement);
        } catch (error) {
            if (current !== version) return;
            message.setAttribute('data-error', '');
            message.textContent = 'Не удалось обновить список. Нажмите «Найти», чтобы повторить.';
        } finally {
            clearTimeout(timeout);
            if (current === version) results.setAttribute('aria-busy', 'false');
        }
    }
    const schedule = event => {
        invalidate();
        results.setAttribute('aria-busy', 'true');
        message.removeAttribute('data-error');
        message.textContent = 'Ищем…';
        if (!event.isComposing) timer = setTimeout(() => load(formURL()), 250);
    };
    search.addEventListener('input', schedule);
    search.addEventListener('compositionend', schedule);
    status?.addEventListener('change', () => load(formURL()));
    form.addEventListener('submit', event => {
        event.preventDefault();
        load(formURL());
    });
    const plainClick = event => event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey;
    reset.addEventListener('click', event => {
        if (!plainClick(event)) return;
        event.preventDefault();
        syncForm(new URL(form.action));
        load(formURL());
    });
    results.addEventListener('click', event => {
        const link = event.target.closest('a');
        if (!link) return;
        if (results.getAttribute('aria-busy') === 'true') {
            event.preventDefault();
            return;
        }
        if (!link.closest('.admissions-pagination') || !plainClick(event)) return;
        event.preventDefault();
        load(new URL(link.href), 'push');
    });
    window.addEventListener('popstate', () => {
        syncForm(new URL(window.location.href));
        load(new URL(window.location.href));
    });
    window.addEventListener('pageshow', event => {
        if (event.persisted) {
            syncForm(new URL(window.location.href));
            load(new URL(window.location.href));
        }
    });
})();
