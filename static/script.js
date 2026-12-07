(() => {
    'use strict';
    document.documentElement.classList.add('js-ready');
    const header = document.querySelector('.site-header');
    if (header) {
        // Breadcrumbs may wrap or change with the active application tab.
        // Keep pinned action bars below the full header at every viewport size.
        const updateHeaderHeight = () => {
            document.documentElement.style.setProperty(
                '--site-sticky-header-height', `${Math.ceil(header.getBoundingClientRect().height)}px`
            );
        };
        updateHeaderHeight();
        if ('ResizeObserver' in window) new ResizeObserver(updateHeaderHeight).observe(header);
        else window.addEventListener('resize', updateHeaderHeight);
    }
    const menu = document.getElementById('menuToggle');
    const nav = document.getElementById('site-navigation');
    if (menu && nav) {
        menu.addEventListener('click', () => {
            const open = menu.getAttribute('aria-expanded') !== 'true';
            menu.setAttribute('aria-expanded', String(open));
            nav.classList.toggle('is-open', open);
        });
        document.addEventListener('keydown', event => {
            if (event.key === 'Escape' && menu.getAttribute('aria-expanded') === 'true') {
                menu.setAttribute('aria-expanded', 'false');
                nav.classList.remove('is-open');
                menu.focus();
            }
        });
    }
    document.querySelectorAll('[data-dismiss]').forEach(button => {
        button.addEventListener('click', () => button.closest('.notice').remove());
    });
    document.querySelectorAll('[data-password-toggle]').forEach(button => {
        button.addEventListener('click', () => {
            const input = document.getElementById(button.dataset.passwordToggle);
            const show = input.type === 'password';
            input.type = show ? 'text' : 'password';
            button.textContent = show ? 'Скрыть' : 'Показать';
            button.setAttribute('aria-label', show ? 'Скрыть пароль' : 'Показать пароль');
            button.setAttribute('aria-pressed', String(show));
        });
    });
    document.querySelectorAll('[data-chat-open], [data-chat-question]').forEach(button => {
        button.addEventListener('click', () => {
            const launcher = document.getElementById('chatLauncher');
            const panel = document.getElementById('chatPanel');
            const input = document.getElementById('chatInput');
            if (!launcher || !panel || !input) return;
            if (panel.hidden) launcher.click();
            if (button.dataset.chatQuestion) input.value = button.dataset.chatQuestion;
            input.focus();
        });
    });
})();
