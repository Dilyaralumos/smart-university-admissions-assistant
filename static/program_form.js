(() => {
    'use strict';
    document.querySelectorAll('[data-choice-group]').forEach(group => {
        const search = group.querySelector('[data-choice-filter]');
        const count = group.querySelector('[data-selection-count]');
        const options = [...group.querySelectorAll('.program-choice')];
        const update = () => {
            count.textContent = options.filter(option => option.querySelector('input').checked).length;
        };
        group.addEventListener('change', update);
        search.addEventListener('input', () => {
            const query = search.value.trim().toLocaleLowerCase('ru');
            options.forEach(option => {
                option.hidden = !option.textContent.toLocaleLowerCase('ru').includes(query);
            });
            group.querySelector('[data-no-options]').hidden = options.some(option => !option.hidden);
        });
        update();
    });
})();
