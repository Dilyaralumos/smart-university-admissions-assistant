(() => {
    'use strict';
    const form = document.querySelector('#officer-program-form');
    if (form) {
        form.querySelectorAll('input[required], textarea[required]').forEach(control => {
            const validate = () => {
                control.setCustomValidity('');
                if (control.value && !control.value.trim()) {
                    control.setCustomValidity('Заполните поле: одних пробелов недостаточно.');
                } else if (control.name === 'code' && control.value && !/^[A-Za-z0-9]{1,7}$/.test(control.value)) {
                    control.setCustomValidity('Код: от 1 до 7 латинских букв и цифр, без пробелов, дефисов и других символов.');
                }
            };
            control.addEventListener('input', validate);
            validate();
        });
    }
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
