/* Переходы и сохранение выполняет Flask. JS лишь переводит фокус на ошибку. */
(() => {
    'use strict';
    const error = document.getElementById('stepError');
    if (error) {
        error.setAttribute('tabindex', '-1');
        error.focus();
    }
})();
