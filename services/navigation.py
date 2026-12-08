"""Breadcrumbs share the same hierarchy for public, applicant and officer pages."""
from flask import request, session, url_for
from jinja2 import pass_context


@pass_context
def breadcrumb_items(context):
    officer = session.get('role') == 'officer'
    endpoint = request.endpoint
    items = [('Главная', url_for('review.officer_home' if officer else 'home'))]

    def add(label, endpoint=None, **params):
        items.append((label, url_for(endpoint, **params) if endpoint else None))

    if context.get('message') and context.get('title'):
        add(context['title'])
    elif endpoint in {'home', 'home_page', 'review.officer_home'}:
        pass
    elif endpoint in {'review.officer_programs', 'review.officer_program_create', 'review.officer_program_edit'}:
        add('Программы', 'review.officer_programs')
        if endpoint == 'review.officer_program_create':
            add('Добавление программы')
        elif endpoint == 'review.officer_program_edit':
            program = context.get('program') or {}
            add('Редактирование · ' + str(program.get('code', 'программа')))
    elif endpoint in {'review.officer_applications', 'review.officer_application', 'review.decide_application'}:
        queue_params = context.get('queue_params') or {}
        add('Заявки абитуриентов', 'review.officer_applications', **queue_params)
        application = context.get('application')
        if application:
            add(f'Заявка №{application["id"]}', 'review.officer_application', application_id=application['id'], **queue_params)
            tab = context.get('active_tab')
            if tab in {'history', 'documents'}:
                add('История статусов' if tab == 'history' else 'Документы')
    elif endpoint in {'programs', 'program_detail', 'start_application'}:
        add('Программы', 'programs')
        program = context.get('program')
        if program:
            add(program['code'], 'program_detail', code=program['code'])
        if endpoint == 'start_application':
            add('Новая заявка')
    elif endpoint in {'my_applications', 'application_detail', 'review.submit', 'review.edit', 'review.status'}:
        add('Мои заявки', 'my_applications')
        application = context.get('application')
        if application:
            target = 'application_detail' if application['status'] == 'Draft' else 'review.status'
            add(f'Заявка №{application["id"]}', target, application_id=application['id'])
        if endpoint == 'application_detail':
            tab = request.args.get('tab', 'data')
            add({'data': 'Данные', 'checklist': 'Чек-лист', 'upload': 'Загрузка документов'}.get(tab, 'Данные'))
        elif endpoint in {'review.submit', 'review.edit', 'review.status'}:
            add({'review.submit': 'Проверка и отправка', 'review.edit': 'Редактирование', 'review.status': 'Статус'}[endpoint])
    elif endpoint in {'my_documents', 'upload_document'}:
        application_id = context.get('application_id')
        if application_id:
            add('Мои заявки', 'my_applications')
            add(f'Заявка №{application_id}', 'application_detail', application_id=application_id)
        else:
            add('Мои документы', 'my_documents')
        if endpoint == 'upload_document':
            add('Загрузка документа')
    elif endpoint in {'preference_quiz', 'selection_step', 'selection_result'}:
        add('Подбор программы', 'preference_quiz')
        if endpoint == 'selection_step':
            add(f'Шаг {context.get("step", 1)} из 4')
        elif endpoint == 'selection_result':
            add('Результаты подбора')
    else:
        labels = {'admission': 'Как поступить', 'compare': 'Сравнение программ',
                  'login': 'Вход', 'signup': 'Регистрация'}
        add(labels.get(endpoint, context.get('title') or 'Страница'))
    items[-1] = (items[-1][0], None)
    return items
